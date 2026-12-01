package main
import("crypto/ed25519";"crypto/sha256";"encoding/base64";"encoding/json";"fmt";"os";"path/filepath";"testing")
func TestFreshUpgradeCacheAndSignature(t *testing.T){
 root:=t.TempDir();pub,priv,e:=ed25519.GenerateKey(nil);if e!=nil{t.Fatal(e)}
 v:="9.0.0";bin:=[]byte("test payload");m:=manifest{Version:v,SHA256:fmt.Sprintf("%x",sha256.Sum256(bin)),Size:int64(len(bin)),File:installerName(v)}
 data,_:=json.Marshal(m);sig:=[]byte(base64.StdEncoding.EncodeToString(ed25519.Sign(priv,data)))
 releases:=[]byte(fmt.Sprintf(`[{"tag_name":"v%s","draft":false,"assets":[{"name":"update.json"},{"name":"update.sig"},{"name":"%s"}]}]`,v,m.File))
 prefix:=releaseBase+"v"+v+"/";lookups,downloads:=0,0
 fetch:=func(u string,limit int64)([]byte,error){switch u{case releaseAPI:lookups++;return releases,nil;case prefix+"update.json":return data,nil;case prefix+"update.sig":return sig,nil;case prefix+m.File:downloads++;return bin,nil};return nil,fmt.Errorf("unexpected URL %s",u)}
 var phase string;report:=func(p,v,s string){phase=p}
 got,e:=prepareUpgrade(root,pub,fetch,report);if e!=nil||got!=m||phase!="ready"{t.Fatalf("first preparation: %v %v %s",got,e,phase)}
 if _,e=prepareUpgrade(root,pub,fetch,report);e!=nil||lookups!=2||downloads!=1{t.Fatalf("fresh lookup/cache: %v %d %d",e,lookups,downloads)}
 sig=[]byte("invalid");if _,e=prepareUpgrade(root,pub,fetch,report);e==nil{t.Fatal("accepted invalid fresh signature")}
 releases=[]byte("[]");if got,e=prepareUpgrade(root,pub,fetch,report);e!=nil||got.Version!=""||phase!="current"{t.Fatal("used stale pending release despite fresh current result")}
 if _,e=os.Stat(filepath.Join(root,"pending-update",m.File));e!=nil{t.Fatal("pending file unexpectedly removed")}
}
func TestUpgradeRequestState(t *testing.T){
 if !validRequest("123-456")||validRequest("../file")||validRequest(""){t.Fatal("invalid request check")}
 root:=t.TempDir();reportUpgrade(root,"123-456")("ready","9.0.0","verified");b,e:=os.ReadFile(filepath.Join(root,"upgrade-state.json"));var s upgradeState
 if e!=nil||json.Unmarshal(b,&s)!=nil||s.Request!="123-456"||s.Phase!="ready"||s.Version!="9.0.0"{t.Fatalf("status: %s %v",b,e)}
}
