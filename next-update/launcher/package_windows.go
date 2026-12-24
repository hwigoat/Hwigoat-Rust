//go:build windows

package main

import (
 "bytes"
 "context"
 "crypto/ed25519"
 "crypto/sha256"
 "encoding/hex"
 "encoding/json"
 "errors"
 "os"
 "os/exec"
 "path/filepath"

 update ".."
)

const setupExe = "Hwigoat-Next-Setup.exe"
const installedExe = "Hwigoat-Next.exe"

// Embedding both pins selects the local fixed-entry setup layout. A partial
// configuration fails closed. Leaving both unset preserves the historical
// fixture/legacy handoff path on this verification-only branch.
var fixedEntryDigest string
var fixedWorkerDigest string

// Package layout: the setup EXE and a verified three-file bundle/ directory.
// Never copy a loose browser or other user-provided paths into the slots.
func installPackage(ctx context.Context, i *update.Installer, root string, k ed25519.PublicKey) error {
 self,err:=os.Executable()
 if err!=nil{return err}
 source:=filepath.Join(filepath.Dir(self),"bundle")
 raw,err:=readBounded(filepath.Join(source,"next-webview2-update.json"),8192)
 if err!=nil{return err}
 var hint struct{ Version string `json:"version"` }
 if err:=json.Unmarshal(raw,&hint);err!=nil{return err}
 sig,err:=readBounded(filepath.Join(source,"next-webview2-update.sig"),88)
 if err!=nil{return err}
 a,err:=update.Verify(hint.Version,"1.3.1",raw,sig,k)
 if err!=nil{return err}
 zip,err:=readBounded(filepath.Join(source,"Hwigoat-The-Next-"+a.Version()+"-Windows-x64.zip"),32<<20)
 if err!=nil{return err}
 staged,err:=a.Stage(bytes.NewReader(zip))
 if err!=nil{return err}
 staged.Discard()
 var helper string
 if fixedEntryDigest!="" || fixedWorkerDigest!="" {
  helper,err=update.InstallFixedEntry(root,source,fixedEntryDigest,fixedWorkerDigest)
  if err!=nil{return err}
 }
 existing,err:=i.OpenActive()
 if err==nil {
    tag:=existing.Version()
    if err:=existing.Close();err!=nil{return err}
    if tag!=a.Version(){return errors.New("open the installed launcher to manage an existing version")}
 } else {
    if err:=installBundle(ctx,i,true,a.Version(),source,k);err!=nil{return err}
 }
 if helper=="" {
  helper,err=placeLauncher(root,self)
  if err!=nil{return err}
 }
 if err:=makeLinks(ctx,helper);err!=nil{return err}
 return setupInterface(ctx,i,func()error{return nil})
}

// Hash-addressed copies preserve already-working helpers. A partial write
// cannot be launched. A racing repeat with identical bytes is harmless.
func placeLauncher(root,self string)(string,error){
 b,err:=readBounded(self,32<<20)
 if err!=nil{return "",err}
 sum:=sha256.Sum256(b)
 dir:=filepath.Join(root,"launcher",hex.EncodeToString(sum[:]))
 if err:=os.MkdirAll(dir,0700);err!=nil{return "",err}
 dst:=filepath.Join(dir,installedExe)
 same:=func()bool{v,e:=readBounded(dst,32<<20);return e==nil&&sha256.Sum256(v)==sum}
 if same(){return dst,nil}
 if _,err:=os.Lstat(dst);!errors.Is(err,os.ErrNotExist) {
  return "",errors.New("refusing to replace an occupied launcher file")
 }
 f,err:=os.CreateTemp(dir,"launcher-*.tmp")
 if err!=nil{return "",err}
 defer os.Remove(f.Name())
 _,err=f.Write(b)
 if err!=nil{f.Close();return "",err}
 if err:=f.Sync();err!=nil{f.Close();return "",err}
 if err:=f.Close();err!=nil{return "",err}
 if err:=os.Rename(f.Name(),dst);err!=nil&&!same(){return "",err}
 if !same(){return "",errors.New("installed launcher content mismatch")}
 return dst,nil
}

func makeLinks(ctx context.Context,helper string)error{
 // Static script only: all paths are read as data, never interpolated into
 // PowerShell source. No admin privileges, registry/default-browser changes,
 // execution-policy override, or third-party program paths.
 windows:=os.Getenv("SystemRoot")
 if !filepath.IsAbs(windows){return errors.New("missing Windows system location")}
 ps:=filepath.Join(windows,"System32","WindowsPowerShell","v1.0","powershell.exe")
 cmd:=exec.CommandContext(ctx,ps,"-NoProfile","-NonInteractive","-WindowStyle","Hidden","-Command",createLinksScript)
 cmd.Env=append(processEnv(""),"HWIGOAT_NEXT_SHORTCUT_EXE="+helper)
 return cmd.Run()
}

const createLinksScript = `
$ErrorActionPreference='Stop'
$programs=[Environment]::GetFolderPath('Programs')
if (!$programs) { throw 'No per-user Programs location' }
$dir=Join-Path $programs 'Hwigoat Browser (The Next)'
[void][IO.Directory]::CreateDirectory($dir)
$helper=$env:HWIGOAT_NEXT_SHORTCUT_EXE
$ws=New-Object -ComObject WScript.Shell
foreach ($entry in @(
 @{ Name='Hwigoat Browser.lnk'; Flags='--launch' },
 @{ Name='Update settings.lnk'; Flags='--update-settings-ui' },
 @{ Name='Public beta settings.lnk'; Flags='--beta-settings-ui' },
 @{ Name='Import previous data.lnk'; Flags='--import-legacy-menu' },
 @{ Name='Import CEF beta data.lnk'; Flags='--import-cef-standalone-menu' },
 @{ Name='Import installed CEF beta data.lnk'; Flags='--import-cef-installed-menu' },
 @{ Name='Version recovery.lnk'; Flags='--recovery-ui' }
)) {
 $p=Join-Path $dir $entry.Name
 $temp=Join-Path $dir ([Guid]::NewGuid().ToString('N')+'.lnk')
 try {
  $shortcut=$ws.CreateShortcut($temp)
  $shortcut.TargetPath=$helper
  $shortcut.Arguments=$entry.Flags
  $shortcut.WorkingDirectory=[IO.Path]::GetDirectoryName($helper)
  $shortcut.Save()
  if ([IO.File]::Exists($p)) {[IO.File]::Replace($temp,$p,[NullString]::Value)}
  else {[IO.File]::Move($temp,$p)}
 } finally {
  if ([IO.File]::Exists($temp)) {[IO.File]::Delete($temp)}
 }
}
`
