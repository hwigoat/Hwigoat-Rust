package nextupdate

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"
	"testing"
)

type transportFunc func(*http.Request) (*http.Response,error)
func (f transportFunc) RoundTrip(r *http.Request) (*http.Response,error) { return f(r) }

func response(req *http.Request,status int,data []byte) *http.Response {
	return &http.Response{StatusCode:status,Header:make(http.Header),ContentLength:int64(len(data)),Body:io.NopCloser(bytes.NewReader(data)),Request:req}
}

type mockOfficial struct {
	t *testing.T
	tag string
	archive, raw, sig, listing []byte
	seen []string
	redirect string
	withdrawAfterRead bool
	withdrawn bool
}
func mockFeed(t *testing.T) *mockOfficial {
	t.Helper()
	tag:="1.3.1d"
	z:=pack(t,executable,0644,false)
	raw,sig:=sign(fixture(z,tag),domain)
	assets:=func(z,raw,sig int) []map[string]any { return []map[string]any{
		{"name":archiveName(tag),"state":"uploaded","size":z},
		{"name":manifestFile,"state":"uploaded","size":raw},
		{"name":signatureFile,"state":"uploaded","size":sig},
	} }
	listing,err:=json.Marshal(map[string]any{
		"tag_name":tag,"draft":false,"prerelease":false,"assets":assets(len(z),len(raw),len(sig)),
	})
	if err!=nil { t.Fatal(err) }
	return &mockOfficial{t:t,tag:tag,archive:z,raw:raw,sig:sig,listing:listing}
}
func (m *mockOfficial) fetch(r *http.Request) (*http.Response,error) {
	m.t.Helper()
	m.seen=append(m.seen,r.URL.String())
	for _,h:=range []string{"Cookie","Authorization","Proxy-Authorization","Referer"} {
		if r.Header.Get(h)!="" { m.t.Fatalf("unexpected credential/referrer: %s",h) }
	}
	asset:=assetRoot+m.tag+"/"
	switch r.URL.String() {
	case apiRoot+"?per_page=30":
		q:=append([]byte{'['},m.listing...)
		return response(r,200,append(q,']')),nil
	case apiRoot+"/tags/"+m.tag:
		if m.withdrawn { return response(r,404,nil),nil }
		return response(r,200,m.listing),nil
	case asset+manifestFile:
		return response(r,200,m.raw),nil
	case asset+signatureFile:
		return response(r,200,m.sig),nil
	case asset+archiveName(m.tag):
		if m.withdrawAfterRead { m.withdrawn=true }
		if m.redirect!="" {
			res:=response(r,302,nil)
			res.Header.Set("Location",m.redirect)
			return res,nil
		}
		return response(r,200,m.archive),nil
	case "https://"+assetHost+"/simulated-signed-object?short-lived=fixture":
		return response(r,200,m.archive),nil
	}
	m.t.Fatalf("unexpected request: %s",r.URL)
	return nil,errors.New("unexpected request")
}

func TestOfficialSignedOfferThenVerifiedDownload(t *testing.T) {
	ctx:=context.Background()
	m:=mockFeed(t)
	m.redirect="https://"+assetHost+"/simulated-signed-object?short-lived=fixture"
	f:=newOfficialFeed(transportFunc(m.fetch),pinned)
	o,ok,err:=f.Discover(ctx,"1.3.1c")
	if err!=nil || !ok || o.Version()!="1.3.1d" || !o.RequiredNotice() {
		t.Fatalf("unexpected signed offer: %v %v",ok,err)
	}
	for _,q:=range m.seen {
		if strings.HasSuffix(q,".zip") { t.Fatal("discovery automatically downloaded the binary") }
	}
	z,err:=f.Download(ctx,o)
	if err!=nil || !bytes.Equal(z,m.archive) { t.Fatalf("verified download failed: %v",err) }
	if len(m.seen)!=12 { t.Fatalf("unexpected discovery/inspection count: %v",m.seen) }
}

func TestOfficialStopsIfWithdrawnOrArchiveTampered(t *testing.T) {
	for _,mode:=range []string{"withdraw","tamper","metadata"} {
		t.Run(mode,func(t *testing.T){
			ctx:=context.Background()
			m:=mockFeed(t)
			f:=newOfficialFeed(transportFunc(m.fetch),pinned)
			o,ok,err:=f.Discover(ctx,"1.3.1c")
			if !ok || err!=nil { t.Fatal(err) }
			switch mode {
			case "withdraw": m.withdrawAfterRead=true
			case "tamper": m.archive[2]^=1
			case "metadata":
				fixture:=fixture(m.archive,"1.3.1d")
				fixture.Required=false
				m.raw,m.sig=sign(fixture,domain)
			}
			if got,err:=f.Download(ctx,o);err==nil || got!=nil { t.Fatal("changed offer or payload was accepted") }
		})
	}
}

func TestOfficialRejectsMisroutedTransportAndInvalidKeys(t *testing.T) {
	ctx:=context.Background()
	for _,redir:=range []string{"http://release-assets.githubusercontent.com/blob","https://example.test/blob","https://user@release-assets.githubusercontent.com/blob","https://release-assets.githubusercontent.com:9443/blob","https://release-assets.githubusercontent.com/blob#fragment"} {
		t.Run(redir,func(t *testing.T){
			m:=mockFeed(t)
			m.redirect=redir
			f:=newOfficialFeed(transportFunc(m.fetch),pinned)
			o,ok,err:=f.Discover(ctx,"1.3.1c")
			if !ok || err!=nil { t.Fatal(err) }
			if _,err:=f.Download(ctx,o);err==nil { t.Fatal("accepted untrusted redirect") }
		})
	}
	rejectCalls:=0
	f:=newOfficialFeed(transportFunc(func(r *http.Request)(*http.Response,error){
		rejectCalls++
		res:=response(r,302,nil)
		res.Header.Set("Location","https://"+assetHost+"/unexpected-api-redirect")
		return res,nil
	}),pinned)
	if _,_,err:=f.Discover(ctx,"1.3.1c");err==nil || rejectCalls!=1 {
		t.Fatalf("API redirect followed: %v (%d)",err,rejectCalls)
	}
	for _,url:=range []string{"https://github.com/login",apiRoot+"?per_page=100",assetRoot+"1.3.1d/update.json"} {
		if _,_,err:=f.get(ctx,url,30,false);err==nil { t.Fatalf("unexpected accepted initial URL: %s",url) }
	}
	if rejectCalls!=1 { t.Fatal("disallowed paths reached transport") }

	m:=mockFeed(t)
	m.sig[0]^=1
	wrong:=newOfficialFeed(transportFunc(m.fetch),pinned)
	if _,ok,err:=wrong.Discover(ctx,"1.3.1c");ok || err==nil {
		t.Fatal("discovery offered an unsigned package")
	}
	if officialPublisherKey=="" {
		if pkg,err:=NewOfficialFeed();err==nil || pkg!=nil { t.Fatal("missing publisher key enabled official delivery") }
	}
}
