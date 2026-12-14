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
	"time"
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
func processImage(pid uint32) (string, error) {
	h, e := syscall.OpenProcess(0x1000, false, pid)
	if e != nil {
		return "", e
	}
	defer syscall.CloseHandle(h)
	buf := make([]uint16, 32768)
	n := uint32(len(buf))
	ok, _, err := sysK.NewProc("QueryFullProcessImageNameW").Call(uintptr(h), 0, uintptr(unsafe.Pointer(&buf[0])), uintptr(unsafe.Pointer(&n)))
	if ok == 0 {
		return "", err
	}
	return syscall.UTF16ToString(buf[:n]), nil
}
func engineIdle(engine string) bool {
	snap, e := syscall.CreateToolhelp32Snapshot(syscall.TH32CS_SNAPPROCESS, 0)
	if e != nil {
		return false
	}
	defer syscall.CloseHandle(snap)
	var item syscall.ProcessEntry32
	item.Size = uint32(unsafe.Sizeof(item))
	for e = syscall.Process32First(snap, &item); e == nil; e = syscall.Process32Next(snap, &item) {
		if !strings.EqualFold(syscall.UTF16ToString(item.ExeFile[:]), "HwigoatRustCef.exe") {
			continue
		}
		img, err := processImage(item.ProcessID)
		if err != nil || strings.EqualFold(img, engine) {
			return false
		}
	}
	return e == syscall.ERROR_NO_MORE_FILES
}
func checkIdle(root string) error {
	if e := os.Setenv("HWIGOAT_AUTOMATIC", "1"); e != nil {
		return e
	}
	if e := closeBrowser(root); e != nil {
		return errors.New("browser busy")
	}
	engine := filepath.Join(root, betaDir, "installed", "engine", "HwigoatRustCef.exe")
	deadline := time.Now().Add(10 * time.Second)
	for !engineIdle(engine) {
		if time.Now().After(deadline) {
			return errors.New("CEF busy")
		}
		time.Sleep(150 * time.Millisecond)
	}
	return nil
}
func registerReturn(root string) error {
	agent := filepath.Join(root, "update-agent-"+deploymentID+".exe")
	// WSH cannot save some Unicode shortcut names on a non-Korean system.
	// Verify an ASCII staging link, then use the Unicode Win32 replacement
	// in the same Programs directory. No user-supplied command or arguments.
	var buf [260]uint16
	res, _, _ := syscall.NewLazyDLL("shell32.dll").NewProc("SHGetFolderPathW").Call(0, 2, 0, 0, uintptr(unsafe.Pointer(&buf[0])))
	if res != 0 {
		return errors.New("start menu unavailable")
	}
	programs := syscall.UTF16ToString(buf[:])
	if !filepath.IsAbs(programs) || plain(programs, true) != nil {
		return errors.New("unsafe start menu")
	}
	for _, it := range []struct{ title, mode string }{{"휘고트 1.2.6 복귀", "--return-stable"}, {"휘고트 베타 선택", "--choose-again"}} {
		dst := filepath.Join(programs, it.title+".lnk")
		if _, e := os.Lstat(dst); e == nil {
			if e = plain(dst, false); e != nil {
				return e
			}
		} else if !os.IsNotExist(e) {
			return e
		}
		var rnd [16]byte
		if _, e := rand.Read(rnd[:]); e != nil {
			return e
		}
		tmp := filepath.Join(programs, fmt.Sprintf("Hwigoat-%x.lnk", rnd))
		defer os.Remove(tmp)
		if e := ps(envWith(os.Environ(), "RETURN_AGENT="+agent, "RETURN_LINK="+tmp, "RETURN_MODE="+it.mode), `$ErrorActionPreference="Stop"
 $ws=New-Object -ComObject WScript.Shell
 $path=$env:RETURN_LINK
 if(Test-Path -LiteralPath $path){throw "link conflict"}
 $link=$ws.CreateShortcut($path);$link.TargetPath=$env:RETURN_AGENT;$link.Arguments=$env:RETURN_MODE
 $link.WorkingDirectory=(Split-Path $env:RETURN_AGENT);$link.WindowStyle=7;$link.Save()
 $v=$ws.CreateShortcut($path)
 if($v.TargetPath -ne $env:RETURN_AGENT -or $v.Arguments -cne $env:RETURN_MODE){throw "Shortcut mismatch"}`); e != nil {
			return e
		}
		if e := plain(tmp, false); e != nil {
			return e
		}
		digest, e := fileHash(tmp)
		if e != nil {
			return e
		}
		if e = moveReplace(tmp, dst); e != nil {
			return e
		}
		if e = verifyHash(dst, digest); e != nil {
			return e
		}
	}
	return nil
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
	proc, err := syscall.OpenProcess(0x00101000, false, uint32(supervised.Process.Pid))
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
		if !closeSupervised(proc, supervised) {
			_ = writeSmall(root, "return-result.txt", "close blocked")
			alert("베타 창이 정상적으로 닫히지 않았습니다. 저장과 다운로드를 마친 후 다시 시도하세요.")
			continue
		}
		finishReturn(root, false)
		return
	}
}

// Use the handle of the process we actually launched, never a process name,
// a newly assigned PID or a shell's view of an already-closed window.
func closeSupervised(proc syscall.Handle, c *exec.Cmd) bool {
	pid := uint32(c.Process.Pid)
	path, e := processImage(pid)
	if e != nil || !strings.EqualFold(path, c.Path) {
		return false
	}
	// CloseMainWindow sends WM_CLOSE and respects CEF's own close guards.
	cmd := exec.Command("powershell.exe", "-NoProfile", "-NonInteractive", "-Command", fmt.Sprintf(`$ErrorActionPreference="Stop"
    $p=Get-Process -Id %d
    if($p.Path -ne $env:EXPECTED_ENGINE -or !$p.CloseMainWindow()){exit 1}
    exit 0`, pid))
	cmd.Env = envWith(os.Environ(), "EXPECTED_ENGINE="+c.Path)
	hideUpgradeProcess(cmd)
	if cmd.Run() != nil {
		return false
	}
	outcome, e := syscall.WaitForSingleObject(proc, 35000)
	if e != nil || outcome != syscall.WAIT_OBJECT_0 {
		return false
	}
	var code uint32
	return syscall.GetExitCodeProcess(proc, &code) == nil && code == 0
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
	img, e := processImage(uint32(ppid))
	return e == nil && strings.EqualFold(img, exe)
}
