//go:build windows

package main

import("os/exec";"syscall";"unsafe";"fmt")
func hideUpgradeProcess(c *exec.Cmd){c.SysProcAttr=&syscall.SysProcAttr{HideWindow:true,CreationFlags:0x08000000}}
func acquireUpgradeGate()(func(),error){
 k:=syscall.NewLazyDLL("kernel32.dll");create:=k.NewProc("CreateMutexW");closeHandle:=k.NewProc("CloseHandle")
 name,_:=syscall.UTF16PtrFromString(`Local\HwigoatRustUpgradeInstall`)
 h,_,err:=create.Call(0,0,uintptr(unsafe.Pointer(name)))
 if h==0{return nil,fmt.Errorf("upgrade gate: %v",err)}
 if err==syscall.Errno(183){closeHandle.Call(h);return nil,fmt.Errorf("upgrade installation already in progress")}
 return func(){closeHandle.Call(h)},nil
}
