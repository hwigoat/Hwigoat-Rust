package nextupdate

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"encoding/base64"
	"encoding/json"
	"errors"
	"net/http"
	"os"
	"strings"
	"testing"
	"time"
)

func makeControl() channelControl {
	n:=time.Now().Unix()
	return channelControl{1,channel,1,n-30,n+3600,"offer","1.3.1d","1.3.1"}
}

func signedControl(p channelControl) ([]byte,[]byte) {
	r,_:=json.Marshal(p)
	return r,[]byte(base64.StdEncoding.EncodeToString(ed25519.Sign(key,append([]byte(controlDomain),r...))))
}

func controlledFeed(t *testing.T, i *Installer, m *mockOfficial, p *channelControl, corrupt *bool) *OfficialFeed {
	t.Helper()
	f:=newOfficialFeed(transportFunc(func(r *http.Request)(*http.Response,error){
		u:=r.URL.String()
		if u==apiRoot+"?per_page=30" { t.Error("controlled client fell back to latest");return response(r,500,nil),nil }
		if strings.HasPrefix(u,assetRoot+controlTag+"/") {
			if p.Sequence==0 { return response(r,404,nil),nil }
			raw,sig:=signedControl(*p)
			if *corrupt { sig[0]='?' }
			if strings.HasSuffix(u,controlFile) { return response(r,200,raw),nil }
			return response(r,200,sig),nil
		}
		return m.fetch(r)
	}),pinned)
	f.controlStore=i
	return f
}

func TestChannelControlPolicyLifecycle(t *testing.T) {
	_,i:=legacyInstallerFixture(t)
	p:=makeControl()
	bad:=false
	m:=mockFeed(t)
	f:=controlledFeed(t,i,m,&p,&bad)
	ctx:=context.Background()
	o,ok,err:=f.Discover(ctx,"1.3.1c")
	if !ok || err!=nil || o.Version()!=p.Target { t.Fatalf("offer preparation: %v",err) }
	if len(m.seen)!=3 { t.Fatal("discovery did not select only the exact release metadata") }
	p.Sequence=2
	p.Action="pause"
	p.Target,p.MinimumFloor="",""
	if z,e:=f.Download(ctx,o);!errors.Is(e,ErrOfficialControl) || z!=nil { t.Fatalf("paused offer still downloadable: %v",e) }
	if len(m.seen)!=3 { t.Fatal("pause reached the former release") }
	if _,found,e:=f.Discover(ctx,"1.3.1c");found||e!=nil { t.Fatalf("paused client still sees offer: %v",e) }
	p=makeControl() // Replay of the signed offer seen before the pause.
	f=controlledFeed(t,i,m,&p,&bad) // Simulate another launcher process.
	if _,found,e:=f.Discover(ctx,"1.3.1c");found||!errors.Is(e,ErrOfficialControl) { t.Fatalf("persisted replay accepted: %v",e) }
	p.Sequence=2 // A different policy at the same sequence is ambiguous.
	if _,found,e:=f.Discover(ctx,"1.3.1c");found||!errors.Is(e,ErrOfficialControl) { t.Fatalf("same sequence replacement accepted: %v",e) }
	p.Sequence=3
	p.MinimumFloor="1.3.1c"
	if _,found,e:=f.Discover(ctx,"1.3.1b");found||e!=nil { t.Fatalf("below package minimum: %v",e) }
	if _,found,e:=f.Discover(ctx,"1.3.1d");found||e!=nil { t.Fatalf("at package high-water: %v",e) }
	o,ok,err=f.Discover(ctx,"1.3.1c")
	if !ok || err!=nil { t.Fatalf("new higher policy not accepted: %v",err) }
	if z,e:=f.Download(ctx,o);e!=nil||!bytes.Equal(z,m.archive) { t.Fatalf("publisher allow plus independent verified archive: %v",e) }
	bad=true
	if _,found,e:=f.Discover(ctx,"1.3.1c");found||!errors.Is(e,ErrOfficialControl) { t.Fatalf("bad signature wasn't fail closed: %v",e) }
	bad=false
	p.Sequence=0
	if _,found,e:=f.Discover(ctx,"1.3.1c");found||!errors.Is(e,ErrOfficialControl) { t.Fatalf("missing control wasn't fail closed: %v",e) }
}

func TestChannelControlCommitVetoWhileProbing(t *testing.T) {
	_,i:=legacyInstallerFixture(t)
	c:=makeUpdate(t,"1.3.1c")
	ctx:=context.Background()
	if e:=i.InstallFirst(ctx,c.s,bytes.NewReader(c.data),c.lookup,fixtureProbe);e!=nil {t.Fatal(e)}
	p:=makeControl()
	bad:=false
	f:=controlledFeed(t,i,mockFeed(t),&p,&bad)
	err:=f.applyExplicit(ctx,i,"1.3.1d",func(context.Context,string,string)error{
		p.Sequence++
		p.Action="pause"
		p.Target,p.MinimumFloor="",""
		return nil
	},t.TempDir())
	if !errors.Is(err,ErrOfficialControl) { t.Fatalf("publisher's pause while probing did not veto commit: %v",err) }
	lease:=mustActive(t,i,"1.3.1c")
	_ = lease.Close()
	floor,err:=i.UpdateFloor()
	if err!=nil || floor!="1.3.1c" { t.Fatalf("paused update changed durable floor: %q %v",floor,err) }
	p=makeControl()
	p.Sequence=3
	if err:=f.applyExplicit(ctx,i,"1.3.1d",func(_ context.Context,tag,path string)error{
		b,e:=os.ReadFile(path)
		if e!=nil || tag!="1.3.1d" || string(b)!="MZ-test-only" { return errors.New("resumed probe saw an unexpected test package") }
		return nil
	},t.TempDir());err!=nil { t.Fatalf("resumed update failed: %v",err) }
	lease=mustActive(t,i,"1.3.1d")
	_ = lease.Close()
	if err:=i.RecoverPrevious(ctx,"1.3.1c",fixtureProbe);err!=nil { t.Fatalf("explicit local recovery was blocked: %v",err) }
	lease=mustActive(t,i,"1.3.1c")
	_ = lease.Close()
	floor,err=i.UpdateFloor()
	if err!=nil || floor!="1.3.1d" { t.Fatalf("recovery reset the update floor: %q %v",floor,err) }
	if _,ok,err:=f.Discover(ctx,floor);ok||err!=nil { t.Fatalf("recovered slot enabled replay: %v",err) }
}

func TestChannelControlFreshnessAndPurpose(t *testing.T) {
	n:=time.Now()
	for _, edit:=range []func(*channelControl){
		func(p *channelControl){p.ExpiresAt=n.Unix()-1},
		func(p *channelControl){p.IssuedAt=n.Unix()+60},
		func(p *channelControl){p.ExpiresAt=n.Unix()+15*86400},
		func(p *channelControl){p.Action="recover"},
		func(p *channelControl){p.Target="1.3.1b";p.MinimumFloor="1.3.1c"},
		func(p *channelControl){p.Channel="legacy-1.x"},
	} {
		p:=makeControl();edit(&p);r,s:=signedControl(p)
		if _,err:=verifyControl(r,s,pinned,n);!errors.Is(err,ErrOfficialControl) { t.Fatalf("invalid policy accepted: %+v",p) }
	}
	p:=makeControl();r,_:=signedControl(p)
	s:=[]byte(base64.StdEncoding.EncodeToString(ed25519.Sign(key,append([]byte(domain),r...))))
	if _,err:=verifyControl(r,s,pinned,n);!errors.Is(err,ErrOfficialControl) { t.Fatal("binary-manifest signature accepted as policy") }
}
