//go:build windows

// Explicit per-user companion installer. It never installs or modifies a browser.
package main

import (
 "errors"
 "fmt"
 "os"
 "os/exec"
 "path/filepath"
 "strings"
 "syscall"
 "unsafe"
 update ".."
)

var entryDigest, workerDigest string
var initialProductTag string // nonempty only for a specifically reviewed bundled initial product

func dialog(title,text string,mode uintptr) (uintptr,error) {
 t,e:=syscall.UTF16PtrFromString(title); if e!=nil{return 0,e}
 m,e:=syscall.UTF16PtrFromString(text); if e!=nil{return 0,e}
 r,_,e:=syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(0,uintptr(unsafe.Pointer(m)),uintptr(unsafe.Pointer(t)),mode)
 if r==0{return 0,e}
 return r,nil
}

func setup() error {
 cache,e:=os.UserCacheDir(); if e!=nil{return e}
 if !filepath.IsAbs(cache)||filepath.Clean(cache)!=cache{return errors.New("invalid per-user cache path")}
 root:=filepath.Join(cache,update.FixedEntryRootName)
 if e=os.Mkdir(root,0700); e!=nil&&!errors.Is(e,os.ErrExist){return e}
 self,e:=os.Executable();if e!=nil{return e}
 source:=filepath.Join(filepath.Dir(self),"bundle")
 info,e:=os.Lstat(source)
 if e!=nil||!info.IsDir()||info.Mode()&os.ModeSymlink!=0{return errors.New("missing ordinary updater bundle directory")}
 files,e:=os.ReadDir(source);if e!=nil{return e}
 if len(files)!=2||files[0].Name()!="dispatcher.exe"||files[1].Name()!="worker.exe"{return errors.New("unexpected files in standalone updater bundle")}
 target,e:=update.InstallFixedEntry(root,source,entryDigest,workerDigest)
 if e!=nil{return e}
 // Create just one app-owned status shortcut; never replace an existing different link.
 windows:=os.Getenv("SystemRoot")
 if !filepath.IsAbs(windows){return errors.New("missing Windows system location")}
 ps:=filepath.Join(windows,"System32","WindowsPowerShell","v1.0","powershell.exe")
 cmd:=exec.Command(ps,"-NoProfile","-NonInteractive","-WindowStyle","Hidden","-Command",shortcutScript)
 clean:=[]string{}
 for _,v:=range os.Environ(){if !strings.HasPrefix(strings.ToUpper(v),"HWIGOAT_STANDALONE_TARGET="){clean=append(clean,v)}}
 cmd.Env=append(clean,"HWIGOAT_STANDALONE_TARGET="+target)
 out,e:=cmd.CombinedOutput()
 if e!=nil{return fmt.Errorf("could not create the updater-only status link: %w: %s",e,strings.TrimSpace(string(out)))}
 return nil
}

const shortcutScript = `
$ErrorActionPreference='Stop'
$programs=[Environment]::GetFolderPath('Programs')
if (!$programs) { throw 'No per-user Programs directory' }
$folder=Join-Path $programs 'Hwigoat Updater'
if (Test-Path -LiteralPath $folder) {
  $d=Get-Item -LiteralPath $folder -Force
  if ((!$d.PSIsContainer) -or ($d.Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw 'Unsafe updater folder'}
} else {[void][IO.Directory]::CreateDirectory($folder)}
$link=Join-Path $folder 'Hwigoat Updater.lnk'
$target=$env:HWIGOAT_STANDALONE_TARGET
$ws=New-Object -ComObject WScript.Shell
if (Test-Path -LiteralPath $link) {
  $item=Get-Item -LiteralPath $link -Force
  if($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Refusing occupied updater link'}
  $old=$ws.CreateShortcut($link)
  if($old.TargetPath -ine $target -or $old.Arguments -cne '--updater-status-ui' -or $old.WorkingDirectory -ine [IO.Path]::GetDirectoryName($target)){throw 'Refusing existing foreign updater shortcut'}
  return
}
$tmp=Join-Path $folder ([Guid]::NewGuid().ToString('N')+'.lnk')
try {
 $l=$ws.CreateShortcut($tmp)
 $l.TargetPath=$target
 $l.Arguments='--updater-status-ui'
 $l.WorkingDirectory=[IO.Path]::GetDirectoryName($target)
 $l.Save()
 [IO.File]::Move($tmp,$link)
} finally { if([IO.File]::Exists($tmp)) {[IO.File]::Delete($tmp)} }
`

// Only a deliberately bootstrap-built Setup offers its fixed sibling package.
// No argument or environment variable selects a product directory. The
// installed, pinned worker verifies the embedded exact manifest pin and original
// product signature; user consent remains explicit and default No.
func offerInitialProduct() error {
 cache,e:=os.UserCacheDir();if e!=nil{return e}
 self,e:=os.Executable();if e!=nil{return e}
 dir:=filepath.Join(filepath.Dir(self),"initial-product")
 if !filepath.IsAbs(dir){return errors.New("invalid initial product path")}
 worker,guard,e:=update.OpenPinnedWorker(filepath.Join(cache,update.FixedEntryRootName),workerDigest)
 if e!=nil{return e}
 defer guard.Close()
 cmd:=exec.Command(worker,"--bootstrap-initial-ui",initialProductTag,dir)
 cmd.Dir=filepath.Dir(worker)
 cmd.Stdout,cmd.Stderr=os.Stdout,os.Stderr
 return cmd.Run()
}

func run(args []string) error {
 if len(args)==0 {
  intro:="업데이터만 설치합니다. 기존 브라우저, 프로필, 브라우저 바로가기는 변경하지 않습니다. 계속할까요?"
  if initialProductTag!=""{intro="업데이터를 먼저 설치합니다. 포함된 서명된 초기 브라우저 설치는 다음 단계에서 별도로 확인합니다. 기존 브라우저와 데이터는 자동 변경하지 않습니다. 계속할까요?"}
  r,e:=dialog("휘고트 업데이터 설치",intro,0x04|0x100|0x40)
  if e!=nil{return e};if r!=6{return nil}
  if e=setup();e!=nil{return e}
  if initialProductTag!=""{return offerInitialProduct()}
  _,e=dialog("휘고트 업데이터 설치","업데이터를 설치했습니다. 시작 메뉴의 휘고트 업데이터에서 관리 연결 상태를 확인하세요. 관리되지 않는 기존 브라우저는 자동 전환되지 않습니다.",0x40)
  return e
 }
 if len(args)==1&&args[0]=="--install-updater-only" {return setup()}
 return errors.New("usage: --install-updater-only")
}

func main(){
 if e:=run(os.Args[1:]);e!=nil{
  if len(os.Args)==1 {_,_=dialog("휘고트 업데이터 설치","설치하지 못했습니다.\n\n"+e.Error(),0x10)}
  fmt.Fprintln(os.Stderr,e);os.Exit(1)
 }
}
