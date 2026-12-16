package nextupdate

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"encoding/base64"
	"errors"
	"net/http"
	"os"
	"testing"
)

func TestExplicitOfficialUpdateRunsReadyAndAdvancesFloor(t *testing.T) {
	ctx:=context.Background()
	i,_:=bootstrap(t)
	m:=mockFeed(t)
	f:=newOfficialFeed(transportFunc(m.fetch),pinned)
	root:=t.TempDir()
	readiness:=0
	probe:=func(_ context.Context,tag,path string)error{
		readiness++
		got,err:=os.ReadFile(path)
		if tag!="1.3.1d" || err!=nil || !bytes.Equal(got,[]byte("MZ-test-only")) {
			return errors.New("readiness saw the wrong signed offer")
		}
		return nil
	}
	if err:=f.applyExplicit(ctx,i,"1.3.1e",probe,root);err==nil || readiness!=0 {
		t.Fatal("mismatched explicit tag attempted activation")
	}
	for _,url:=range m.seen {
		if url==assetRoot+m.tag+"/"+archiveName(m.tag) {
			t.Fatal("mismatched explicit tag fetched a package")
		}
	}
	if err:=f.applyExplicit(ctx,i,"1.3.1d",probe,root);err!=nil || readiness!=1 {
		t.Fatalf("explicit official install failed: %v; readiness %d",err,readiness)
	}
	_ = mustActive(t,i,"1.3.1d").Close()
	if floor,err:=i.UpdateFloor();err!=nil || floor!="1.3.1d" {
		t.Fatalf("incorrect high-water: %q %v",floor,err)
	}
	if files,err:=os.ReadDir(root);err!=nil || len(files)!=0 {
		t.Fatalf("temporary source cache not cleaned: %v %v",files,err)
	}
}

func TestExplicitOfficialUpdateStopsForWrongKeyWithdrawalCancellationAndLiveBrowser(t *testing.T) {
	for _,mode:=range []string{"wrong-install-key","wrong-offer-signature","withdrawal-during-download","withdrawal-after-ready","cancel-download","live-browser"} {
		t.Run(mode,func(t *testing.T){
			ctx,cancel:=context.WithCancel(context.Background())
			defer cancel()
			i,_:=bootstrap(t)
			m:=mockFeed(t)
			key:=pinned
			network:=m.fetch
			readiness:=0
			probe:=func(_ context.Context,tag,path string)error{
				readiness++
				if mode=="withdrawal-after-ready" { m.withdrawn=true }
				return nil
			}
			var live *LaunchLease
			switch mode {
			case "wrong-install-key":
				key=bytes.Clone(pinned)
				key[0]^=1
			case "wrong-offer-signature":
				wrong:=ed25519.NewKeyFromSeed(bytes.Repeat([]byte{42},ed25519.SeedSize))
				m.sig=[]byte(base64.StdEncoding.EncodeToString(ed25519.Sign(wrong,append([]byte(domain),m.raw...))))

			case "withdrawal-during-download":
				m.withdrawAfterRead=true
			case "cancel-download":
				network=func(r *http.Request)(*http.Response,error){
					if r.URL.String()==assetRoot+m.tag+"/"+archiveName(m.tag) {
						cancel()
						return nil,r.Context().Err()
					}
					return m.fetch(r)
				}
			case "live-browser":
				live=mustActive(t,i,"1.3.1c")
			}
			f:=newOfficialFeed(transportFunc(network),key)
			tmp:=t.TempDir()
			if err:=f.applyExplicit(ctx,i,"1.3.1d",probe,tmp);err==nil {
				t.Fatal("unsafe or canceled update proceeded")
			}
			if live!=nil { _=live.Close() }
			_ = mustActive(t,i,"1.3.1c").Close()
			if mode=="withdrawal-after-ready" {
				if readiness!=1 { t.Fatal("expected readiness before last reauthorization") }
			} else if readiness!=0 {
				t.Fatal("readiness invoked without verified eligible publication and idle installation")
			}
			if mode=="wrong-install-key" && len(m.seen)!=0 {
				t.Fatal("mismatched install trust anchor reached the feed")
			}
			if state,err:=i.state();err!=nil || state.Floor!="1.3.1c" || state.Previous!=nil {
				t.Fatalf("failed verification changed durable state: %+v %v",state,err)
			}
			if entries,err:=os.ReadDir(tmp);err!=nil || len(entries)!=0 {
				t.Fatalf("failed operation left temporary stage: %v %v",entries,err)
			}
		})
	}
}
