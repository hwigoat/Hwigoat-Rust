package nextupdate

import (
	"bytes"
	"context"
	"errors"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestManagedDefaultsOffWithoutCheckingOrSettingCreation(t *testing.T) {
	for _,malformed:=range []bool{false,true} {
		t.Run(map[bool]string{false:"absent",true:"malformed"}[malformed],func(t *testing.T){
			i,_:=bootstrap(t)
			if malformed {
				if err:=os.WriteFile(filepath.Join(i.root,policyRecord),[]byte("unexpected\n"),0600);err!=nil {t.Fatal(err)}
			}
			calls:=0
			start:=func(path string)(func()error,error){
				if err:=fixtureProbe(context.Background(),"1.3.1c",path);err!=nil {return nil,err}
				return func()error{return nil},nil
			}
			makeFeed:=func()(*OfficialFeed,error){calls++;return nil,errors.New("must stay offline")}
			out,err:=i.runManaged(context.Background(),start,fixtureProbe,makeFeed,t.TempDir(),nil)
			if err!=nil || calls!=0 || out.Applied || out.OfferVersion!="" || (out.UpdateError!=nil)!=malformed {
				t.Fatalf("default-off policy made an update attempt: %+v, %v, feed calls %d",out,err,calls)
			}
			if !malformed {
				if _,err:=os.Lstat(filepath.Join(i.root,policyRecord));!errors.Is(err,os.ErrNotExist){t.Fatal("normal launch created a policy record")}
			}
			_ = mustActive(t,i,"1.3.1c").Close()
		})
	}
}

func TestManagedStartupChecksButAppliesOnlyRequiredAfterLastClose(t *testing.T) {
	for _,mode:=range []string{"required","optional","revoked-by-close","revoked-before-commit","live-second-lease","crash"} {
		t.Run(mode,func(t *testing.T){
			ctx:=context.Background()
			i,_:=bootstrap(t)
			if err:=i.SetAutomaticPolicy(AutomaticRequiredAfterClose);err!=nil{t.Fatal(err)}
			m:=mockFeed(t)
			if mode=="optional" {
				offer:=fixture(m.archive,m.tag)
				offer.Required=false
				m.raw,m.sig=sign(offer,domain)
			}
			f:=newOfficialFeed(transportFunc(m.fetch),pinned)
			check:=make(chan struct{})
			userRunning:=false
			ready:=0
			var second *LaunchLease
			start:=func(path string)(func()error,error){
				userRunning=true
				if err:=fixtureProbe(ctx,"1.3.1c",path);err!=nil{return nil,err}
				if mode=="live-second-lease" { second=mustActive(t,i,"1.3.1c") }
				return func()error{
					select {case <-check: case <-time.After(10*time.Second):return errors.New("startup check did not run")}
					userRunning=false
					if mode=="crash"{return errors.New("ordinary browser failed/terminated")}
					if mode=="revoked-by-close" {return i.SetAutomaticPolicy(AutomaticOff)}
					return nil
				},nil
			}
			p:=func(_ context.Context,tag,path string)error{
				ready++
				if userRunning || tag!="1.3.1d" {return errors.New("readiness tried before last close")}
				data,err:=os.ReadFile(path)
				if err!=nil || !bytes.Equal(data,[]byte("MZ-test-only")) {return errors.New("unexpected probe bytes")}
				if mode=="revoked-before-commit" {return i.SetAutomaticPolicy(AutomaticOff)}
				return nil
			}
			tmp:=t.TempDir()
			out,err:=i.runManaged(ctx,start,p,func()(*OfficialFeed,error){return f,nil},tmp,func(){close(check)})
			if second!=nil{ _=second.Close() }
			want:=mode=="required"
			if out.Applied!=want && err==nil {t.Fatalf("bad managed update result: %+v",out)}
			if mode=="crash" {
				if err==nil || out.Applied {t.Fatalf("crashed browser allowed an update: %+v %v",out,err)}
			} else if err!=nil {t.Fatal(err)}
			if want || mode=="revoked-before-commit" {
				if ready!=1 {t.Fatalf("expected exactly one isolated readiness call: %d",ready)}
			} else if ready!=0 {t.Fatal("readiness ran without eligible signed offer and last close")}
			if (out.UpdateError!=nil)!=(mode=="revoked-before-commit") {
				t.Fatalf("unexpected update error: %+v",out)
			}
			receivedArchive:=false
			for _,url:=range m.seen{ if strings.HasSuffix(url,".zip"){receivedArchive=true} }
			if receivedArchive!=(want||mode=="revoked-before-commit") {
				t.Fatalf("wrong permission to obtain update ZIP: %v",m.seen)
			}
			version:="1.3.1c"
			if want {version="1.3.1d"}
			_ = mustActive(t,i,version).Close()
			if files,err:=os.ReadDir(tmp);err!=nil || len(files)!=0 {t.Fatalf("temporary stage not cleaned: %v %v",files,err)}
		})
	}
}

func TestManagedCloseCancelsOutstandingStartupCheck(t *testing.T) {
	i,_:=bootstrap(t)
	if err:=i.SetAutomaticPolicy(AutomaticRequiredAfterClose);err!=nil{t.Fatal(err)}
	started:=make(chan struct{})
	cancelled:=make(chan struct{})
	f:=newOfficialFeed(transportFunc(func(r *http.Request)(*http.Response,error){
		close(started)
		<-r.Context().Done()
		close(cancelled)
		return nil,r.Context().Err()
	}),pinned)
	start:=func(path string)(func()error,error){
		return func()error{
			select{case <-started:return nil;case <-time.After(10*time.Second):return errors.New("startup check never began")}
		},nil
	}
	out,err:=i.runManaged(context.Background(),start,fixtureProbe,func()(*OfficialFeed,error){return f,nil},t.TempDir(),nil)
	if err!=nil || out.Applied || out.OfferVersion!="" {t.Fatalf("early close waited or installed: %+v %v",out,err)}
	select{case <-cancelled:case <-time.After(10*time.Second):t.Fatal("early close did not cancel discovery")}
	_ = mustActive(t,i,"1.3.1c").Close()
}
