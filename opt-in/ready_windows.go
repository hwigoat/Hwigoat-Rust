//go:build windows

package main

import (
	"crypto/rand"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"unsafe"
)

func linked(st os.FileInfo) bool {
	data, ok := st.Sys().(*syscall.Win32FileAttributeData)
	return !ok || data.FileAttributes&0x400 != 0
}
func ready(pid int) error {
	script := fmt.Sprintf(`$ErrorActionPreference='Stop'
 $p=Get-Process -Id %d
 $until=[DateTime]::UtcNow.AddSeconds(50)
 do {
  $p.Refresh()
  if($p.HasExited){exit 2}
  if($p.MainWindowHandle -ne [IntPtr]::Zero -and $p.MainWindowTitle -ceq 'Hwigoat The Next 1.3.0b | Public Beta' -and $p.Responding){ exit 0 }
  Start-Sleep -Milliseconds 200
 } while([DateTime]::UtcNow -lt $until)
 exit 3`, pid)
	c := exec.Command("powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script)
	hideUpgradeProcess(c)
	if c.Run() != nil {
		return errors.New("beta window did not become ready")
	}
	return nil
}

var (
	sysK        = syscall.NewLazyDLL("kernel32.dll")
	dialog      = syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW")
	eventHandle uintptr
	supervised  *exec.Cmd
)

func message(title, body string, flags uintptr) uintptr {
	t, _ := syscall.UTF16PtrFromString(title)
	b, _ := syscall.UTF16PtrFromString(body)
	result, _, _ := dialog.Call(0, uintptr(unsafe.Pointer(b)), uintptr(unsafe.Pointer(t)), flags|0x10000|0x40000)
	runtime.KeepAlive(t)
	runtime.KeepAlive(b)
	return result
}
func confirm(again bool) bool {
	title := "휘고트 1.2.6 복귀"
	body := "1.2.6으로 돌아가시겠습니까?\n\n저장하지 않은 작업을 먼저 저장하세요. 베타 창을 정상 종료하고 기존 바로가기와 안정판 프로필로 돌아갑니다.\n베타 프로필은 따로 보존됩니다. 베타에서 변경한 내용은 안정판으로 자동 합쳐지지 않습니다.\n\n나중에 베타를 다시 선택하려면 안정판을 닫고 시작 메뉴에서 ‘휘고트 베타 선택’을 여세요."
	if again {
		title = "휘고트 베타 선택"
		body = "안정판을 닫은 후 선택 화면이 있는 1.2.6을 여시겠습니까?\n자동으로 베타로 전환하지 않습니다. 설정에서 다시 확인하면 분리 보존한 베타 프로필로 돌아갑니다."
	}
	return message(title, body, 4|0x20|0x100) == 6 // Yes/No, default No.
}
func alert(body string) { message("휘고트 전환 안내", body, 0x30) }
func checkIdle(root string) error {
	if e := os.Setenv("HWIGOAT_AUTOMATIC", "1"); e != nil {
		return e
	}
	if e := closeBrowser(root); e != nil {
		return e
	}
	engine := filepath.Join(root, betaDir, "installed", "engine", "HwigoatRustCef.exe")
	return ps(envWith(os.Environ(), "EXPECTED_ENGINE="+engine), `$ErrorActionPreference="Stop"
 foreach($p in @(Get-Process -Name HwigoatRustCef -ErrorAction SilentlyContinue)){
  if(!$p.Path -or ($p.Path -eq $env:EXPECTED_ENGINE)){exit 1}
 }`)
}
func registerReturn(root string) error {
	agent := filepath.Join(root, "update-agent-"+deploymentID+".exe")
	return ps(envWith(os.Environ(), "RETURN_AGENT="+agent), `$ErrorActionPreference="Stop"
 $dir=[Environment]::GetFolderPath('Programs')
 if(!$dir){throw 'No start menu'}
 $ws=New-Object -ComObject WScript.Shell
 foreach($entry in @(@('휘고트 1.2.6 복귀','--return-stable'),@('휘고트 베타 선택','--choose-again'))){
  $path=Join-Path $dir ($entry[0]+'.lnk')
  if((Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Unexpected link'}
  $link=$ws.CreateShortcut($path);$link.TargetPath=$env:RETURN_AGENT;$link.Arguments=$entry[1]
  $link.WorkingDirectory=Split-Path $env:RETURN_AGENT;$link.WindowStyle=7;$link.Save()
  $v=$ws.CreateShortcut($path)
  if($v.TargetPath -ne $env:RETURN_AGENT -or $v.Arguments -cne $entry[1]){throw 'Shortcut mismatch'}
 }`)
}
func watchNext(c *exec.Cmd) error {
	var nonce [16]byte
	if _, err := rand.Read(nonce[:]); err != nil {
		return err
	}
	token := fmt.Sprintf("%x", nonce)
	name, _ := syscall.UTF16PtrFromString("Local\\HwigoatReturn-" + token)
	h, _, err := sysK.NewProc("CreateEventW").Call(0, 0, 0, uintptr(unsafe.Pointer(name)))
	runtime.KeepAlive(name)
	if h == 0 || err == syscall.Errno(183) {
		return errors.New("event unavailable")
	}
	eventHandle = h
	c.Env = envWith(c.Env, "HWIGOAT_RETURN_EVENT="+token)
	if e := c.Start(); e != nil {
		return e
	}
	supervised = c
	return ready(c.Process.Pid)
}
func monitor(root string) {
	if supervised == nil {
		return
	}
	defer syscall.CloseHandle(syscall.Handle(eventHandle))
	proc, err := syscall.OpenProcess(0x00100000, false, uint32(supervised.Process.Pid))
	if err != nil {
		return
	}
	defer syscall.CloseHandle(proc)
	handles := [2]uintptr{uintptr(proc), eventHandle}
	for {
		result, _, _ := sysK.NewProc("WaitForMultipleObjects").Call(2, uintptr(unsafe.Pointer(&handles[0])), 0, 0xffffffff)
		runtime.KeepAlive(handles)
		if result != 1 {
			return
		}
		if !confirm(false) {
			continue
		}
		// Only request an ordinary close of the exact supervised process. CEF
		// retains its own download, detached-window and save-failure close guards.
		cmd := exec.Command("powershell.exe", "-NoProfile", "-NonInteractive", "-Command", fmt.Sprintf(`$ErrorActionPreference="Stop"
   $p=Get-Process -Id %d
   if($p.Path -ne $env:EXPECTED_ENGINE -or !$p.CloseMainWindow()){exit 1}
   if(!$p.WaitForExit(35000) -or $p.ExitCode -ne 0){exit 2}`, supervised.Process.Pid))
		cmd.Env = envWith(os.Environ(), "EXPECTED_ENGINE="+supervised.Path)
		hideUpgradeProcess(cmd)
		if cmd.Run() != nil {
			alert("베타 창이 정상적으로 닫히지 않았습니다. 저장과 다운로드를 마친 후 다시 시도하세요.")
			continue
		}
		finishReturn(root, false)
		return
	}
}

// The selector waits on an anonymous pipe so its PID cannot be recycled
// between parent verification and acceptance of the one-shot command.
func selectorParent(root, pid string) bool {
	ppid := os.Getppid()
	if ppid <= 0 || fmt.Sprint(ppid) != pid {
		return false
	}
	exe, e := standardPaths(root)
	if e != nil || anchor(root, false) != nil || verifyHash(exe, hashBytes(prebuiltBinary)) != nil {
		return false
	}
	h, e := syscall.OpenProcess(0x1000, false, uint32(ppid))
	if e != nil {
		return false
	}
	defer syscall.CloseHandle(h)
	buf := make([]uint16, 32768)
	n := uint32(len(buf))
	ok, _, _ := sysK.NewProc("QueryFullProcessImageNameW").Call(uintptr(h), 0, uintptr(unsafe.Pointer(&buf[0])), uintptr(unsafe.Pointer(&n)))
	return ok != 0 && strings.EqualFold(syscall.UTF16ToString(buf[:n]), exe)
}
