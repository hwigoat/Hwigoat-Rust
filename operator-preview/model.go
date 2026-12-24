package main

import (
	"bytes"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"reflect"
	"sort"
	"time"

	nextupdate "../next-update"
)

const domain="Hwigoat operator preview event v1\x00"
const maxEvents=256

type dependency struct{
	Kind string `json:"kind"`
	ABI uint32 `json:"abi"`
	MinRevision uint64 `json:"min_revision"`
}
type component struct{
	Kind string `json:"kind"`
	Revision uint64 `json:"revision"`
	ABI uint32 `json:"abi"`
	Size int64 `json:"size"`
	SHA256 string `json:"sha256"`
	Requires []dependency `json:"requires,omitempty"`
}
type candidate struct{
	Tag string `json:"tag"`
	Sequence uint64 `json:"sequence"`
	UpdaterABI uint32 `json:"minimum_updater_abi"`
	Components []component `json:"components"`
}
type grant struct{
	Key string `json:"public_key"`
	Expires int64 `json:"expires_unix"`
	Scopes []string `json:"scopes"`
}
type maintenance struct{
	Scope string `json:"scope"`
	MinimumTag string `json:"minimum_tag"`
	Effective int64 `json:"effective_unix"`
	Expires int64 `json:"expires_unix"`
}
type action struct{
	Maintenance *maintenance `json:"maintenance,omitempty"`
	Kind string `json:"kind"`
	Draft *candidate `json:"draft,omitempty"`
	Grant *grant `json:"grant,omitempty"`
	Sequence uint64 `json:"sequence,omitempty"`
	Percent uint32 `json:"percent,omitempty"`
}
type event struct{
	Workspace string `json:"workspace"`
	Previous string `json:"previous"`
	Index int `json:"index"`
	At int64 `json:"at_unix"`
	Actor string `json:"actor"`
	Action action `json:"action"`
}
type envelope struct{
	Event event `json:"event"`
	Signature string `json:"signature"`
}
type ledger struct{
	Workspace string `json:"workspace"`
	Events []envelope `json:"events"`
}
type plan struct{
	Draft candidate `json:"draft"`
	Phase string `json:"phase"`
	Percent uint32 `json:"percent"`
}
type state struct{
	Head string `json:"head_sha256"`
	Maintenance *maintenance `json:"maintenance,omitempty"`
	MaintenanceSequence uint64 `json:"maintenance_sequence,omitempty"`
	LastAt int64 `json:"last_at_unix"`
	Delegate *grant `json:"delegate,omitempty"`
	LatestSequence uint64 `json:"latest_sequence"`
	ActiveSequence uint64 `json:"active_sequence,omitempty"`
	RecoveryTarget uint64 `json:"recovery_target,omitempty"`
	Plans map[uint64]*plan `json:"plans"`
	Floors map[string]component `json:"-"`
}

func hexSize(s string,n int)bool{
	b,e:=hex.DecodeString(s)
	return e==nil && len(b)==n && hex.EncodeToString(b)==s
}
func keyFrom(s string) (ed25519.PublicKey,error){
	b,e:=base64.StdEncoding.Strict().DecodeString(s)
	if e!=nil || len(b)!=ed25519.PublicKeySize || base64.StdEncoding.EncodeToString(b)!=s {
		return nil,errors.New("expected a canonical Ed25519 public key")
	}
	return ed25519.PublicKey(b),nil
}
func signInput(e event)([]byte,error){
	b,err:=json.Marshal(e)
	return append([]byte(domain),b...),err
}
func hashOf(b []byte) string{
	sum:=sha256.Sum256(b)
	return hex.EncodeToString(sum[:])
}
func validGrant(g *grant,owner ed25519.PublicKey,at int64) bool{
	if g==nil || at<=0 || g.Expires<=at || g.Expires-at>int64((366*24*time.Hour)/time.Second) || len(g.Scopes)<1 || len(g.Scopes)>5{return false}
	k,err:=keyFrom(g.Key)
	if err!=nil||bytes.Equal(k,owner){return false}
	seen:=map[string]bool{}
	for _,scope:=range g.Scopes{
		switch scope{case "draft","review","rollout","recovery","maintenance":default:return false}
		if seen[scope]{return false};seen[scope]=true
	}
	return true
}
func scopeFor(action string)string{
	switch action{
	case "draft":return "draft"
	case "review":return "review"
	case "stage","pause","resume":return "rollout"
	case "recovery":return "recovery"
	case "maintenance","clear-maintenance":return "maintenance"
	default:return ""
	}
}
func actorKey(s *state,e event,owner ed25519.PublicKey)(ed25519.PublicKey,error){
	if e.Actor=="owner"{return owner,nil}
	if e.Actor!="dot" || s.Delegate==nil || e.At>=s.Delegate.Expires{return nil,errors.New("operator not currently delegated")}
	scope:=scopeFor(e.Action.Kind)
	if scope!="" {
		for _,k:=range s.Delegate.Scopes{if scope==k{return keyFrom(s.Delegate.Key)}}
	}
	return nil,errors.New("action outside operator scope")
}

// canonicalDraft validates exact signed-catalog fields, and authoring-only
// dependency metadata. Dependencies never grant client capabilities.
func canonicalDraft(c candidate)([]byte,error){
	bad:=errors.New("invalid component dependency or catalog fields")
	if len(c.Components)<1||len(c.Components)>3{return nil,bad}
	items:=append([]component(nil),c.Components...)
	sort.Slice(items,func(i,j int)bool{return items[i].Kind<items[j].Kind})
	byKind:=map[string]component{}
	for _,p:=range items{byKind[p.Kind]=p}
	var parts []nextupdate.OwnerBetaComponent
	for _,p:=range items{
		seen:=map[string]bool{}
		for _,dep:=range p.Requires{
			d,ok:=byKind[dep.Kind]
			if !ok||dep.Kind==p.Kind||seen[dep.Kind]||dep.ABI==0||dep.ABI!=d.ABI||dep.MinRevision==0||dep.MinRevision>d.Revision{return nil,bad}
			seen[dep.Kind]=true
		}
		parts=append(parts,nextupdate.OwnerBetaComponent{Kind:p.Kind,Revision:p.Revision,ABI:p.ABI,Size:p.Size,SHA256:p.SHA256})
	}
	in:=map[string]bool{}
	done:=map[string]bool{}
	var visit func(string)bool
	visit=func(kind string)bool{
		if in[kind]{return false}
		if done[kind]{return true}
		in[kind]=true
		for _,d:=range byKind[kind].Requires{if !visit(d.Kind){return false}}
		delete(in,kind)
		done[kind]=true
		return true
	}
	for k:=range byKind{if !visit(k){return nil,bad}}
	return nextupdate.BuildOwnerBetaCatalogDraft(c.Tag,c.Sequence,c.UpdaterABI,parts)
}

func checkFloor(s *state,c candidate)bool{
	found:=map[string]bool{}
	for _,p:=range c.Components{
		found[p.Kind]=true
		old,ok:=s.Floors[p.Kind]
		if ok && (p.Revision<old.Revision || (p.Revision==old.Revision && (p.SHA256!=old.SHA256 || p.ABI!=old.ABI||p.Size!=old.Size))) {return false}
	}
	for k:=range s.Floors{if !found[k]{return false}}
	return true
}
func applyAction(s *state,e event,owner ed25519.PublicKey)error{
	a:=e.Action
	bad:=errors.New("invalid or out-of-order preview action")
	switch a.Kind {
	case "delegate":
		if e.Actor!="owner" || !reflect.DeepEqual(a,action{Kind:a.Kind,Grant:a.Grant}) || !validGrant(a.Grant,owner,e.At){return bad}
		s.Delegate=a.Grant
	case "revoke":
		if e.Actor!="owner" || a!=(action{Kind:a.Kind})||s.Delegate==nil{return bad}
		s.Delegate=nil
	case "draft":
		if !reflect.DeepEqual(a,action{Kind:a.Kind,Draft:a.Draft})||a.Draft==nil||a.Draft.Sequence<=s.LatestSequence{return bad}
		if _,err:=canonicalDraft(*a.Draft);err!=nil{return err}
		if !checkFloor(s,*a.Draft){return errors.New("catalog would replace, remove or downgrade active bytes")}
		s.Plans[a.Draft.Sequence]=&plan{Draft:*a.Draft,Phase:"draft"}
		s.LatestSequence=a.Draft.Sequence
	case "review":
		p:=s.Plans[a.Sequence]
		if a!=(action{Kind:a.Kind,Sequence:a.Sequence})||p==nil||p.Phase!="draft"||a.Sequence!=s.LatestSequence{return bad}
		p.Phase="reviewed"
	case "stage":
		p:=s.Plans[a.Sequence]
		if a!=(action{Kind:a.Kind,Sequence:a.Sequence,Percent:a.Percent})||p==nil||(p.Phase!="reviewed"&&p.Phase!="staged")||a.Sequence!=s.LatestSequence||a.Percent<=p.Percent||a.Percent>100||!checkFloor(s,p.Draft){return bad}
		p.Percent=a.Percent
		p.Phase="staged"
		s.ActiveSequence=a.Sequence
		s.RecoveryTarget=0
		for _,c:=range p.Draft.Components{s.Floors[c.Kind]=c}
	case "pause","resume":
		p:=s.Plans[a.Sequence]
		if a!=(action{Kind:a.Kind,Sequence:a.Sequence})||p==nil||a.Sequence!=s.ActiveSequence{return bad}
		if a.Kind=="pause" && p.Phase=="staged"{p.Phase="paused"
		}else if a.Kind=="resume" && p.Phase=="paused"{p.Phase="staged";s.RecoveryTarget=0
		}else{return bad}
	case "recovery":
		p,live:=s.Plans[a.Sequence],s.Plans[s.ActiveSequence]
		if a!=(action{Kind:a.Kind,Sequence:a.Sequence})||p==nil||live==nil||live.Phase!="paused"||a.Sequence>=s.ActiveSequence||p.Percent==0{return bad}
		s.RecoveryTarget=a.Sequence
	case "maintenance":
		p:=s.Plans[a.Sequence]
		v:=a.Maintenance
		if a!=(action{Kind:a.Kind,Sequence:a.Sequence,Maintenance:v})||p==nil||p.Phase!="staged"||a.Sequence!=s.ActiveSequence||v==nil||
			v.Scope!="hwigoat-browser-public-beta"||v.MinimumTag!=p.Draft.Tag||v.Effective<e.At||v.Effective-e.At>24*3600||
			v.Expires<=v.Effective||v.Expires-v.Effective>24*3600{return bad}
		s.Maintenance=v
		s.MaintenanceSequence=a.Sequence
	case "clear-maintenance":
		if a!=(action{Kind:a.Kind})||s.Maintenance==nil{return bad}
		s.Maintenance=nil
		s.MaintenanceSequence=0
	default:return bad
	}
	return nil
}
func replay(l ledger,owner ed25519.PublicKey)(*state,error){
	if !hexSize(l.Workspace,16)||len(l.Events)>maxEvents||len(owner)!=ed25519.PublicKeySize{return nil,errors.New("invalid preview ledger")}
	s:=&state{Head:hashOf([]byte("Hwigoat owner preview genesis v1\x00"+l.Workspace+"\x00"+base64.StdEncoding.EncodeToString(owner))),Plans:map[uint64]*plan{},Floors:map[string]component{}}
	for i,env:=range l.Events {
		e:=env.Event
		if e.Index!=i+1||e.Previous!=s.Head||e.Workspace!=l.Workspace||e.At<s.LastAt||e.At<=0{return nil,fmt.Errorf("event %d: invalid ledger chain",i+1)}
		k,err:=actorKey(s,e,owner)
		if err!=nil{return nil,fmt.Errorf("event %d: %w",i+1,err)}
		body,err:=signInput(e)
		sig,de:=base64.StdEncoding.Strict().DecodeString(env.Signature)
		if err!=nil||de!=nil||len(sig)!=ed25519.SignatureSize||base64.StdEncoding.EncodeToString(sig)!=env.Signature||!ed25519.Verify(k,body,sig){return nil,fmt.Errorf("event %d: invalid operator signature",i+1)}
		if err=applyAction(s,e,owner);err!=nil{return nil,fmt.Errorf("event %d: %w",i+1,err)}
		b,err:=json.Marshal(env)
		if err!=nil{return nil,err}
		s.Head=hashOf(b)
		s.LastAt=e.At
	}
	return s,nil
}
