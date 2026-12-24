package nextupdate

import (
 "bytes"
 "context"
 "crypto/ed25519"
 "crypto/tls"
 "errors"
 "io"
 "net"
 "net/http"
 "net/url"
 "strings"
 "time"
)

const betaCatalogName="beta-components.json"
const betaCatalogSig="beta-components.sig"
type BetaFeed struct{ client *http.Client; pinned ed25519.PublicKey }
func NewBetaFeed(pinned ed25519.PublicKey)(*BetaFeed,error){
 if len(pinned)!=ed25519.PublicKeySize{return nil,errors.New("missing pinned beta publisher key")}
 tr:=&http.Transport{DialContext:(&net.Dialer{Timeout:10*time.Second,KeepAlive:30*time.Second}).DialContext,ForceAttemptHTTP2:true,TLSClientConfig:&tls.Config{MinVersion:tls.VersionTLS12},TLSHandshakeTimeout:10*time.Second,ResponseHeaderTimeout:15*time.Second,MaxResponseHeaderBytes:64<<10,DisableCompression:true}
 return newBetaFeed(tr,pinned),nil
}
func newBetaFeed(tr http.RoundTripper,pinned ed25519.PublicKey)*BetaFeed{
 return &BetaFeed{client:&http.Client{Transport:tr,Timeout:3*time.Minute,CheckRedirect:betaRedirect},pinned:bytes.Clone(pinned)}
}
func validBetaTag(t string)bool{base:=strings.TrimSuffix(t,"_pb");v,ok:=version(base);return base!=t && ok && !newer(releaseOrder{1,3,2,0},v)}
func betaAssetName(kind string)string{switch kind{case "browser","media","renderer":return "beta-component-"+kind+".bin"};return ""}
func betaFixed(u *url.URL)bool{
 if u==nil || u.Scheme!="https" || u.Host!=githubHost || u.User!=nil || u.RawPath!="" || u.RawQuery!="" || u.Fragment!=""{return false}
 tail,ok:=strings.CutPrefix(u.Path,"/hwigoat/Hwigoat-Rust/releases/download/")
 t,n,split:=strings.Cut(tail,"/")
 if !ok || !split || !validBetaTag(t){return false}
 switch n{case betaCatalogName,betaCatalogSig,"beta-component-browser.bin","beta-component-media.bin","beta-component-renderer.bin":return true}
 return false
}
func betaRedirect(next *http.Request,via []*http.Request)error{
 u:=next.URL
 if len(via)!=1 || !betaFixed(via[0].URL) || next.Method!="GET" || u.Scheme!="https" || u.Host!=assetHost || u.User!=nil || u.Fragment!="" || u.Path=="" || u.Path=="/"{return errors.New("unsafe beta redirect")}
 for _,name:=range []string{"Authorization","Cookie","Proxy-Authorization","Referer"}{next.Header.Del(name)}
 return nil
}
func(f *BetaFeed)get(ctx context.Context,tag,name string,max int64,exact bool)([]byte,error){
 if f==nil || f.client==nil || ctx==nil || max<=0 || max>betaComponentLimit{return nil,errors.New("invalid beta fetch")}
 req,e:=http.NewRequestWithContext(ctx,http.MethodGet,assetRoot+tag+"/"+name,nil)
 if e!=nil || !betaFixed(req.URL){return nil,errors.New("unapproved beta asset")}
 req.Header.Set("User-Agent","Hwigoat-The-Next-Beta-Update")
 req.Header.Set("Accept-Encoding","identity")
 req.Header.Set("Cache-Control","no-cache")
 res,e:=f.client.Do(req);if e!=nil{return nil,errors.New("beta fetch failed")};defer res.Body.Close()
 enc:=res.Header.Get("Content-Encoding")
 if res.StatusCode!=http.StatusOK || res.Uncompressed || (enc!="" && enc!="identity") || res.ContentLength>max{return nil,errors.New("invalid beta response")}
 b,e:=io.ReadAll(io.LimitReader(res.Body,max+1))
 if e!=nil || int64(len(b))>max || (exact && int64(len(b))!=max) || (res.ContentLength>=0 && int64(len(b))!=res.ContentLength){return nil,errors.New("beta response length mismatch")}
 return b,nil
}
// BetaOffer is bound to this feed and its locally supplied verification floors.
// Offer discovery accepts only an exact beta tag selected by the owner-policy
// coordinator. Users must opt in before any network request.
type BetaOffer struct{ feed *BetaFeed; accepted BetaCatalogAccepted; raw,sig []byte }
func(o BetaOffer) Tag()string{return o.accepted.Tag()}
func(f *BetaFeed)DiscoverExact(ctx context.Context,optedIn bool,tag string,updaterABI uint32,supported map[string]uint32,seq uint64,floors map[string]BetaComponentFloor)(BetaOffer,error){
 if !optedIn || !validBetaTag(tag){return BetaOffer{},errors.New("no beta consent or invalid tag")}
 r,e:=f.get(ctx,tag,betaCatalogName,betaCatalogLimit,false);if e!=nil{return BetaOffer{},e}
 s,e:=f.get(ctx,tag,betaCatalogSig,signatureBytes,true);if e!=nil{return BetaOffer{},e}
 a,e:=VerifyBetaCatalog(tag,r,s,f.pinned,updaterABI,supported,seq,floors);if e!=nil{return BetaOffer{},e}
 return BetaOffer{f,a,r,s},nil
}
// FetchComponent yields verified bytes only, not a runnable path or activation.
// The caller must still enforce the shared consent lock and durable policy at
// commit. Refetch the signed exact catalog on each side of component transfer.
func(f *BetaFeed)FetchComponent(ctx context.Context,optedIn bool,o BetaOffer,kind string)([]byte,error){
 if !optedIn || o.feed!=f || !o.accepted.verified{return nil,errors.New("unapproved beta fetch")}
 match:=func()error{
  r,e:=f.get(ctx,o.Tag(),betaCatalogName,betaCatalogLimit,false);if e!=nil{return e}
  s,e:=f.get(ctx,o.Tag(),betaCatalogSig,signatureBytes,true);if e!=nil{return e}
  if !bytes.Equal(r,o.raw)||!bytes.Equal(s,o.sig){return errors.New("beta catalog changed")}
  return nil
 }
 n:=betaAssetName(kind)
 for _,c:=range o.accepted.value.Components{if c.Kind==kind && n!=""{
  if e:=match();e!=nil{return nil,e}
  b,e:=f.get(ctx,o.Tag(),n,c.Size,true);if e!=nil{return nil,e}
  p,e:=o.accepted.ReadComponent(kind,bytes.NewReader(b));if e!=nil{return nil,e}
  if e=match();e!=nil{return nil,e};return p,nil
 }}
 return nil,errors.New("unknown beta component")
}
