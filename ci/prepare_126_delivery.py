"""Unique delivery identity for the authorized 1.2.6 Christmas release.
The public app version stays 1.2.6. Do not move the historical v1.2.6 tag or
change the updater trust/discovery/signature policy.
"""
from pathlib import Path
import sys

root=Path(sys.argv[1])
OLD='261209_1.2.6b'
NEW='261211_1.2.6'

def change(path,old,new,count):
    p=root/path
    s=p.read_text(encoding='utf-8')
    assert s.count(old)==count,(path,old,s.count(old))
    p.write_text(s.replace(old,new),encoding='utf-8')

change('setup.go',f'const deploymentID = "{OLD}"',f'const deploymentID = "{NEW}"',1)
change('project/src/main.rs',f'update-agent-{OLD}.exe',f'update-agent-{NEW}.exe',2)
change('upgrade_123_test.go',f'const id="{OLD}"',f'const id="{NEW}"',1)
assert 'const compatible125d = "261209_1.2.6b"' in (root/'update.go').read_text(encoding='utf-8')
with (root/'upgrade_123_test.go').open('a',encoding='utf-8') as f:
    f.write(r'''
func TestChristmas126DeliveryAndStrictTrust(t *testing.T) {
 const id="261211_1.2.6"
 if deploymentID!=id || version!="1.2.6" {t.Fatal("incorrect Christmas delivery identity")}
 if got,ok:=releaseTagVersion("v"+id);!ok||got!=id {t.Fatal("new dated release must be discoverable")}
 for _,old:=range []string{"1.2.6","261208_1.2.6b","261209_1.2.6b",canonical125d} {
  if !newer(id,old)||newer(old,id) {t.Fatalf("cannot upgrade from %s",old)}
 }
 if newer(id,id)||newer(id,"1.3.0") {t.Fatal("replay or downgrade accepted")}
 if sameInstalledDeployment(compatible125d,id) {t.Fatal("old receipt cannot acknowledge new payload")}
 pub,priv,err:=ed25519.GenerateKey(nil);if err!=nil{t.Fatal(err)}
 payload:=[]byte("Christmas signature fixture")
 m:=manifest{Version:id,SHA256:fmt.Sprintf("%x",sha256.Sum256(payload)),Size:int64(len(payload)),File:installerName(id)}
 data,_:=json.Marshal(m);sig:=[]byte(base64.StdEncoding.EncodeToString(ed25519.Sign(priv,data)))
 for _,floor:=range []string{"1.2.6",compatible125d,canonical125d} {
  if _,err:=verifyManifest(data,sig,pub,floor);err!=nil {t.Fatal(err)}
 }
 if _,err:=verifyManifest(data,sig,pub,id);err==nil {t.Fatal("accepted replay")}
 corrupted:=append([]byte(nil),data...);corrupted[len(corrupted)-2]^=1
 if _,err:=verifyManifest(corrupted,sig,pub,compatible125d);err==nil {t.Fatal("accepted modified manifest")}
 foreign,_,err:=ed25519.GenerateKey(nil);if err!=nil{t.Fatal(err)}
 if _,err:=verifyManifest(data,sig,foreign,compatible125d);err==nil {t.Fatal("accepted another signing key")}
}
''')
