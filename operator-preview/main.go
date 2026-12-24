package main

import (
	"bytes"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"strconv"
	"strings"
	"time"
	nextupdate "../next-update"
)

const usage = "owner-preview init | show OWNER_KEY LEDGER | dashboard OWNER_KEY LEDGER | prepare OWNER_KEY LEDGER owner|dot ACTION_JSON | sign-bytes EVENT_JSON | append OWNER_KEY LEDGER EVENT_JSON SIGNATURE | export OWNER_KEY LEDGER SEQUENCE"
const maxLedger=512<<10

func file(path string,max int64)([]byte,error){
	f,err:=os.Open(path)
	if err!=nil{return nil,err}
	defer f.Close()
	info,err:=f.Stat()
	if err!=nil || !info.Mode().IsRegular() || info.Size()>max{return nil,errors.New("expected a bounded regular input file")}
	b,err:=io.ReadAll(io.LimitReader(f,max+1))
	if err!=nil||int64(len(b))>max{return nil,errors.New("input exceeds size limit")}
	return b,nil
}
func decode(path string,max int64,v any)error{
	b,err:=file(path,max)
	if err!=nil{return err}
	d:=json.NewDecoder(bytes.NewReader(b))
	d.DisallowUnknownFields()
	if err=d.Decode(v);err!=nil{return err}
	var rest any
	if d.Decode(&rest)!=io.EOF{return errors.New("trailing JSON input")}
	return nil
}
func writeJSON(w io.Writer,v any)error{
	e:=json.NewEncoder(w)
	e.SetIndent("","  ")
	return e.Encode(v)
}
func run(args []string,w io.Writer,now int64)error{
	if len(args)==0{return errors.New(usage)}
	switch args[0]{
	case "init":
		if len(args)!=1{return errors.New(usage)}
		var id [16]byte
		if _,err:=rand.Read(id[:]);err!=nil{return err}
		return writeJSON(w,ledger{Workspace:hex.EncodeToString(id[:]),Events:[]envelope{}})
	case "maintenance-grant-bytes":
		if len(args)!=2{return errors.New("maintenance-grant-bytes GRANT_JSON")}
		var g nextupdate.AppMaintenanceGrant
		if err:=decode(args[1],8192,&g);err!=nil{return err}
		b,err:=nextupdate.PreviewAppGrantBytes(g)
		if err!=nil{return err}
		_,err=w.Write(b);return err
	case "maintenance-policy-bytes":
		if len(args)!=2{return errors.New("maintenance-policy-bytes POLICY_JSON")}
		var p nextupdate.AppMaintenancePolicy
		if err:=decode(args[1],8192,&p);err!=nil{return err}
		b,err:=nextupdate.PreviewAppMaintenanceBytes(p)
		if err!=nil{return err}
		_,err=w.Write(b);return err
	case "maintenance-envelope":
		if len(args)!=4{return errors.New("maintenance-envelope OWNER_KEY POLICY_JSON SIGNATURE")}
		kb,err:=file(args[1],128)
		if err!=nil{return err}
		owner,err:=keyFrom(strings.TrimSpace(string(kb)))
		if err!=nil{return err}
		var p nextupdate.AppMaintenancePolicy
		if err=decode(args[2],8192,&p);err!=nil{return err}
		sig,err:=file(args[3],128)
		if err!=nil{return err}
		b,err:=nextupdate.BuildAppMaintenanceEnvelope(p,strings.TrimSpace(string(sig)),owner)
		if err!=nil{return err}
		_,err=w.Write(b);return err
	case "sign-bytes":
		if len(args)!=2{return errors.New(usage)}
		var e event
		if err:=decode(args[1],32<<10,&e);err!=nil{return err}
		out,err:=signInput(e)
		if err!=nil{return err}
		_,err=w.Write(out)
		return err
	}
	if args[0]!="show"&&args[0]!="dashboard"&&args[0]!="prepare"&&args[0]!="append"&&args[0]!="export"{return errors.New(usage)}
	if len(args)<3{return errors.New(usage)}
	kb,err:=file(args[1],128)
	if err!=nil{return err}
	owner,err:=keyFrom(strings.TrimSpace(string(kb)))
	if err!=nil{return err}
	var l ledger
	if err=decode(args[2],maxLedger,&l);err!=nil{return err}
	s,err:=replay(l,owner)
	if err!=nil{return err}
	if s.LastAt>now+30{return errors.New("operator ledger timestamp is in the future")}
	switch args[0] {
	case "dashboard":
		if len(args)!=3{return errors.New(usage)}
		return renderDashboard(w,s,now,len(l.Events))
	case "show":
		if len(args)!=3{return errors.New(usage)}
		return writeJSON(w,struct{
			Mode string
			Health string
			Actions int
			OperatorAccess string
			MaintenancePreview string
			State *state
		}{"offline preview; never publishes","no live health data",len(l.Events),access(s,now),maintenancePreview(s,now),s})
	case "prepare":
		if len(args)!=5{return errors.New(usage)}
		if len(l.Events)>=maxEvents || now<s.LastAt{return errors.New("ledger limit or clock moved backwards")}
		var a action
		if err=decode(args[4],24<<10,&a);err!=nil{return err}
		e:=event{Workspace:l.Workspace,Previous:s.Head,Index:len(l.Events)+1,At:now,Actor:args[3],Action:a}
		if _,err=actorKey(s,e,owner);err!=nil{return err}
		if err=applyAction(s,e,owner);err!=nil{return err}
		return writeJSON(w,e)
	case "append":
		if len(args)!=5{return errors.New(usage)}
		var e event
		if err=decode(args[3],32<<10,&e);err!=nil{return err}
		if e.At<now-300||e.At>now+30{return errors.New("signing request expired or dated in the future")}
		if e.Actor=="dot"&&(s.Delegate==nil||now>=s.Delegate.Expires){return errors.New("operator grant expired")}
		sig,err:=file(args[4],128)
		if err!=nil{return err}
		l.Events=append(l.Events,envelope{Event:e,Signature:strings.TrimSpace(string(sig))})
		if _,err=replay(l,owner);err!=nil{return err}
		var out bytes.Buffer
		if err=writeJSON(&out,l);err!=nil{return err}
		if out.Len()>maxLedger{return errors.New("ledger exceeded preview size limit")}
		_,err=io.Copy(w,&out)
		return err
	case "export":
		if len(args)!=4{return errors.New(usage)}
		n,err:=strconv.ParseUint(args[3],10,64)
		p:=s.Plans[n]
		if err!=nil||p==nil||n!=s.LatestSequence||(p.Phase!="reviewed"&&p.Phase!="staged"){
			return errors.New("only the latest reviewed or staged draft can be exported")
		}
		b,err:=canonicalDraft(p.Draft)
		if err!=nil{return err}
		_,err=w.Write(b)
		return err
	}
	return errors.New(usage)
}
func access(s *state,now int64)string{
	if s.Delegate==nil{return "not delegated"}
	if s.Delegate.Expires<=now{return "expired"}
	return "scoped preview grant active"
}
func maintenancePreview(s *state,now int64)string{
	p:=s.Plans[s.ActiveSequence]
	if s.Maintenance==nil||p==nil||p.Phase!="staged"||p.Draft.Tag!=s.Maintenance.MinimumTag||s.ActiveSequence!=s.MaintenanceSequence{return "inactive"}
	if now<s.Maintenance.Effective{return "scheduled; preview only"}
	if now>=s.Maintenance.Expires{return "expired; preview only"}
	return "active preview: gate new app launches, notify running app and allow safe close; no OS, remote process or application action performed"
}
func main(){
	if err:=run(os.Args[1:],os.Stdout,time.Now().Unix());err!=nil{
		fmt.Fprintln(os.Stderr,err)
		os.Exit(1)
	}
}
