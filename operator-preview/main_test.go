package main

import (
	"bytes"
	"crypto/ed25519"
	"crypto/rand"
	"encoding/base64"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"

	nextupdate "../next-update"
)

// Exercise the compiled command as a user runs it. All key material is
// generated per test and disappears with the process.
func TestNativeOwnerWorkflow(t *testing.T){
	if testing.Short(){t.Skip("native entry point")}
	dir:=t.TempDir()
	name:="owner-preview"
	if runtime.GOOS=="windows"{name+=".exe"}
	bin:=filepath.Join(dir,name)
	if out,err:=exec.Command("go","build","-o",bin,".").CombinedOutput();err!=nil{t.Fatalf("build: %v %s",err,out)}
	call:=func(ok bool,args ...string)[]byte{
		t.Helper()
		c:=exec.Command(bin,args...)
		var stderr bytes.Buffer
		c.Stderr=&stderr
		out,err:=c.Output()
		if (err==nil)!=ok {t.Fatalf("%s: %v %s",args[0],err,stderr.String())}
		if !ok&&len(out)!=0{t.Fatalf("refused command returned output: %q",out)}
		return out
	}
	put:=func(name string,b []byte)string{
		t.Helper()
		p:=filepath.Join(dir,name)
		if err:=os.WriteFile(p,b,0600);err!=nil{t.Fatal(err)}
		return p
	}
	putJSON:=func(name string,v any)string{
		t.Helper()
		b,err:=json.Marshal(v)
		if err!=nil{t.Fatal(err)}
		return put(name,b)
	}
	keys:=func()(ed25519.PublicKey,ed25519.PrivateKey){
		p,k,err:=ed25519.GenerateKey(rand.Reader)
		if err!=nil{t.Fatal(err)}
		return p,k
	}
	owner,ownerKey:=keys()
	op,opKey:=keys()
	beta,betaKey:=keys()
	publicKey:=put("owner.pub",[]byte(base64.StdEncoding.EncodeToString(owner)))
	l:=put("ledger.json",call(true,"init"))
	actionFile:=func(a action)string{return putJSON("action.json",a)}
	prepare:=func(want bool,actor string,a action)[]byte{
		return call(want,"prepare",publicKey,l,actor,actionFile(a))
	}
	appendEvent:=func(want bool,b []byte,key ed25519.PrivateKey)[]byte{
		f:=put("event.json",b)
		msg:=call(true,"sign-bytes",f)
		sig:=put("sig.b64",[]byte(base64.StdEncoding.EncodeToString(ed25519.Sign(key,msg))))
		return call(want,"append",publicKey,l,f,sig)
	}
	update:=func(actor string,key ed25519.PrivateKey,a action){
		t.Helper()
		l=put("ledger.json",appendEvent(true,prepare(true,actor,a),key))
	}
	asset:=[]byte("inert browser")
	br:=component{Kind:"browser",Revision:1,ABI:2,Size:int64(len(asset)),SHA256:hashOf(asset)}
	media:=component{Kind:"media",Revision:1,ABI:1,Size:4,SHA256:hashOf([]byte("test")),Requires:[]dependency{{"browser",2,1}}}
	p:=candidate{Tag:"1.3.2_pb",Sequence:1,UpdaterABI:1,Components:[]component{br,media}}
	g:=grant{Key:base64.StdEncoding.EncodeToString(op),Expires:time.Now().Unix()+3600,Scopes:[]string{"draft","review","rollout","recovery"}}
	prepare(false,"dot",action{Kind:"draft",Draft:&p})
	gr:=prepare(true,"owner",action{Kind:"delegate",Grant:&g})
	appendEvent(false,gr,opKey)
	l=put("ledger.json",appendEvent(true,gr,ownerKey))
	appendEvent(false,gr,ownerKey) // replay
	prepare(false,"dot",action{Kind:"revoke"})
	prepare(false,"dot",action{Kind:"stage",Sequence:1,Percent:5})
	cycle:=p
	cycle.Components=append([]component(nil),p.Components...)
	cycle.Components[0].Requires=[]dependency{{"media",1,1}}
	prepare(false,"dot",action{Kind:"draft",Draft:&cycle})
	bad:=p
	bad.Components=append([]component(nil),p.Components...)
	bad.Components[1].Kind="updater"
	prepare(false,"dot",action{Kind:"draft",Draft:&bad})
	update("dot",opKey,action{Kind:"draft",Draft:&p})
	call(false,"export",publicKey,l,"1")
	update("dot",opKey,action{Kind:"review",Sequence:1})
	raw:=call(true,"export",publicKey,l,"1")
	if bytes.Contains(raw,[]byte("requires"))||bytes.Contains(raw,[]byte("percent"))||!json.Valid(raw){t.Fatalf("not exact transport draft: %s",raw)}
	sig:=ed25519.Sign(betaKey,append([]byte("Hwigoat beta components Windows x64 v1\x00"),raw...))
	accepted,err:=nextupdate.VerifyBetaCatalog("1.3.2_pb",raw,[]byte(base64.StdEncoding.EncodeToString(sig)),beta,1,map[string]uint32{"browser":2,"media":1},0,nil)
	if err!=nil||accepted.Sequence()!=1{t.Fatal("draft does not match real verifier",err)}
	if got,err:=accepted.ReadComponent("browser",bytes.NewReader(asset));err!=nil||!bytes.Equal(got,asset){t.Fatal("binding wrong",err)}
	update("dot",opKey,action{Kind:"stage",Sequence:1,Percent:5})
	prepare(false,"dot",action{Kind:"stage",Sequence:1,Percent:1})
	p2:=p
	p2.Sequence=2
	p2.Components=append([]component(nil),p.Components...)
	p2.Components[0].SHA256=hashOf([]byte("replacement"))
	prepare(false,"dot",action{Kind:"draft",Draft:&p2}) // same revision, different bytes
	p2.Components[0].Revision=2
	update("dot",opKey,action{Kind:"draft",Draft:&p2})
	update("dot",opKey,action{Kind:"review",Sequence:2})
	update("dot",opKey,action{Kind:"stage",Sequence:2,Percent:15})
	prepare(false,"dot",action{Kind:"recovery",Sequence:1})
	update("dot",opKey,action{Kind:"pause",Sequence:2})
	call(false,"export",publicKey,l,"2")
	update("dot",opKey,action{Kind:"recovery",Sequence:1})
	status:=call(true,"show",publicKey,l)
	if !strings.Contains(string(status),"offline preview; never publishes")||!strings.Contains(string(status),`"recovery_target": 1`){t.Fatalf("unexpected display: %s",status)}
	pending:=prepare(true,"dot",action{Kind:"resume",Sequence:2})
	update("owner",ownerKey,action{Kind:"revoke"})
	appendEvent(false,pending,opKey)
	prepare(false,"dot",action{Kind:"resume",Sequence:2})
	update("owner",ownerKey,action{Kind:"resume",Sequence:2})
	when:=time.Now().Unix()+180
	policy:=maintenance{Scope:"all",MinimumTag:p2.Tag,Effective:when,Expires:when+3600}
	prepare(false,"owner",action{Kind:"maintenance",Sequence:2,Maintenance:&policy})
	policy.Scope="hwigoat-browser-public-beta"
	update("owner",ownerKey,action{Kind:"maintenance",Sequence:2,Maintenance:&policy})
	if status:=call(true,"show",publicKey,l);!strings.Contains(string(status),"scheduled; preview only"){t.Fatal("scheduled preview missing")}
	html:=call(true,"dashboard",publicKey,l)
	for _,label:=range []string{"앱 점검·종료 정책","기기 관리 · PC 종료","disabled","1.3.2_pb","scheduled; preview only"}{
		if !bytes.Contains(html,[]byte(label)){t.Fatalf("dashboard missing %q",label)}
	}
	if bytes.Contains(html,[]byte("<script"))||bytes.Contains(html,[]byte("<form")){t.Fatal("dashboard has an active surface")}
	update("owner",ownerKey,action{Kind:"clear-maintenance"})
	b,err:=os.ReadFile(l)
	if err!=nil{t.Fatal(err)}
	tampered:=put("tampered.json",bytes.Replace(b,[]byte(`"percent": 15`),[]byte(`"percent": 90`),1))
	call(false,"show",publicKey,tampered)
	now:=time.Now()
	policyGrant:=nextupdate.AppMaintenanceGrant{Scope:"hwigoat-browser-stable-win64",OperatorKey:base64.StdEncoding.EncodeToString(op),FirstSequence:1,LastSequence:2,Expires:now.Unix()+500}
	rawGrant:=call(true,"maintenance-grant-bytes",putJSON("mg.json",policyGrant))
	policyGrant.Signature=base64.StdEncoding.EncodeToString(ed25519.Sign(ownerKey,rawGrant))
	exact:=nextupdate.AppMaintenancePolicy{Scope:policyGrant.Scope,Sequence:1,Issued:now.Unix(),Effective:now.Unix(),Expires:now.Unix()+200,Mode:"required-update",MinimumVersion:"1.3.1d",Grant:&policyGrant}
	pfile:=putJSON("mp.json",exact)
	msg:=call(true,"maintenance-policy-bytes",pfile)
	sigFile:=put("mp.sig",[]byte(base64.StdEncoding.EncodeToString(ed25519.Sign(opKey,msg))))
	record:=call(true,"maintenance-envelope",publicKey,pfile,sigFile)
	if d,err:=nextupdate.VerifyAppMaintenancePreview(record,owner,"1.3.1c",now);err!=nil||!d.BlockLaunch||!d.RequireUpdate{t.Fatal("operator record not consumable by client",err)}
	call(false,"maintenance-envelope",publicKey,pfile,put("bad.sig",[]byte(base64.StdEncoding.EncodeToString(ed25519.Sign(betaKey,msg)))))
}
