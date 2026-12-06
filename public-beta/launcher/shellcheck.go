package main

import (
    "errors"
    "fmt"
    "os"
    "os/exec"
    "path/filepath"
    "strings"
    "syscall"
    "time"
    "unsafe"
)

// Test exactly the launched process, not arbitrary windows. This is a
// real normal shell check, separate from the two-tab fixture/video check.
func checkShell(exe, profile string) error {
    cmd:=exec.Command(exe)
    cmd.Dir=filepath.Dir(exe)
    for _,entry:=range os.Environ(){
        key,_,_:=strings.Cut(entry,"=")
        if strings.EqualFold(key,"LOCALAPPDATA")||strings.HasPrefix(strings.ToUpper(key),"HWIGOAT_"){continue}
        cmd.Env=append(cmd.Env,entry)
    }
    cmd.Env=append(cmd.Env,"LOCALAPPDATA="+profile)
    if e:=cmd.Start();e!=nil{return e}
    done:=make(chan error,1)
    go func(){done<-cmd.Wait()}()
    user:=syscall.NewLazyDLL("user32.dll")
    var ready uintptr
    cb:=syscall.NewCallback(func(hwnd, _ uintptr) uintptr {
        var pid uint32
        user.NewProc("GetWindowThreadProcessId").Call(hwnd,uintptr(unsafe.Pointer(&pid)))
        if pid!=uint32(cmd.Process.Pid){return 1}
        visible,_,_:=user.NewProc("IsWindowVisible").Call(hwnd)
        if visible==0{return 1}
        buf:=make([]uint16,512)
        n,_,_:=user.NewProc("GetWindowTextW").Call(hwnd,uintptr(unsafe.Pointer(&buf[0])),uintptr(len(buf)))
        if n>0&&strings.HasSuffix(syscall.UTF16ToString(buf),"CEF UI ready"){ready=hwnd;return 0}
        return 1
    })
    deadline:=time.NewTimer(45*time.Second)
    defer deadline.Stop()
    tick:=time.NewTicker(150*time.Millisecond)
    defer tick.Stop()
    for{
        select{
        case e:=<-done:return fmt.Errorf("CEF normal shell exited before readiness: %v",e)
        case <-deadline.C:
            _=cmd.Process.Kill();<-done
            return errors.New("CEF normal shell did not acknowledge initial render")
        case <-tick.C:
            user.NewProc("EnumWindows").Call(cb,0)
            if ready==0{continue}
            ok,_,_:=user.NewProc("PostMessageW").Call(ready,0x0010,0,0)
            if ok==0{continue}
            select{
            case e:=<-done:return e
            case <-time.After(12*time.Second):
                _=cmd.Process.Kill();<-done
                return errors.New("CEF normal shell did not close after readiness")
            }
        }
    }
}

func checkIsolatedShell(exe string) error{
    root,e:=os.MkdirTemp("","hwigoat-public-beta-shell-")
    if e!=nil{return e}
    defer os.RemoveAll(root)
    return checkShell(exe,root)
}
