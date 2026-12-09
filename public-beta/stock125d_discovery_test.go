package main
import ("testing";"crypto/ed25519";"encoding/json";"encoding/base64";"crypto/sha256";"fmt")
func TestPrivate130Discovery(t *testing.T){
 pub,priv,e:=ed25519.GenerateKey(nil);if e!=nil{t.Fatal(e)}
 for _,tag:=range []string{"1.3.0_pb","261209_1.3.0","1.3.0_dev","v1.2.5","1.2.5d_pb"}{
  root:=t.TempDir()
  if e:=writeInstalledVersion(root,"261209_1.2.6b");e!=nil{t.Fatal(e)}
  id,ok:=releaseTagVersion(tag)
  if !ok{id=tag}
  payload:=[]byte("inert fixture")
  m:=manifest{Version:id,File:installerName(id),Size:int64(len(payload)),SHA256:fmt.Sprintf("%x",sha256.Sum256(payload))}
  raw,_:=json.Marshal(m)
  listing:=[]byte(fmt.Sprintf(`[{"tag_name":%q,"assets":[{"name":"update.json"},{"name":"update.sig"},{"name":%q}]}]`,tag,m.File))
  fetch:=func(u string,_ int64)([]byte,error){
   switch u{case releaseAPI:return listing,nil
   case releaseBase+tag+"/update.json":return raw,nil
   case releaseBase+tag+"/update.sig":return []byte(base64.StdEncoding.EncodeToString(ed25519.Sign(priv,raw))),nil
   case releaseBase+tag+"/"+m.File:return payload,nil}
   return nil,fmt.Errorf("unexpected local fixture request")
  }
  got,err:=prepareUpgradeAtFloor(root,pub,fetch,func(p,v,s string){},"261209_1.2.6b")
  t.Logf("stock discovery tag=%s recognized=%t offered=%s error=%v",tag,ok,got.Version,err)
  if tag=="261209_1.3.0" {if err!=nil||got.Version!=id{t.Fatal("compatibility offer rejected")}}
  if tag=="1.3.0_dev"||tag=="v1.2.5"||tag=="1.2.5d_pb"{if err!=nil||got.Version!=""{t.Fatal("unsafe offer")}}
 }
}
