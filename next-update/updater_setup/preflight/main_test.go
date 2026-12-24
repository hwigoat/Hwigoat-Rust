package main
import(
 "crypto/ed25519"
 "crypto/rand"
 "encoding/base64"
 "io"
 "testing"
 "time"
 update "../.."
)
func TestPublicAndResumePreflight(t *testing.T){
 p,_,_:=ed25519.GenerateKey(rand.Reader);o,sk,_:=ed25519.GenerateKey(rand.Reader)
 enc:=func(k []byte)[]byte{return []byte(base64.StdEncoding.EncodeToString(k))}
 now:=time.Now()
 policy:=update.AppMaintenancePolicy{Scope:"hwigoat-browser-stable-win64",Sequence:1,Issued:now.Unix()-1,Effective:now.Unix()-1,Expires:now.Unix()+300,Mode:"resume"}
 signed:=func(v update.AppMaintenancePolicy)[]byte{
  b,e:=update.PreviewAppMaintenanceBytes(v);if e!=nil{t.Fatal(e)}
  env,e:=update.BuildAppMaintenanceEnvelope(v,base64.StdEncoding.EncodeToString(ed25519.Sign(sk,b)),o)
  if e!=nil{t.Fatal(e)};return env
 }
 raw:=signed(policy)
 if e:=validate(enc(p),enc(o),raw,digest(p),digest(o),now);e!=nil{t.Fatal(e)}
 bad:=func(pt,ot,r []byte,fp,fo string){
  t.Helper();if validate(pt,ot,r,fp,fo,now)==nil{t.Fatal("unexpected acceptance")}
 }
 bad(enc(p),enc(o),raw,productAnchor,digest(o))
 bad(enc(p),enc(o),raw,digest(p),digest(p))
 bad(enc(p),enc(p),raw,digest(p),digest(p))
 bad(enc(p),nil,raw,digest(p),digest(o))
 bad(enc(p),enc(o),nil,digest(p),digest(o))
 changed:=append([]byte{},raw...);changed[len(changed)-4]^=1;bad(enc(p),enc(o),changed,digest(p),digest(o))
 m:=policy;m.Mode="maintenance";bad(enc(p),enc(o),signed(m),digest(p),digest(o))
 m=policy;m.Expires=now.Unix()+10;bad(enc(p),enc(o),signed(m),digest(p),digest(o))
 m=policy;m.Issued=now.Unix()+31;m.Effective=m.Issued;bad(enc(p),enc(o),signed(m),digest(p),digest(o))
 if run(nil,io.Discard)==nil{t.Fatal("missing inputs admitted")}
}
