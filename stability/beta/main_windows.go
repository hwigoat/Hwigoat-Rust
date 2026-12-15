// Beta-only side-by-side supervisor. Never edits the signed 1.3.0b installation,
// the stable launcher, update queue, rollback shortcuts or stable receipt.
package main

import (
	"crypto/rand"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"unsafe"
)

const bootstrap = "NextBeta.exe"
const pinnedZip = "433c37ee557ee275e101c40b8911cdabed84c26696a4125e4af1ef807baa6842"

var sysK = syscall.NewLazyDLL("kernel32.dll")
var dialog = syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW")
var local, root, setup, self string
var blocked = errors.New("unsafe or incomplete state")

func regular(s os.FileInfo, dir bool) bool {
	return !linked(s) && s.IsDir() == dir && (dir || s.Mode().IsRegular())
}
func plain(p string, dir bool) bool {
	for {
		st, e := os.Lstat(p)
		if e != nil || !regular(st, dir) {
			return false
		}
		if p == filepath.Dir(p) {
			return true
		}
		p = filepath.Dir(p)
		dir = true
	}
}
func envWith(src []string, kv string) []string {
	k := strings.SplitN(kv, "=", 2)[0] + "="
	var out []string
	for _, s := range src {
		if !strings.HasPrefix(strings.ToLower(s), strings.ToLower(k)) {
			out = append(out, s)
		}
	}
	return append(out, kv)
}
func hideUpgradeProcess(c *exec.Cmd) {
	c.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
}
func psPath() string {
	return join(os.Getenv("SystemRoot"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
}
func ask(title, body string) bool { return message(title, body, 4|0x20|0x100) == 6 }
func notify(s string)             { message("휘고트 베타 업데이트", s, 0x40) }
func read(p string, n int64) ([]byte, error) {
	if !plain(p, false) {
		return nil, blocked
	}
	r, e := os.Open(p)
	if e != nil {
		return nil, e
	}
	return readLimited(r, n)
}
func text(p string) string { b, _ := read(p, 200); return strings.TrimSpace(string(b)) }
func absent(p string) bool { _, e := os.Lstat(p); return os.IsNotExist(e) }
func fixed(p, want string) bool {
	if !plain(p, false) {
		return false
	}
	h, e := digest(p)
	return e == nil && h == want
}
func write(dst string, r io.Reader, n int64) error {
	f, e := os.OpenFile(dst, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if e != nil {
		return e
	}
	size, e := io.Copy(f, io.LimitReader(r, n+1))
	if e == nil {
		e = f.Sync()
	}
	err := f.Close()
	if e != nil || err != nil || size != n {
		return blocked
	}
	return nil
}
func copyFile(src, dst string) error {
	if !plain(src, false) {
		return blocked
	}
	f, e := os.Open(src)
	if e != nil {
		return e
	}
	defer f.Close()
	st, e := f.Stat()
	if e != nil {
		return e
	}
	return write(dst, f, st.Size())
}
func snapshot(src, dst string) error {
	if !plain(join(src, "browser.json"), false) {
		return blocked
	}
	return filepath.Walk(src, func(p string, st os.FileInfo, e error) error {
		if e != nil || !regular(st, st.IsDir()) {
			return blocked
		}
		rel, e := filepath.Rel(src, p)
		if e != nil {
			return e
		}
		target := join(dst, rel)
		if st.IsDir() {
			return os.Mkdir(target, 0700)
		}
		return copyFile(p, target)
	})
}
func recovery() string {
	if text(join(setup, "next-channel.txt")) != old {
		return ""
	}
	id := text(join(setup, "installed-version.txt"))
	pin := map[string]string{"1.2.7": "492f8ffe64cba26909d09c8fee03fe861b622d4170c935e137b74ef3f5700e35", "261214_1.2.6": "58af4d2b055b5e1dcb1d3fa99834f46947afa2f0315d2cd116109f0568aba7db"}[id]
	if pin == "" {
		return ""
	}
	p := join(setup, "update-agent-"+id+".exe")
	if !fixed(p, pin) {
		return ""
	}
	return p
}

type offer struct {
	m        manifest
	raw, sig []byte
	offline  string
}

func inspect(folder, current string) (*offer, error) {
	var tag string
	if folder == "" {
		r, e := request("", "")
		if e != nil {
			return nil, e
		}
		b, e := readLimited(r, 5<<20)
		if e != nil {
			return nil, e
		}
		tag, e = discover(b, current)
		if e != nil || tag == "" {
			return nil, e
		}
	}
	get := func(name string) ([]byte, error) {
		if folder != "" {
			return read(join(folder, name), 4096)
		}
		r, e := request(tag, name)
		if e != nil {
			return nil, e
		}
		return readLimited(r, 4096)
	}
	raw, e := get(metadata)
	if e != nil {
		return nil, e
	}
	sig, e := get(signature)
	if e != nil {
		return nil, e
	}
	m, e := authenticate(raw, sig)
	if e != nil || order(m.Tag) <= order(current) || (tag != "" && tag != m.Tag) || !fixed(self, m.Bootstrap) {
		return nil, blocked
	}
	return &offer{m, raw, sig, folder}, nil
}
func (o *offer) stage() (string, error) {
	tmp, e := os.MkdirTemp(root, "pending-")
	if e != nil {
		return "", e
	}
	ok := false
	defer func() {
		if !ok {
			os.RemoveAll(tmp)
		}
	}()
	name := stem(o.m.Tag) + ".zip"
	if o.offline != "" {
		src := join(o.offline, name)
		st, err := os.Lstat(src)
		if err != nil || st.Size() != o.m.Size {
			return "", blocked
		}
		e = copyFile(src, join(tmp, name))
	} else {
		r, err := request(o.m.Tag, name)
		if err != nil {
			return "", err
		}
		defer r.Close()
		e = write(join(tmp, name), r, o.m.Size)
	}
	if e != nil {
		return "", e
	}
	if e = payload(tmp, o.m, true); e != nil {
		return "", e
	}
	if e = os.WriteFile(join(tmp, metadata), o.raw, 0600); e != nil {
		return "", e
	}
	if e = os.WriteFile(join(tmp, signature), o.sig, 0600); e != nil {
		return "", e
	}
	ok = true
	return tmp, nil
}
func tokenEvent() (syscall.Handle, string, error) {
	var n [16]byte
	if _, e := rand.Read(n[:]); e != nil {
		return 0, "", e
	}
	token := fmt.Sprintf("%x", n)
	name, _ := syscall.UTF16PtrFromString("Local\\HwigoatReturn-" + token)
	h, _, e := sysK.NewProc("CreateEventW").Call(0, 0, 0, uintptr(unsafe.Pointer(name)))
	runtime.KeepAlive(name)
	if h == 0 || e == syscall.Errno(183) {
		return 0, "", blocked
	}
	return syscall.Handle(h), token, nil
}
func pointer(path, s string) error {
	f, e := os.CreateTemp(root, "pointer-")
	if e != nil {
		return e
	}
	defer os.Remove(f.Name())
	_, e = f.WriteString(s)
	if e == nil {
		e = f.Sync()
	}
	e2 := f.Close()
	if e != nil || e2 != nil {
		return blocked
	}
	if !absent(path) && !plain(path, false) {
		return blocked
	}
	return os.Rename(f.Name(), path)
}
func active() (string, error) {
	p := join(root, "active")
	if absent(p) {
		return old, nil
	}
	v := text(p)
	if order(v) < 1 {
		return "", blocked
	}
	return v, nil
}
func start(v string, connected, commit bool) error {
	dir := join(root, v)
	o, e := inspect(dir, old)
	if e != nil || o == nil || o.m.Tag != v || !plain(join(dir, "data", legacyProfile), true) {
		return blocked
	}
	if e = payload(dir, o.m, false); e != nil {
		return e
	}
	if connected && recovery() == "" {
		return blocked
	}
	update, ut, e := tokenEvent()
	if e != nil {
		return e
	}
	defer syscall.CloseHandle(update)
	back, bt, e := tokenEvent()
	if e != nil {
		return e
	}
	defer syscall.CloseHandle(back)
	c := exec.Command(join(dir, stem(v), appName))
	c.Dir = filepath.Dir(c.Path)
	c.Env = envWith(os.Environ(), "LOCALAPPDATA="+join(dir, "data"))
	c.Env = envWith(c.Env, "HWIGOAT_UPDATE_EVENT="+ut)
	if !connected {
		bt = ""
	}
	c.Env = envWith(c.Env, "HWIGOAT_RETURN_EVENT="+bt)
	if e = c.Start(); e != nil {
		return e
	}
	proc, e := syscall.OpenProcess(0x00101000, false, uint32(c.Process.Pid))
	if e != nil {
		return e
	}
	defer syscall.CloseHandle(proc)
	if e = ready(c.Process.Pid, strings.TrimSuffix(v, "_pb")); e != nil {
		closeSupervised(proc, c)
		return e
	}
	if commit {
		if e = pointer(join(root, "active"), v); e != nil {
			closeSupervised(proc, c)
			return e
		}
	}
	handles := [3]uintptr{uintptr(proc), uintptr(update), uintptr(back)}
	for {
		result, _, _ := sysK.NewProc("WaitForMultipleObjects").Call(3, uintptr(unsafe.Pointer(&handles[0])), 0, 0xffffffff)
		runtime.KeepAlive(handles)
		switch result {
		case 0:
			return c.Wait()
		case 1:
			next, err := inspect("", v)
			if err != nil {
				notify("서명된 베타 정보를 확인할 수 없습니다.")
				continue
			}
			if next == nil {
				message("휘고트 베타 확인 완료", "설치할 새 공개 베타가 없습니다.", 0x40)
				continue
			}
			if !approve(next) {
				continue
			}
			tmp, err := next.stage()
			if err != nil {
				notify("후보 파일 검증에 실패했습니다. 현재 버전을 유지합니다.")
				continue
			}
			if !closeSupervised(proc, c) {
				os.RemoveAll(tmp)
				notify("다운로드 및 작업을 마친 뒤 다시 시도하세요.")
				continue
			}
			c.Wait()
			return activate(next, tmp, v, connected)
		case 2:
			agent := recovery()
			if !connected || agent == "" || !ask("휘고트 베타 종료", "작업을 저장한 후 베타를 닫고 기존 1.2.6 복귀 확인 창을 열까요? 베타 데이터는 별도로 보존됩니다.") {
				continue
			}
			if !closeSupervised(proc, c) {
				notify("작업을 마친 뒤 다시 시도하세요.")
				continue
			}
			c.Wait()
			if recovery() != agent {
				return blocked
			}
			return exec.Command(agent, "--return-stable").Start()
		default:
			return blocked
		}
	}
}
func approve(o *offer) bool {
	return ask("휘고트 공개 베타 전환", o.m.Tag+" 버전을 검증하고 별도 베타 폴더에서 열까요?\n기존 베타를 닫아 주세요. 이전 프로필은 보존되며 안정판과 합쳐지지 않습니다. 이후 NextBeta.exe로 시작하세요.")
}
func activate(o *offer, tmp, current string, connected bool) error {
	defer os.RemoveAll(tmp)
	if !engineIdle("") {
		return blocked
	}
	prev, e := active()
	if e != nil || prev != current {
		return blocked
	}
	src := local
	if current != old {
		src = join(root, current, "data")
	} else if connected {
		if recovery() == "" || !fixed(join(setup, "next-130b", "payload.zip"), pinnedZip) {
			return blocked
		}
		src = join(setup, "next-130b", "installed", "data")
	}
	data := join(tmp, "data")
	if e = os.Mkdir(data, 0700); e != nil {
		return e
	}
	if e = snapshot(join(src, legacyProfile), join(data, legacyProfile)); e != nil {
		return e
	}
	kind := "standalone"
	if connected {
		kind = "linked"
	}
	if e = os.WriteFile(join(tmp, "origin"), []byte(kind), 0600); e != nil {
		return e
	}
	target := join(root, o.m.Tag)
	if !absent(target) {
		return blocked
	}
	dest := join(root, bootstrap)
	if absent(dest) {
		if e = copyFile(self, dest); e != nil {
			return e
		}
	}
	if !fixed(dest, o.m.Bootstrap) || !engineIdle("") {
		return blocked
	}
	if e = os.Rename(tmp, target); e != nil {
		return e
	}
	e = start(o.m.Tag, connected, true)
	if v, err := active(); err == nil && v == current && engineIdle("") {
		// Quarantine only this failed attempt. Never overwrite a committed build.
		if os.Rename(target, tmp) == nil && current != old {
			return start(current, connected, false)
		}
	}
	return e
}
func run() error {
	if len(os.Args) != 1 {
		return blocked
	}
	var e error
	self, e = os.Executable()
	if e != nil {
		return e
	}
	local = os.Getenv("LOCALAPPDATA")
	if !filepath.IsAbs(local) || !plain(local, true) || !plain(self, false) {
		return blocked
	}
	root = join(local, "HwigoatNextBeta")
	setup = join(local, "HwigoatRustSetup")
	lock, _ := syscall.UTF16PtrFromString("Local\\HwigoatNextBetaUpdate")
	h, _, err := sysK.NewProc("CreateMutexW").Call(0, 0, uintptr(unsafe.Pointer(lock)))
	runtime.KeepAlive(lock)
	if h == 0 || err == syscall.Errno(183) {
		return blocked
	}
	defer syscall.CloseHandle(syscall.Handle(h))
	if !absent(root) && !plain(root, true) {
		return blocked
	}
	v, e := active()
	if e != nil {
		return e
	}
	linked := text(join(setup, "next-channel.txt")) == old
	if v != old {
		kind := text(join(root, v, "origin"))
		if kind != "standalone" && kind != "linked" {
			return blocked
		}
		linked = kind == "linked"
	}
	folder := filepath.Dir(self)
	if absent(join(folder, metadata)) {
		folder = ""
	}
	if v != old && folder == "" {
		return start(v, linked, false)
	}
	o, e := inspect(folder, v)
	if e != nil {
		return e
	}
	if o == nil {
		message("휘고트 베타 확인 완료", "설치할 새 공개 베타가 없습니다.", 0x40)
		return nil
	}
	if !approve(o) {
		return nil
	}
	if !engineIdle("") {
		return blocked
	}
	if absent(root) {
		if e = os.Mkdir(root, 0700); e != nil {
			return e
		}
	}
	tmp, e := o.stage()
	if e != nil {
		return e
	}
	return activate(o, tmp, v, linked)
}
func main() {
	if run() != nil {
		notify("베타 업데이트를 안전하게 완료하지 못했습니다. 기존 바로가기와 프로필을 유지합니다. 실행 중인 창, 서명, 파일 및 권한을 확인하세요.")
		os.Exit(1)
	}
}
func linked(st os.FileInfo) bool {
	data, ok := st.Sys().(*syscall.Win32FileAttributeData)
	return !ok || data.FileAttributes&0x400 != 0
}
func ready(pid int, version string) error {
	script := fmt.Sprintf(`$ErrorActionPreference='Stop'
 $p=Get-Process -Id %d
 $until=[DateTime]::UtcNow.AddSeconds(50)
 do {
  $p.Refresh()
  if($p.HasExited){exit 2}
  if($p.MainWindowHandle -ne [IntPtr]::Zero -and $p.MainWindowTitle -ceq 'Hwigoat The Next %s | Public Beta' -and $p.Responding){ exit 0 }
  Start-Sleep -Milliseconds 200
 } while([DateTime]::UtcNow -lt $until)
 exit 3`, pid, version)
	c := exec.Command(psPath(), "-NoProfile", "-NonInteractive", "-Command", script)
	hideUpgradeProcess(c)
	if c.Run() != nil {
		return errors.New("beta window did not become ready")
	}
	return nil
}

func message(title, body string, flags uintptr) uintptr {
	t, _ := syscall.UTF16PtrFromString(title)
	b, _ := syscall.UTF16PtrFromString(body)
	result, _, _ := dialog.Call(0, uintptr(unsafe.Pointer(b)), uintptr(unsafe.Pointer(t)), flags|0x10000|0x40000)
	runtime.KeepAlive(t)
	runtime.KeepAlive(b)
	return result
}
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
		if engine == "" || err != nil || strings.EqualFold(img, engine) {
			return false
		}
	}
	return e == syscall.ERROR_NO_MORE_FILES
}
func closeSupervised(proc syscall.Handle, c *exec.Cmd) bool {
	pid := uint32(c.Process.Pid)
	path, e := processImage(pid)
	if e != nil || !strings.EqualFold(path, c.Path) {
		return false
	}
	// CloseMainWindow sends WM_CLOSE and respects CEF's own close guards.
	cmd := exec.Command(psPath(), "-NoProfile", "-NonInteractive", "-Command", fmt.Sprintf(`$ErrorActionPreference="Stop"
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
