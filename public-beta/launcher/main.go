// The small compatibility launcher preserves existing 1.2.x shortcut paths.
// CEF and its DLLs remain together in an immutable versioned directory.
package main

import (
    "fmt"
    "os"
    "os/exec"
    "path/filepath"
    "strings"
    "syscall"
    "unsafe"
)

const engineVersion="1.3.0"

func enginePath()(string,error){
    local:=os.Getenv("LOCALAPPDATA")
    if !filepath.IsAbs(local){return "",fmt.Errorf("LOCALAPPDATA unavailable")}
    base:=filepath.Join(local,"Programs","Hwigoat Rust")
    self,e:=os.Executable()
    if e!=nil{return "",e}
    dir:=filepath.Dir(self)
    valid:=false
    for _,sub:=range []string{"","0.5.3","0.5.2","0.5.1","0.5.0"}{
        if strings.EqualFold(dir,filepath.Join(base,sub)){valid=true;break}
    }
    if !valid{return "",fmt.Errorf("This launcher must be installed through the official Public Beta installer")}
    path:=filepath.Join(base,"cef-engines",engineVersion,"HwigoatRustCef.exe")
    info,e:=os.Lstat(path)
    if e!=nil||!info.Mode().IsRegular(){return "",fmt.Errorf("CEF 엔진 파일이 없거나 손상되었습니다. 이 전환 설치 관리자는 같은 버전을 복구할 수 없습니다. 브라우저 프로필을 삭제하지 마세요.")}
    return path,nil
}

func fail(e error){
    message,_:=syscall.UTF16PtrFromString(e.Error())
    caption,_:=syscall.UTF16PtrFromString("Hwigoat Rust 1.3.0 Public Beta")
    syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(0,uintptr(unsafe.Pointer(message)),uintptr(unsafe.Pointer(caption)),0x10)
    os.Exit(1)
}

func main(){
    engine,e:=enginePath()
    // Installer health check must report a nonzero exit, not open a dialog.
    if len(os.Args)==2&&os.Args[1]=="--verify-launch"{
        if e==nil{e=checkIsolatedShell(engine)}
        if e!=nil{fmt.Fprintln(os.Stderr,e);os.Exit(1)}
        return
    }
    if e!=nil{fail(e)}
    if len(os.Args)>2||(len(os.Args)==2&&!strings.HasPrefix(os.Args[1],"--url=")){
        fail(fmt.Errorf("Unsupported browser arguments"))
    }
    cmd:=exec.Command(engine,os.Args[1:]...)
    cmd.Dir=filepath.Dir(engine)
    if e=cmd.Run();e!=nil{fail(fmt.Errorf("CEF browser exited: %w",e))}
}
