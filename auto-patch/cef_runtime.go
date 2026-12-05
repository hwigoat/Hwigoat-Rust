//go:build windows && cefota

package main

import (
	"bytes"
	"context"
	"crypto/ed25519"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"
	"unsafe"
)

//go:embed pip-test.webm
var smokeVideo []byte

// The updater preview uses a different package feed, lock, settings, launcher
// and versioned bundle directory. It never writes to installed browser paths.
const cefPreviewOnly = true

var cefPublisherSubject string

func colocatedPreviewBrowser() string {
	self, e := os.Executable()
	if e != nil {
		return ""
	}
	dir := filepath.Dir(self)
	for _, name := range []string{"HwigoatRustCef.exe", "HwigoatRust130CefPreview.exe"} {
		p := filepath.Join(dir, name)
		if exists(p) {
			return p
		}
	}
	return ""
}

func runCefPreviewMode() bool {
	if len(os.Args) < 2 {
		return false
	}
	mode := os.Args[1]
	if mode != "--cef-stage-preview" && mode != "--cef-restart-preview" {
		return false
	}
	if (mode == "--cef-stage-preview" && len(os.Args) != 3) || (mode == "--cef-restart-preview" && len(os.Args) != 5) {
		return true
	}
	request := os.Args[len(os.Args)-1]
	if !validRequest(request) {
		return true
	}
	base := os.Getenv("LOCALAPPDATA")
	if base == "" {
		return true
	}
	root := filepath.Join(base, "HwigoatRust130CefUpdatePreview")
	if err := os.MkdirAll(root, 0700); err != nil {
		return true
	}
	report := reportUpgrade(root, request)
	key, err := trustedKey()
	if err != nil || strings.TrimSpace(cefPublisherSubject) == "" {
		report("unavailable", "", "Preview updates disabled: release and Windows publisher signing are not configured.")
		return true
	}
	if mode == "--cef-stage-preview" {
		lock := filepath.Join(root, "agent-lock")
		unlock, e := acquireSetupLock(lock)
		// The freshly launched candidate may check while the previous
		// agent is still committing its version ledger.
		until := time.Now().Add(4 * time.Second)
		for e != nil && time.Now().Before(until) {
			time.Sleep(200 * time.Millisecond)
			unlock, e = acquireSetupLock(lock)
		}
		if e != nil {
			report("error", "", "Another preview update is in progress.")
			return true
		}
		defer unlock()
		m, e := prepareUpgradeType(root, key, fetchUpdate, downloadAsset, report, request, true)
		if e != nil {
			report("error", "", e.Error())
			return true
		}
		if b, e := boundedUpdateRead(filepath.Join(root, "preview-blocked.json"), 8192); e == nil {
			var blocked manifest
			if json.Unmarshal(b, &blocked) == nil && m.Version != "" && blocked == m {
				report("error", m.Version, "This preview failed validation previously. The previous Beta browser is still available.")
			}
		}
		return true
	}
	expected, pid := os.Args[3], os.Args[2]
	if _, ok := parseVersion(expected); !ok {
		return true
	}
	recoverLegacy := func() {
		if p := colocatedPreviewBrowser(); p != "" {
			_ = startPreviewBrowser(p)
		}
	}
	if e := waitUpgradeParent(pid); e != nil {
		report("error", expected, e.Error())
		return true
	}
	unlock, e := acquireSetupLock(filepath.Join(root, "agent-lock"))
	if e != nil {
		report("error", expected, e.Error())
		recoverLegacy()
		return true
	}
	defer unlock()
	if e = applyCefPreview(root, key, expected, request, report); e != nil {
		if m, _, err := pendingType(root, key, cefUpdateFloor(root), true); err == nil && m.Version == expected {
			if b, err := json.Marshal(m); err == nil {
				_ = writeSmall(root, "preview-blocked.json", string(b))
			}
		}
		report("error", expected, e.Error())
		recoverLegacy()
	}
	return true
}

func applyCefPreview(root string, key ed25519.PublicKey, expected, request string, report upgradeReport) error {
	cached, _, e := pendingType(root, key, cefUpdateFloor(root), true)
	if e != nil || cached.Version != expected {
		return errors.New("Expected signed engine bundle is not staged")
	}
	deny := func(string, string, manifest, func(int64, int64), func()) error {
		return errors.New("Preview changed; download it again from the update panel")
	}
	fresh, e := prepareUpgradeType(root, key, fetchUpdate, deny, report, request, true)
	if e != nil {
		return e
	}
	if fresh != cached {
		return errors.New("Preview withdrawn or changed")
	}
	_, path, e := pendingType(root, key, cefUpdateFloor(root), true)
	if e != nil {
		return e
	}
	f, e := os.Open(path)
	if e != nil {
		return e
	}
	defer f.Close()
	archive, e := verifiedArchive(f, cached)
	if e != nil {
		return e
	}
	report("installing", expected, "Checking and staging the verified CEF preview...")
	dest := filepath.Join(root, "engines", expected)
	if _, e = os.Lstat(dest); e == nil {
		// A previously completed stage remains immutable. Do not trust a target
		// already present under the new version; require a fresh isolated stage.
		return errors.New("Preview destination already exists")
	}
	if e = commitCefPreview(archive, dest, func(exe string) error {
		if err := verifyCefPublisher(filepath.Dir(exe)); err != nil {
			return err
		}
		if !exists(filepath.Join(filepath.Dir(exe), "HwigoatRustCefUpdatePreview.exe")) {
			return errors.New("CEF update agent missing from package")
		}
		return smokeCEF(exe)
	}); e != nil {
		return e
	}
	if e = startCandidate(filepath.Join(dest, "HwigoatRustCef.exe")); e != nil {
		_ = os.RemoveAll(dest)
		return e
	}
	// The preview launcher itself is immutable. The ledger only records
	// verified substitutions and prevents offering a downgrade.
	_ = writeInstalledVersion(root, expected)
	report("installed", expected, "CEF preview started. Existing browser and user profile were not changed.")
	return nil
}
func startPreviewBrowser(path string) error {
	cmd := exec.Command(path)
	cmd.Dir = filepath.Dir(path)
	if e := cmd.Start(); e != nil {
		return e
	}
	_ = cmd.Process.Release()
	return nil
}

// Unlike a successful CreateProcess alone, require the verified executable
// to stay alive long enough to show its own normal-profile browser window.
func startCandidate(path string) error {
	cmd := exec.Command(path)
	cmd.Dir = filepath.Dir(path)
	if e := cmd.Start(); e != nil {
		return e
	}
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()
	until := time.NewTimer(12 * time.Second)
	defer until.Stop()
	tick := time.NewTicker(150 * time.Millisecond)
	defer tick.Stop()
	for {
		select {
		case e := <-done:
			return fmt.Errorf("Updated preview did not open its window (exit %v)", e)
		case <-until.C:
			if closePreviewWindow(cmd.Process.Pid) {
				select {
				case <-done:
					return errors.New("Updated preview startup timed out")
				case <-time.After(3 * time.Second):
				}
			}
			// This is the exact new child started by this transaction, never a
			// pre-existing browser or app. Stop it before attempting fallback.
			_ = cmd.Process.Kill()
			<-done
			return errors.New("Updated preview startup timed out")
		case <-tick.C:
			if visiblePreviewWindow(cmd.Process.Pid) {
				return nil
			}
		}
	}
}

const smokeHTML = `<!doctype html><meta charset="utf-8"><video muted autoplay loop src="/fixture.webm"></video><script>
const v=document.querySelector("video");
v.requestVideoFrameCallback(()=>{if(v.videoWidth&&v.videoHeight){document.title="HWIGOAT_FIXTURE_VIDEO_READY"}});
v.play().catch(()=>{});
</script>`

func smokeCEF(exe string) error {
	if filepath.Base(exe) != "HwigoatRustCef.exe" {
		return errors.New("unexpected CEF executable")
	}
	sock, e := net.Listen("tcp4", "127.0.0.1:0")
	if e != nil {
		return e
	}
	mux := http.NewServeMux()
	mux.HandleFunc("/fixture", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Header().Set("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; media-src 'self'")
		_, _ = w.Write([]byte(smokeHTML))
	})
	mux.HandleFunc("/fixture.webm", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "video/webm")
		http.ServeContent(w, r, "fixture.webm", time.Time{}, bytes.NewReader(smokeVideo))
	})
	server := &http.Server{Handler: mux, ReadHeaderTimeout: 3 * time.Second, WriteTimeout: 8 * time.Second}
	go func() { _ = server.Serve(sock) }()
	defer server.Close()
	scratch, e := os.MkdirTemp("", "hwigoat-cef-check-")
	if e != nil {
		return e
	}
	defer os.RemoveAll(scratch)
	marker := filepath.Join(scratch, "proof.txt")
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, exe, "--lab-fixtures", "--lab-url=http://"+sock.Addr().String()+"/fixture", "--cef-smoke-marker="+marker)
	cmd.Dir = filepath.Dir(exe)
	if e = cmd.Start(); e != nil {
		return e
	}
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()
	tick := time.NewTicker(150 * time.Millisecond)
	defer tick.Stop()
	for {
		select {
		case e = <-done:
			return fmt.Errorf("CEF closed before its video check completed (exit %v)", e)
		case <-ctx.Done():
			<-done
			return errors.New("CEF video check timed out")
		case <-tick.C:
			proof, e := os.ReadFile(marker)
			if e != nil || string(proof) != "integrated-cef-two-tabs\n" {
				continue
			}
			if !closePreviewWindow(cmd.Process.Pid) {
				continue
			}
			select {
			case e = <-done:
				return e
			case <-ctx.Done():
				<-done
				return errors.New("CEF video check passed but window did not exit cleanly")
			}
		}
	}
}

// The Windows API calls this callback synchronously on the calling thread.
var closePreviewLock sync.Mutex
var closePID uint32
var closePosted bool
var sendClose bool
var userWindows = syscall.NewLazyDLL("user32.dll")
var previewWindowCallback = syscall.NewCallback(func(hwnd, _ uintptr) uintptr {
	var p uint32
	userWindows.NewProc("GetWindowThreadProcessId").Call(hwnd, uintptr(unsafe.Pointer(&p)))
	if p != closePID {
		return 1
	}
	shown, _, _ := userWindows.NewProc("IsWindowVisible").Call(hwnd)
	if shown == 0 {
		return 1
	}
	if !sendClose {
		closePosted = true
		return 0
	}
	ok, _, _ := userWindows.NewProc("PostMessageW").Call(hwnd, 0x0010, 0, 0)
	if ok != 0 {
		closePosted = true
		return 0
	}
	return 1
})

func closePreviewWindow(pid int) bool   { return previewWindow(pid, true) }
func visiblePreviewWindow(pid int) bool { return previewWindow(pid, false) }
func previewWindow(pid int, shouldClose bool) bool {
	closePreviewLock.Lock()
	defer closePreviewLock.Unlock()
	closePID, closePosted, sendClose = uint32(pid), false, shouldClose
	userWindows.NewProc("EnumWindows").Call(previewWindowCallback, 0)
	return closePosted
}

func verifyCefPublisher(root string) error {
	ctx, cancel := context.WithTimeout(context.Background(), time.Minute)
	defer cancel()
	// Use the system Windows PowerShell, not one found in the package or PATH.
	powershell := filepath.Join(os.Getenv("SystemRoot"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
	if !filepath.IsAbs(powershell) || strings.TrimSpace(cefPublisherSubject) == "" {
		return errors.New("Windows publisher signing unavailable")
	}
	command := `$ErrorActionPreference='Stop'
 foreach($file in Get-ChildItem -LiteralPath $env:HWIGOAT_CEF_VERIFY_ROOT -Recurse -File){
  if($file.Extension -notin '.dll','.exe'){continue}
  $sig=Get-AuthenticodeSignature -LiteralPath $file.FullName
  if($sig.Status -ne 'Valid' -or !$sig.TimeStamperCertificate){throw "Missing Windows trust or timestamp: $($file.Name)"}
  if(($file.Name -in 'HwigoatRustCef.dll','HwigoatRustCefUpdatePreview.exe') -and
     ![string]::Equals($sig.SignerCertificate.Subject,$env:HWIGOAT_CEF_PUBLISHER,[StringComparison]::OrdinalIgnoreCase)){
    throw 'Unexpected Hwigoat publisher'
  }
 }`
	cmd := exec.CommandContext(ctx, powershell, "-NoProfile", "-NonInteractive", "-Command", command)
	cmd.Env = envWith(os.Environ(), "HWIGOAT_CEF_VERIFY_ROOT="+root, "HWIGOAT_CEF_PUBLISHER="+cefPublisherSubject)
	hideUpgradeProcess(cmd)
	if e := cmd.Run(); e != nil {
		return errors.New("Windows publisher verification failed")
	}
	return nil
}
