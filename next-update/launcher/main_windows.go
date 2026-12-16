//go:build windows

// Native WebView2 launcher. This entry point deliberately supports only a
// locally supplied, signed bundle. No live release transport is compiled in.
package main

import (
	"bufio"
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
	"time"
	"unsafe"

	update ".."
)

var publisherKey string // Embedded by the trusted build, never passed as a command argument.
var tagPattern = regexp.MustCompile(`^[1-9][0-9]{0,5}\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})[a-z]?$`)

const (
	installRoot = "HwigoatTheNextUpdater"
	profileName = "HwigoatTheNext131WebView2"
	appID = "Hwigoat.TheNext.131WebView2"
)

func trustedKey() (ed25519.PublicKey, error) {
	b, err := base64.StdEncoding.Strict().DecodeString(publisherKey)
	if err != nil || len(b) != ed25519.PublicKeySize || base64.StdEncoding.EncodeToString(b) != publisherKey {
		return nil, errors.New("this launcher lacks the trusted WebView2 publisher key")
	}
	return ed25519.PublicKey(b), nil
}

func readBounded(p string, limit int64) ([]byte, error) {
	f, err := os.Open(p)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Size() > limit {
		return nil, errors.New("unexpected update file")
	}
	b, err := io.ReadAll(io.LimitReader(f, limit+1))
	if err != nil || int64(len(b)) != info.Size() {
		return nil, errors.New("changed or oversize file while reading update bundle")
	}
	return b, nil
}

func installBundle(ctx context.Context, i *update.Installer, first bool, tag, dir string, key ed25519.PublicKey) error {
	if !tagPattern.MatchString(tag) || !filepath.IsAbs(dir) {
		return errors.New("expected a canonical stable version and an absolute bundle directory")
	}
	lookup := func(ctx context.Context, wanted string) ([]byte, []byte, error) {
		if wanted != tag {
			return nil, nil, errors.New("signed offer version changed")
		}
		if err := ctx.Err(); err != nil {
			return nil, nil, err
		}
		raw, err := readBounded(filepath.Join(dir, "next-webview2-update.json"), 8192)
		if err != nil {
			return nil, nil, err
		}
		sig, err := readBounded(filepath.Join(dir, "next-webview2-update.sig"), 88)
		return raw, sig, err
	}
	raw, sig, err := lookup(ctx, tag)
	if err != nil {
		return err
	}
	// This is only a read/stage floor. Installer rechecks the durable
	// high-water under the exclusive last-close lease before committing.
	a, err := update.Verify(tag, "1.3.1", raw, sig, key)
	if err != nil {
		return err
	}
	z, err := readBounded(filepath.Join(dir, "Hwigoat-The-Next-"+tag+"-Windows-x64.zip"), 32<<20)
	if err != nil {
		return err
	}
	s, err := a.Stage(bytes.NewReader(z))
	if err != nil {
		return err
	}
	defer s.Discard()
	if first {
		return i.InstallFirst(ctx, s, bytes.NewReader(z), lookup, probe)
	}
	return i.ApplyAfterClose(ctx, s, bytes.NewReader(z), lookup, probe)
}

func processEnv(probeRoot string) []string {
	var env []string
	for _, pair := range os.Environ() {
		k, _, _ := strings.Cut(pair, "=")
		k = strings.ToUpper(k)
		switch {
		case strings.HasPrefix(k, "HWIGOAT_"):
			// Do not leak old test env variables into an installed browser.
			continue
		case probeRoot != "" && (k == "LOCALAPPDATA" || strings.HasPrefix(k, "WEBVIEW2_")):
			continue
		}
		env = append(env, pair)
	}
	if probeRoot != "" {
		env = append(env, "LOCALAPPDATA="+probeRoot)
	}
	return env
}

func probe(ctx context.Context, tag, exe string) error {
	ctx, cancel := context.WithTimeout(ctx, 65*time.Second)
	defer cancel()
	root, err := os.MkdirTemp("", "hwigoat-next-native-probe-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(root)
	private := filepath.Join(root, profileName)
	if err := os.Mkdir(private, 0700); err != nil {
		return err
	}
	l, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		return err
	}
	gotPage := make(chan struct{}, 1)
	mux := http.NewServeMux()
	mux.HandleFunc("/readiness", func(w http.ResponseWriter, r *http.Request){
		if r.Method != http.MethodGet {
			http.Error(w, "bad method", http.StatusMethodNotAllowed)
			return
		}
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Header().Set("Content-Security-Policy", "default-src 'none'")
		fmt.Fprint(w, "<!doctype html><title>Readiness check</title><p>Local content only</p>")
		select { case gotPage <- struct{}{}: default: }
	})
	server := &http.Server{Handler: mux, ReadHeaderTimeout: 3*time.Second, WriteTimeout: 3*time.Second}
	go server.Serve(l)
	defer server.Close()
	prefs := fmt.Sprintf(`{"tabs":[{"url":"http://%s/readiness","title":"Readiness check"}],"active":0}`, l.Addr())
	if err := os.WriteFile(filepath.Join(private, "session.json"), []byte(prefs), 0600); err != nil {
		return err
	}
	nonce := make([]byte, 16)
	if _, err := rand.Read(nonce); err != nil {
		return err
	}
	ticket := hex.EncodeToString(nonce)
	want := "HWIGOAT-NEXT-READY/1 " + ticket + " " + tag + " " + appID
	// A windows-subsystem browser may have no stdout. Give it exactly one
	// explicit raw pipe write handle (no path; no renderer-facing API).
	var readEnd, writeEnd syscall.Handle
	if err := syscall.CreatePipe(&readEnd, &writeEnd, nil, 0); err != nil {
		return err
	}
	out := os.NewFile(uintptr(readEnd), "next-ready-reader")
	defer out.Close()
	writer := os.NewFile(uintptr(writeEnd), "next-ready-child")
	defer writer.Close()
	if err := syscall.SetHandleInformation(writeEnd, syscall.HANDLE_FLAG_INHERIT, syscall.HANDLE_FLAG_INHERIT); err != nil {
		return err
	}
	cmd := exec.CommandContext(ctx, exe, "--next-launch-ticket="+ticket, fmt.Sprintf("--next-launch-pipe=%d", uintptr(writeEnd)))
	cmd.Dir = root
	cmd.Env = processEnv(root)
	cmd.SysProcAttr = &syscall.SysProcAttr{AdditionalInheritedHandles: []syscall.Handle{writeEnd}}
	if err := cmd.Start(); err != nil {
		return err
	}
	_ = writer.Close() // Only that child retains the write end.
	answered := make(chan error, 1)
	go func(){
		scanner := bufio.NewScanner(io.LimitReader(out, 512))
		if !scanner.Scan() || scanner.Text() != want {
			answered <- errors.New("signed browser did not return the exact native readiness message")
			return
		}
		answered <- nil
	}()
	exited := make(chan error, 1)
	go func(){ exited <- cmd.Wait() }()
	observedExit := false
	defer func(){
		if !observedExit {
			// This is solely the child running a throwaway profile, never a
			// browser with ordinary user data or a concurrent running session.
			_ = cmd.Process.Kill()
			<-exited
		}
	}()
	select{
	case err := <-answered:
		if err != nil { return err }
	case err := <-exited:
		observedExit = true
		return fmt.Errorf("readiness child quit before acknowledgement: %v", err)
	case <-ctx.Done():
		return fmt.Errorf("native readiness acknowledgement timed out: %w", ctx.Err())
	}
	select {
	case <-gotPage:
        fmt.Printf("PROBE %s: native acknowledgement and loopback content verified\n", tag)
	case err := <-exited:
		observedExit = true
		return fmt.Errorf("readiness child quit before creating normal content: %v", err)
	case <-ctx.Done():
		return fmt.Errorf("normal WebView2 loopback content request timed out: %w", ctx.Err())
	}
	if err := closeProbeWindows(uint32(cmd.Process.Pid)); err != nil {
		return err
	}
	select{
	case err := <-exited:
		observedExit = true
		if err != nil { return fmt.Errorf("isolated browser did not close normally: %w", err) }
		fmt.Printf("READY %s %s; isolated native browser closed normally\n", tag, appID)
		return nil
	case <-ctx.Done():
		return fmt.Errorf("isolated browser exit after WM_CLOSE timed out: %w", ctx.Err())
	}
}

func closeProbeWindows(pid uint32) error {
	user32 := syscall.NewLazyDLL("user32.dll")
	enum := user32.NewProc("EnumWindows")
	owner := user32.NewProc("GetWindowThreadProcessId")
	isVisible := user32.NewProc("IsWindowVisible")
	post := user32.NewProc("PostMessageW")
	count := 0
	callback := syscall.NewCallback(func(hwnd uintptr, lparam uintptr) uintptr {
		var target uint32
		// lParam belongs to this process. The PID is written by the OS.
		owner.Call(hwnd, uintptr(unsafe.Pointer(&target)))
		if target == pid {
			visible, _, _ := isVisible.Call(hwnd)
			if visible != 0 {
				sent, _, _ := post.Call(hwnd, 0x0010, 0, 0) // WM_CLOSE.
				if sent != 0 { count++ }
			}
		}
		return 1
	})
	ok, _, err := enum.Call(callback, 0)
	if ok == 0 {
		return err
	}
	if count == 0 {
		return errors.New("isolated browser had no native window to close")
	}
	return nil
}

func run(args []string) error {
	if len(args) == 0 {
		args = []string{"--launch"}
	}
	k, err := trustedKey()
	if err != nil {
		return err
	}
	cache, err := os.UserCacheDir()
	if err != nil {
		return err
	}
	root := filepath.Join(cache, installRoot)
	if args[0] == "--install" && len(args)==3 {
		if err := os.Mkdir(root, 0700); err != nil && !errors.Is(err, os.ErrExist) {
			return err
		}
	}
	i, err := update.NewInstaller(root, k)
	if err != nil {
		return err
	}
	ctx := context.Background()
	switch {
	case len(args)==3 && (args[0]=="--install" || args[0]=="--apply"):
		return installBundle(ctx, i, args[0]=="--install", args[1], args[2], k)
	case len(args)==2 && args[0]=="--recover":
		return i.RecoverPrevious(ctx, args[1], probe)
	case len(args)==1 && (args[0]=="--status" || args[0]=="--launch"):
		l, err := i.OpenActive()
		if err != nil {
			return err
		}
		defer l.Close()
		if args[0]=="--status" {
			fmt.Println(l.Version())
			return nil
		}
		cmd := exec.Command(l.Path(), "--next-managed-launch")
		cmd.Env = processEnv("")
		return cmd.Run()
	}
	return errors.New("usage: --install TAG BUNDLE | --apply TAG BUNDLE | --recover TAG | --status | --launch")
}

func main(){
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
