package nextupdate
import(
 "bytes"
 "context"
 "crypto/ed25519"
 "crypto/rand"
 "crypto/sha256"
 "encoding/base64"
 "encoding/hex"
 "encoding/json"
 "io"
 "net/http"
 "strings"
 "testing"
)
type betaFixtureTransport func(*http.Request)(*http.Response,error)
func(f betaFixtureTransport)RoundTrip(r *http.Request)(*http.Response,error){return f(r)}
func TestBetaFeedFixedAssetsAndConsent(t *testing.T){
 pub,priv,_:=ed25519.GenerateKey(rand.Reader)
 payload:=[]byte("inert beta test data")
 sum:=sha256.Sum256(payload)
 cat:=betaCatalog{1,betaCatalogChannel,"1.3.2_pb",3,1,[]betaComponent{{"browser",1,1,int64(len(payload)),hex.EncodeToString(sum[:])}}}
 raw,_:=json.Marshal(cat);sig:=[]byte(base64.StdEncoding.EncodeToString(ed25519.Sign(priv,append([]byte(betaCatalogDomain),raw...))))
 count:=0;changed:=false;tampered:=false;redirect:=false
 f:=newBetaFeed(betaFixtureTransport(func(r *http.Request)(*http.Response,error){
  count++
  if !betaFixed(r.URL){t.Fatal("unexpected request",r.URL)}
  var b []byte
  switch{case strings.HasSuffix(r.URL.Path,betaCatalogName):b=raw;if changed{b=append(append([]byte{},raw...),0)}
  case strings.HasSuffix(r.URL.Path,betaCatalogSig):b=sig
  case strings.HasSuffix(r.URL.Path,"beta-component-browser.bin"):b=payload;if tampered{b=bytes.Repeat([]byte{'x'},len(payload))}
  default:t.Fatal("unknown asset",r.URL)}
  h:=make(http.Header)
  if redirect{h.Set("Location","https://evil.invalid/asset");return &http.Response{StatusCode:302,Header:h,Body:io.NopCloser(bytes.NewReader(nil))},nil}
  return &http.Response{StatusCode:200,ContentLength:int64(len(b)),Body:io.NopCloser(bytes.NewReader(b)),Header:h},nil
 }),pub)
 ctx:=context.Background()
 discover:=func(opt bool,tag string)(BetaOffer,error){return f.DiscoverExact(ctx,opt,tag,1,map[string]uint32{"browser":1},2,nil)}
 if _,e:=discover(false,"1.3.2_pb");e==nil || count!=0{t.Fatal("no-consent contacted network")}
 if _,e:=discover(true,"1.3.2");e==nil || count!=0{t.Fatal("stable tag accepted by beta feed")}
 o,e:=discover(true,"1.3.2_pb");if e!=nil{t.Fatal(e)}
 before:=count
 if _,e=f.FetchComponent(ctx,false,o,"browser");e==nil || count!=before{t.Fatal("revoked consent contacted network")}
 if _,e=f.FetchComponent(ctx,true,o,"updater");e==nil || count!=before{t.Fatal("unknown component contacted network")}
 p,e:=f.FetchComponent(ctx,true,o,"browser");if e!=nil || !bytes.Equal(p,payload){t.Fatal("verified fixture failed",e)}
 tampered=true;if _,e=f.FetchComponent(ctx,true,o,"browser");e==nil{t.Fatal("modified payload admitted")}
 tampered=false;changed=true;if _,e=f.FetchComponent(ctx,true,o,"browser");e==nil{t.Fatal("changed catalog admitted")}
 changed=false;redirect=true;if _,e=discover(true,"1.3.2_pb");e==nil{t.Fatal("untrusted redirect accepted")}
}
