package main

import (
 "crypto/ed25519"
 "encoding/json"
 "errors"
 "fmt"
 "os"
 "os/exec"
 "path/filepath"
 "sort"
 "strconv"
 "strings"
 "time"
)

type upgradeState struct { Request string `json:"request"`; Phase string `json:"phase"`; Version string `json:"version"`; Message string `json:"message"` }
type upgradeFetch func(string,int64)([]byte,error)
type upgradeReport func(string,string,string)
func reportUpgrade(root,request string) upgradeReport {
 return func(phase,v,message string){
  b,e:=json.Marshal(upgradeState{request,phase,v,message});if e==nil{_ = writeSmall(root,"upgrade-state.json",string(b))}
  updateStatus(root,message)
 }
}
func validRequest(s string)bool{
 if len(s)==0||len(s)>64{return false};for _,c:=range s{if c!='-'&&(c<'0'||c>'9'){return false}};return true
}
// Every start/exit performs a fresh release lookup. A cached installer is used
// only if it matches the freshly verified manifest. All payload checks remain.
func prepareUpgrade(root string,key ed25519.PublicKey,fetch upgradeFetch,report upgradeReport)(manifest,error){
 floor:=installedVersion(root)
 report("checking","","Checking official releases...")
 raw,e:=fetch(releaseAPI,2<<20);if e!=nil{return manifest{},e}
 var releases []release;if e=json.Unmarshal(raw,&releases);e!=nil{return manifest{},e}
 sort.SliceStable(releases,func(i,j int)bool{return newer(strings.TrimPrefix(releases[i].Tag_name,"v"),strings.TrimPrefix(releases[j].Tag_name,"v"))})
 for _,r:=range releases{
  v:=strings.TrimPrefix(r.Tag_name,"v")
  if r.Draft||r.Tag_name!="v"+v||!newer(v,floor){continue}
  files:=map[string]bool{};for _,a:=range r.Assets{files[a.Name]=true}
  if !files["update.json"]||!files["update.sig"]||!files[installerName(v)]{continue}
  prefix:=releaseBase+r.Tag_name+"/"
  data,e:=fetch(prefix+"update.json",8192);if e!=nil{return manifest{},e}
  sig,e:=fetch(prefix+"update.sig",1024);if e!=nil{return manifest{},e}
  m,e:=verifyManifest(data,sig,key,floor);if e!=nil{return m,e};if m.Version!=v{return m,errors.New("release tag mismatch")}
  if cached,_,e:=pending(root,key,floor);e==nil&&cached==m{
   report("ready",v,"Verified update "+v+" ready.");return m,nil
  }
  report("downloading",v,"Downloading signed update "+v+"...")
  bin,e:=fetch(prefix+m.File,m.Size);if e!=nil{return m,e};if int64(len(bin))!=m.Size{return m,errors.New("update size mismatch")}
  stage,e:=os.MkdirTemp(root,".pending-");if e!=nil{return m,e};defer os.RemoveAll(stage)
  path:=filepath.Join(stage,m.File)
  if e=os.WriteFile(path,bin,0700);e!=nil{return m,e};if e=verifyHash(path,m.SHA256);e!=nil{return m,e}
  if e=os.WriteFile(filepath.Join(stage,"update.json"),data,0600);e!=nil{return m,e}
  if e=os.WriteFile(filepath.Join(stage,"update.sig"),sig,0600);e!=nil{return m,e}
  dir:=filepath.Join(root,"pending-update");if e=os.RemoveAll(dir);e!=nil{return m,e};if e=os.Rename(stage,dir);e!=nil{return m,e}
  report("ready",v,"Verified update "+v+" ready.");return m,nil
 }
 report("current","","No newer signed release found.");return manifest{},nil
}
func waitUpgradeParent(pid string)error{
 n,e:=strconv.ParseUint(pid,10,32);if e!=nil||n==0{return errors.New("invalid browser process ID")}
 c:=exec.Command("powershell.exe","-NoProfile","-NonInteractive","-Command",fmt.Sprintf("if(Get-Process -Id %d -ErrorAction SilentlyContinue){Wait-Process -Id %d -Timeout 25 -ErrorAction Stop}",n,n));hideUpgradeProcess(c)
 if e=c.Run();e!=nil{return errors.New("browser not closed; update deferred")};return nil
}
func installUpgrade(root string,key ed25519.PublicKey,expected string,report upgradeReport)error{
 m,path,e:=pending(root,key,installedVersion(root));if e!=nil{return e};if m.Version!=expected{return errors.New("prepared version changed; update deferred")}
 release,e:=acquireUpgradeGate();if e!=nil{return e};defer release()
 // The installer independently refuses to patch a running browser and checks
 // its installed binary with smoke tests and rollback on failure.
 report("installing",m.Version,"Installing signed update "+m.Version+"...")
 c:=exec.Command(path,"--automatic");c.Dir=root;c.Env=envWith(os.Environ(),"HWIGOAT_AUTOMATIC=1");hideUpgradeProcess(c)
 if e=c.Run();e!=nil{return fmt.Errorf("installer failed; see install.log: %w",e)}
 if recordedVersion(root)!=m.Version{return errors.New("update not confirmed; see install.log")}
 _=os.RemoveAll(filepath.Join(root,"pending-update"))
 report("installed",m.Version,"Installed "+m.Version+".");return nil
}
func relaunchUpgradeBrowser()error{
 base:=filepath.Join(os.Getenv("LOCALAPPDATA"),"Programs","Hwigoat Rust")
 path:=filepath.Join(installDir(base),"Hwigoat Rust.exe");if !exists(path){return errors.New("installed browser not found")}
 c:=exec.Command(path);c.Dir=filepath.Dir(path)
 for _,item:=range os.Environ(){k,_,_:=strings.Cut(item,"=");if !strings.EqualFold(k,"HWIGOAT_AUTOMATIC")&&!strings.EqualFold(k,"HWIGOAT_SMOKE_FILE")&&!strings.EqualFold(k,"HWIGOAT_LAUNCH_MARK"){c.Env=append(c.Env,item)}}
 if e:=c.Start();e!=nil{return e};return c.Process.Release()
}
// Startup only prepares; exit checks again; explicit restart uses the already
// prepared signed payload, without another release lookup.
func runUpgradeMode(root string)bool{
 if len(os.Args)<2{return false}
 mode:=os.Args[1];if mode!="--upgrade-start"&&mode!="--upgrade-exit"&&mode!="--upgrade-restart"{return false}
 if (mode=="--upgrade-start"&&len(os.Args)!=3)||(mode=="--upgrade-exit"&&len(os.Args)!=4)||(mode=="--upgrade-restart"&&len(os.Args)!=5){return true}
 request:=os.Args[len(os.Args)-1];if !validRequest(request){return true}
 report:=reportUpgrade(root,request)
 fail:=func(e error){report("error","","Update deferred: "+e.Error());_ = writeSmall(root,"upgrade-last-error.txt",e.Error())}
 key,e:=trustedKey();if e!=nil{fail(e);return true}
 if mode!="--upgrade-start"{if e=waitUpgradeParent(os.Args[2]);e!=nil{fail(e);return true}}
 unlock,e:=acquireSetupLock(filepath.Join(root,"update-agent-lock"))
 deadline:=time.Now().Add(5*time.Minute)
 for e!=nil&&time.Now().Before(deadline){time.Sleep(500*time.Millisecond);unlock,e=acquireSetupLock(filepath.Join(root,"update-agent-lock"))}
 if e!=nil{fail(e);return true};defer unlock()
 if mode=="--upgrade-restart"{
  expected:=os.Args[3];if _,ok:=parseVersion(expected);!ok{fail(errors.New("invalid expected version"));return true}
  // Reopen the previous version on a failed restart only when its exact
  // executable and version ledger still match the pre-install state.
  base:=filepath.Join(os.Getenv("LOCALAPPDATA"),"Programs","Hwigoat Rust")
  oldPath:=filepath.Join(installDir(base),"Hwigoat Rust.exe")
  oldHash,hashErr:=fileHash(oldPath);oldVersion:=recordedVersion(root)
  if err:=installUpgrade(root,key,expected,report);err!=nil{
   fail(err)
   if hashErr==nil&&oldVersion!=""&&recordedVersion(root)==oldVersion&&verifyHash(oldPath,oldHash)==nil{_ = relaunchUpgradeBrowser()}
   return true
  }
  _=os.Remove(filepath.Join(root,"upgrade-last-error.txt"))
  if err:=relaunchUpgradeBrowser();err!=nil{fail(err)};return true
 }
 m,e:=prepareUpgrade(root,key,fetchUpdate,report);if e!=nil{fail(e);return true}
 if mode=="--upgrade-exit"&&m.Version!=""{
  if e=installUpgrade(root,key,m.Version,report);e!=nil{fail(e);return true}
  _=os.Remove(filepath.Join(root,"upgrade-last-error.txt"))
 }
 return true
}
