"""Add streaming/resumable-by-cache upgrade preparation to an isolated Go installer build.

Does not modify the repository's 1.2.x setup or publication workflow.
"""
from pathlib import Path
import shutil
import sys

root=Path(sys.argv[1])
here=Path(__file__).resolve().parent

def edit(name, old, new):
    p=root/name
    s=p.read_text()
    if s.count(old)!=1:
        raise SystemExit(f"{name}: expected one anchor for {old!r}")
    p.write_text(s.replace(old,new),encoding="utf-8")

edit("update.go","const maxUpdate = 128 << 20","const maxUpdate = 384 << 20")
# Keep separate wire shapes so a real installed agent cannot interpret a
# preview archive as an executable installer or a stable upgrade.
edit("update.go","type manifest struct { Version string; SHA256 string; Size int64; File string }","type manifest struct { Version string; SHA256 string; Size int64; File string; Kind string `json:\"Kind,omitempty\"` }")
edit("update.go","func verifyManifest(data,sig []byte,key ed25519.PublicKey,floor string)(manifest,error){", """func verifyManifest(data,sig []byte,key ed25519.PublicKey,floor string)(manifest,error){
 return verifyManifestType(data,sig,key,floor,false)
}
func assetName(v string,cef bool)string{
 if cef{return "Hwigoat_Rust_CEF_Preview_v"+v+"_x64.zip"};return installerName(v)
}
func verifyManifestType(data,sig []byte,key ed25519.PublicKey,floor string,cef bool)(manifest,error){""")
edit("update.go","if !newer(m.Version,floor)||m.File!=installerName(m.Version)","if (!cef&&m.Kind!=\"\")||(cef&&m.Kind!=\"cef-preview-win64\")||!newer(m.Version,floor)||m.File!=assetName(m.Version,cef)")
edit("update.go","return m,nil\n}\nfunc fetchUpdate", "m.SHA256=strings.ToLower(m.SHA256)\n return m,nil\n}\nfunc fetchUpdate")
edit("update.go","func pending(root string,key ed25519.PublicKey,floor string)(manifest,string,error){\n dir:=filepath.Join(root,\"pending-update\")", """func pending(root string,key ed25519.PublicKey,floor string)(manifest,string,error){
 return pendingType(root,key,floor,false)
}
func updateNames(cef bool)(string,string,string){
 if cef{return "cef-preview-pending","cef-preview.json","cef-preview.sig"};return "pending-update","update.json","update.sig"
}
func pendingType(root string,key ed25519.PublicKey,floor string,cef bool)(manifest,string,error){
 folder,metadata,signature:=updateNames(cef)
 dir:=filepath.Join(root,folder)""")
edit("update.go",'boundedUpdateRead(filepath.Join(dir,"update.json"),8192)','boundedUpdateRead(filepath.Join(dir,metadata),8192)')
edit("update.go",'boundedUpdateRead(filepath.Join(dir,"update.sig"),1024)','boundedUpdateRead(filepath.Join(dir,signature),1024)')
edit("update.go",'m,e:=verifyManifest(data,sig,key,floor);if e!=nil{return m,"",e}','m,e:=verifyManifestType(data,sig,key,floor,cef);if e!=nil{return m,"",e}')
edit("upgrade_123.go",'Message string `json:"message"` }','Message string `json:"message"`; Received int64 `json:"received,omitempty"`; Total int64 `json:"total,omitempty"` }')
edit("upgrade_123.go",'''type upgradeReport func(string,string,string)
func reportUpgrade(root,request string) upgradeReport {
 return func(phase,v,message string){
  b,e:=json.Marshal(upgradeState{request,phase,v,message});if e==nil{_ = writeSmall(root,"upgrade-state.json",string(b))}
  updateStatus(root,message)
 }
}''','''type upgradeReport func(string,string,string)
func writeUpgradeState(root string,s upgradeState){
 b,e:=json.Marshal(s);if e==nil{_ = writeSmall(root,"upgrade-state.json",string(b))}
}
func reportUpgrade(root,request string) upgradeReport {
 return func(phase,v,message string){
  writeUpgradeState(root,upgradeState{Request:request,Phase:phase,Version:v,Message:message})
  updateStatus(root,message)
 }
}''')
edit("upgrade_123.go","fetch upgradeFetch,report upgradeReport)(manifest,error){", """fetch upgradeFetch,download assetDownload,report upgradeReport,request string)(manifest,error){
 return prepareUpgradeType(root,key,fetch,download,report,request,false)
}
func prepareUpgradeType(root string,key ed25519.PublicKey,fetch upgradeFetch,download assetDownload,report upgradeReport,request string,cef bool)(manifest,error){
 folder,metadata,signature:=updateNames(cef)
 tagSuffix:="";if cef{tagSuffix="-cef-preview"}""")
edit("upgrade_123.go","floor:=installedVersion(root)\n report","floor:=installedVersion(root);if cef{floor=cefUpdateFloor(root)}\n report")
edit("upgrade_123.go", 'v:=strings.TrimPrefix(r.Tag_name,"v")', 'v:=strings.TrimSuffix(strings.TrimPrefix(r.Tag_name,"v"),tagSuffix)')
edit("upgrade_123.go", 'return newer(strings.TrimPrefix(releases[i].Tag_name,"v"),strings.TrimPrefix(releases[j].Tag_name,"v"))', 'return newer(strings.TrimSuffix(strings.TrimPrefix(releases[i].Tag_name,"v"),tagSuffix),strings.TrimSuffix(strings.TrimPrefix(releases[j].Tag_name,"v"),tagSuffix))')
edit("upgrade_123.go", 'r.Tag_name!="v"+v', 'r.Tag_name!="v"+v+tagSuffix')
edit("upgrade_123.go", '!files["update.json"]||!files["update.sig"]||!files[installerName(v)]', '!files[metadata]||!files[signature]||!files[assetName(v,cef)]')
edit("upgrade_123.go", 'prefix+"update.json"', 'prefix+metadata')
edit("upgrade_123.go", 'prefix+"update.sig"', 'prefix+signature')
edit("upgrade_123.go", 'verifyManifest(data,sig,key,floor)', 'verifyManifestType(data,sig,key,floor,cef)')
edit("upgrade_123.go", 'pending(root,key,floor)', 'pendingType(root,key,floor,cef)')
edit("upgrade_123.go", 'filepath.Join(stage,"update.json")', 'filepath.Join(stage,metadata)')
edit("upgrade_123.go", 'filepath.Join(stage,"update.sig")', 'filepath.Join(stage,signature)')
edit("upgrade_123.go", 'dir:=filepath.Join(root,"pending-update")', 'dir:=filepath.Join(root,folder)')
edit("upgrade_123.go",'''  bin,e:=fetch(prefix+m.File,m.Size);if e!=nil{return m,e};if int64(len(bin))!=m.Size{return m,errors.New("update size mismatch")}
  stage,e:=os.MkdirTemp(root,".pending-");if e!=nil{return m,e};defer os.RemoveAll(stage)
  path:=filepath.Join(stage,m.File)
  if e=os.WriteFile(path,bin,0700);e!=nil{return m,e};if e=verifyHash(path,m.SHA256);e!=nil{return m,e}''','''  stage,e:=os.MkdirTemp(root,".pending-");if e!=nil{return m,e};defer os.RemoveAll(stage)
  path:=filepath.Join(stage,m.File)
  if e=download(prefix+m.File,path,m,func(received,total int64){
   writeUpgradeState(root,upgradeState{Request:request,Phase:"downloading",Version:v,Received:received,Total:total,Message:"Downloading signed update "+v+"..."})
  },func(){report("verifying",v,"Verifying downloaded update "+v+"...")});e!=nil{return m,e}''')
edit("upgrade_123.go","prepareUpgrade(root,key,fetchUpdate,report)", "prepareUpgrade(root,key,fetchUpdate,downloadAsset,report,request)")
# Confirm the exact staged release is still public before explicit restart.
edit("upgrade_123.go","if err:=installUpgrade(root,key,expected,report);err!=nil{",'''if err:=func()error{
   cached,_,err:=pending(root,key,installedVersion(root));if err!=nil{return err}
   // A restart may install ONLY the selected and already downloaded package;
   // never start a new large transfer after the user closes their browser.
   refuseDownload:=func(string,string,manifest,func(int64,int64),func())error{return errors.New("Update changed; check again from the browser")}
   confirmed,err:=prepareUpgrade(root,key,fetchUpdate,refuseDownload,report,request)
   if err!=nil{return err}
   if cached!=confirmed||confirmed.Version!=expected{return errors.New("Prepared update withdrawn or changed")}
   return installUpgrade(root,key,expected,report)
  }();err!=nil{''')
edit("upgrade_123_test.go",'import("crypto/ed25519"', 'import("bytes";"crypto/ed25519"')
edit("upgrade_123_test.go",' var phase string;report:=', ''' download:=func(url,path string,m manifest,progress func(int64,int64),verifying func()) error {
  payload,e:=fetch(url,m.Size);if e!=nil{return e}
  checking:=func(){
   b,e:=os.ReadFile(filepath.Join(root,"upgrade-state.json"));var s upgradeState
   if e!=nil||json.Unmarshal(b,&s)!=nil||s.Request!="123"||s.Phase!="downloading"||s.Received!=m.Size||s.Total!=m.Size{t.Fatalf("download byte state: %s %v",b,e)}
   verifying()
  }
  return storeAsset(bytes.NewReader(payload),int64(len(payload)),path,m,progress,checking)
 }
 var phase string;report:=''')
p=root/"upgrade_123_test.go"
s=p.read_text()
if s.count("prepareUpgrade(root,pub,fetch,report)")!=4:
    raise SystemExit("unexpected test call count")
p.write_text(s.replace("prepareUpgrade(root,pub,fetch,report)",'prepareUpgrade(root,pub,fetch,download,report,"123")'))
for name in ["stream.go", "stream_test.go","cef_payload.go","cef_payload_test.go"]:
    shutil.copyfile(here/name,root/name)

edit("setup.go","func main() {\n\tbase", """func main() {
 if cefPreviewOnly { runCefPreviewMode(); return }
 base""")
for name in ["cef_runtime.go","cef_disabled.go"]:
    shutil.copyfile(here/name,root/name)
if len(sys.argv)>2:
    shutil.copyfile(sys.argv[2],root/"pip-test.webm")
shutil.copyfile(here/"cef_native_test.go",root/"cef_native_test.go")
