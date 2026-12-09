"""Keep the public release and UI at 1.2.5d; retain the existing updater lane."""
from pathlib import Path
import sys

root = Path(sys.argv[1])
UI = "1.2.5d"
CANONICAL = UI + "_pb"
COMPAT = "261209_1.2.6b"
PREVIOUS = "261208_1.2.6b"

def edit(name, old, new, count=None):
    p = root / name
    text = p.read_text(encoding="utf-8")
    actual = text.count(old)
    if actual == 0 or (count is not None and actual != count):
        raise SystemExit(f"{name}: unexpected matches for {old!r}: {actual}")
    p.write_text(text.replace(old, new), encoding="utf-8")

edit("setup.go", f'const deploymentID = "{PREVIOUS}"', f'const deploymentID = "{COMPAT}"', 1)
edit("project/src/main.rs", f"update-agent-{PREVIOUS}.exe", f"update-agent-{COMPAT}.exe", 2)
edit("project/src/ui.html", "1.2.5C", UI)
edit("test_ui.py", "1.2.5C", UI)
# Only this historical numbering bridge compares equal. Neither a later date
# on a lower general core nor a sibling suffix is allowed to bypass ordering.
edit("update.go", " var v [6]uint64\n if date", f' var v [6]uint64\n if s=="{CANONICAL}"{{s="{COMPAT}"}}\n if date', 1)
for path in ("update.go","upgrade_123.go"):
    edit(path, "return aok&&newer(a,b)", """if !aok{return false};if newer(a,b){return true};if newer(b,a){return false}
  return releases[i].Tag_name==canonical125d && releases[j].Tag_name!=canonical125d""", 1)
edit("update.go","const releaseBase =",f'const canonical125d = "{CANONICAL}"\nconst compatible125d = "{COMPAT}"\nconst releaseBase =',1)
for path, old in (("update.go",'strings.TrimSpace(string(b))!=m.Version'),("upgrade_123.go",'recordedVersion(root)!=m.Version')):
    expr = old.split("!=")[0]
    edit(path,old,f'!sameInstalledDeployment({expr},m.Version)',1)
edit("update.go","func trustedKey()",'''func sameInstalledDeployment(recorded,expected string)bool{
 return recorded==expected || (recorded==compatible125d && expected==canonical125d)
}
func trustedKey()''',1)
edit("upgrade_123_test.go",f'const id="{PREVIOUS}"',f'const id="{COMPAT}"',1)
with (root/"upgrade_123_test.go").open("a",encoding="utf-8") as f:
    f.write('''
func Test125dDiscoveryAndNoReplay(t *testing.T){
 root:=t.TempDir()
 if e:=writeInstalledVersion(root,"261208_1.2.6b");e!=nil{t.Fatal(e)}
 if !newer(canonical125d,"261208_1.2.6b")||newer(canonical125d,compatible125d)||newer(compatible125d,canonical125d){t.Fatal("bad alias order")}
 if !sameInstalledDeployment(compatible125d,canonical125d)||sameInstalledDeployment("261208_1.2.6b",canonical125d){t.Fatal("wrong install receipt policy")}
 for _,bad:=range []string{"261208_1.2.5d","261209_1.2.5d","1.2.5d_dev","1.2.5d","1.2.5d_pb_pb"}{
  if _,ok:=releaseTagVersion(bad);ok{t.Fatalf("unexpected alias %s",bad)}
 }
 pub,priv,e:=ed25519.GenerateKey(nil);if e!=nil{t.Fatal(e)}
 payload:=[]byte("signed fixture")
 mk:=func(id string)manifest{return manifest{Version:id,SHA256:fmt.Sprintf("%x",sha256.Sum256(payload)),Size:int64(len(payload)),File:installerName(id)}}
 canonical,legacy:=mk(canonical125d),mk(compatible125d)
 assets:=func(m manifest)string{return fmt.Sprintf(`{"tag_name":%q,"assets":[{"name":"update.json"},{"name":"update.sig"},{"name":%q}]}`,map[bool]string{true:m.Version,false:"v"+m.Version}[m==canonical],m.File)}
 releaseData:=[]byte("["+assets(legacy)+","+assets(canonical)+"]")
 offer:=canonical
 fetch:=func(u string,_ int64)([]byte,error){
  if u==releaseAPI{return releaseData,nil};prefix:=releaseBase+canonical125d+"/"
  d,_:=json.Marshal(offer)
  switch u{case prefix+"update.json":return d,nil
  case prefix+"update.sig":return []byte(base64.StdEncoding.EncodeToString(ed25519.Sign(priv,d))),nil
  case prefix+canonical.File:return payload,nil}
  return nil,fmt.Errorf("unexpected fetch %s",u)
 }
 report:=func(p,v,s string){}
 // Test discovery from a previous-version baseline, not this build's baked-in floor.
 got,err:=prepareUpgradeAtFloor(root,pub,fetch,report,"261208_1.2.6b")
 if err!=nil||got!=canonical{t.Fatalf("canonical selection: %v %v",got,err)}
 offer=legacy
 if _,err=prepareUpgradeAtFloor(root,pub,fetch,report,"261208_1.2.6b");err==nil{t.Fatal("accepted mismatched signed tag")}
 if got,err=prepareUpgrade(root,pub,fetch,report);err!=nil||got.Version!=""{t.Fatalf("replay: %v %v",got,err)}
}
''')
edit("upgrade_123.go"," floor:=installedVersion(root)\n report",''' return prepareUpgradeAtFloor(root,key,fetch,report,installedVersion(root))
}
func prepareUpgradeAtFloor(root string,key ed25519.PublicKey,fetch upgradeFetch,report upgradeReport,floor string)(manifest,error){
 report''',1)

# The title for a prepared dated update shows the public semantic version,
# including the transition alias required by clients already in circulation.
edit("project/src/ui.html",'''$('upgradeBannerTitle').textContent='Hwigoat Rust '+(up.version||'')''','''const releaseLabel=(up.version==='1.2.5d_pb'||up.version==='261209_1.2.6b')?'1.2.5d':up.version==='261208_1.2.6b'?'1.2.5C':String(up.version||'').replace(/^\\d{6}_/,'');
$('upgradeBannerTitle').textContent='Hwigoat Rust '+releaseLabel''',1)
edit("project/src/ui.html","' · 새 버전 '+up.version","' · 새 버전 '+releaseLabel",1)
