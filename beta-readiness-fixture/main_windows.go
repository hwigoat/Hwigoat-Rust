//go:build hwigoat_beta_fixture && windows && amd64

// This verification-only executable is excluded from normal builds. It never
// contacts a server, opens a user profile, or installs/activates a version.
package main

import (
	"./consent"
	"bufio"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"debug/pe"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

const (
	tag        = "1.3.2_pb"
	appID      = "Hwigoat.TheNext.132PublicBeta"
	exeName    = "hwigoat-rust.exe"
	maxPayload = 32 << 20
)

// The isolated CI build sets this from its exact compiled beta EXE. No caller,
// archive, environment setting or manifest can replace this trusted pin.
var fixtureDigest string

func main() {
	if len(os.Args)>1 && (os.Args[1]=="--beta-consent" || os.Args[1]=="--managed-session-fixture") {
		if err:=managedCommand(os.Args[1:]);err!=nil{fmt.Fprintln(os.Stderr,err);os.Exit(1)}
		return
	}
	if len(os.Args) > 1 && os.Args[1] == "--session-fixture" {
		if len(os.Args) != 7 || os.Args[2] != "--opt-in" {
			fmt.Fprintln(os.Stderr, "an explicit --opt-in and the exact isolated fixture bundle are required")
			os.Exit(2)
		}
		if err := runSessionFixture(os.Args[3], os.Args[4], os.Args[5], os.Args[6], nil); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
		return
	}
	if len(os.Args) != 2 {
		fmt.Fprintln(os.Stderr, "exactly one fixture executable is required")
		os.Exit(2)
	}
	if err := verifyProbe(os.Args[1]); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func stagePinned(root, path string) (string, *os.File, error) {
	return stagePinnedAs(root, path, fixtureDigest)
}

func stagePinnedAs(root, path, digest string) (string, *os.File, error) {
	if filepath.Base(path) != exeName || len(digest) != 64 || strings.ToLower(digest) != digest {
		return "", nil, errors.New("expected exact fixture file name and immutable SHA-256 pin")
	}
	if _, err := hex.DecodeString(digest); err != nil {
		return "", nil, errors.New("invalid fixture hash pin")
	}
	in, err := os.Open(path)
	if err != nil {
		return "", nil, err
	}
	defer in.Close()
	info, err := in.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Size() < 4096 || info.Size() > maxPayload {
		return "", nil, errors.New("fixture must be a bounded regular file")
	}
	outPath := filepath.Join(root, exeName)
	out, err := os.OpenFile(outPath, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return "", nil, err
	}
	n, copyErr := io.Copy(out, io.LimitReader(in, maxPayload+1))
	if err := errors.Join(copyErr, out.Sync(), out.Close()); err != nil || n != info.Size() {
		return "", nil, errors.New("fixture could not be staged unchanged")
	}
	u, err := syscall.UTF16PtrFromString(outPath)
	if err != nil {
		return "", nil, err
	}
	// Keep this reader alive until after exit; sharing excludes writes and
	// deletion so validated bytes cannot be replaced during invocation.
	h, err := syscall.CreateFile(u, syscall.GENERIC_READ, syscall.FILE_SHARE_READ, nil,
		syscall.OPEN_EXISTING, syscall.FILE_FLAG_OPEN_REPARSE_POINT, 0)
	if err != nil {
		return "", nil, err
	}
	f := os.NewFile(uintptr(h), outPath)
	reject := func(err error) (string, *os.File, error) {
		_ = f.Close()
		return "", nil, err
	}
	var byHandle syscall.ByHandleFileInformation
	if err := syscall.GetFileInformationByHandle(h, &byHandle); err != nil ||
		byHandle.FileAttributes&(syscall.FILE_ATTRIBUTE_DIRECTORY|syscall.FILE_ATTRIBUTE_REPARSE_POINT) != 0 {
		return reject(errors.New("staged fixture was not a regular file"))
	}
	sum := sha256.New()
	if count, err := io.Copy(sum, io.LimitReader(f, maxPayload+1)); err != nil || count != n ||
		hex.EncodeToString(sum.Sum(nil)) != digest {
		return reject(errors.New("fixture digest mismatch before launch"))
	}
	p, err := pe.NewFile(f)
	if err != nil {
		return reject(errors.New("fixture PE check failed"))
	}
	defer p.Close()
	if p.Machine != pe.IMAGE_FILE_MACHINE_AMD64 {
		return reject(errors.New("fixture must be an x64 PE"))
	}
	return outPath, f, nil
}

func verifyProbe(src string) error {
	ctx, cancel := context.WithTimeout(context.Background(), 55*time.Second)
	defer cancel()
	root, err := os.MkdirTemp("", "hwigoat-beta132-caller-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(root)
	appPath, protected, err := stagePinned(root, src)
	if err != nil {
		return err
	}
	defer protected.Close()
	local := filepath.Join(root, "local")
	if err := os.MkdirAll(filepath.Join(local, "HwigoatTheNextBetaUpdater", "probes"), 0700); err != nil {
		return err
	}
	var challenge [16]byte
	if _, err := rand.Read(challenge[:]); err != nil {
		return err
	}
	nonce := hex.EncodeToString(challenge[:])
	read, childWrite, err := pipePair()
	if err != nil {
		return err
	}
	defer read.Close()
	defer childWrite.Close()
	childRead, ack, err := pipePair()
	if err != nil {
		return err
	}
	defer childRead.Close()
	defer ack.Close()
	readyHandle, ackHandle := syscall.Handle(childWrite.Fd()), syscall.Handle(childRead.Fd())
	for _, handle := range []syscall.Handle{readyHandle, ackHandle} {
		if err := syscall.SetHandleInformation(handle, syscall.HANDLE_FLAG_INHERIT, syscall.HANDLE_FLAG_INHERIT); err != nil {
			return err
		}
	}
	cmd := exec.CommandContext(ctx, appPath,
		"--next-beta-readiness-ticket="+nonce,
		fmt.Sprintf("--next-beta-readiness-pipe=%d", uintptr(readyHandle)),
		fmt.Sprintf("--next-beta-readiness-ack=%d", uintptr(ackHandle)))
	cmd.SysProcAttr = &syscall.SysProcAttr{AdditionalInheritedHandles: []syscall.Handle{readyHandle, ackHandle}}
	cmd.Dir, cmd.Env = root, cleanEnv(local)
	if err := cmd.Start(); err != nil {
		return err
	}
	_ = childWrite.Close()
	_ = childRead.Close()
	exited := make(chan error, 1)
	go func() { exited <- cmd.Wait() }()
	waited := false
	defer func() {
		if !waited {
			_ = cmd.Process.Kill() // only this disposable child, not another browser
			select {
			case <-exited:
			case <-time.After(3 * time.Second):
			}
		}
	}()
	line := make(chan string, 1)
	drained := make(chan bool, 1)
	go func() {
		r := bufio.NewReader(io.LimitReader(read, 256))
		ready, err := r.ReadString('\n')
		if err != nil {
			line <- ""
			drained <- false
			return
		}
		line <- ready
		_, err = r.ReadByte()
		drained <- errors.Is(err, io.EOF)
	}()
	var ready string
	select {
	case ready = <-line:
	case <-exited:
		waited = true
		return errors.New("beta child exited before reporting readiness")
	case <-ctx.Done():
		return ctx.Err()
	}
	hwnd, err := decode(ready, nonce)
	if err != nil {
		return err
	}
	if !ownedHiddenWindow(hwnd, uint32(cmd.Process.Pid)) {
		return errors.New("readiness HWND is not an invisible window of the exact beta child")
	}
	wantAcknowledgement := "HWIGOAT-NEXT-BETA-ACK/1 " + nonce + "\n"
	if n, err := io.WriteString(ack, wantAcknowledgement); err != nil || n != len(wantAcknowledgement) {
		return errors.New("could not acknowledge the exact verified beta child")
	}
	_ = ack.Close()
	select {
	case err := <-exited:
		waited = true
		if err != nil {
			return fmt.Errorf("beta child did not exit cleanly: %w", err)
		}
	case <-ctx.Done():
		return ctx.Err()
	}
	select {
	case ok := <-drained:
		if !ok {
			return errors.New("readiness pipe did not return exactly one complete reply")
		}
	case <-ctx.Done():
		return ctx.Err()
	}
	fmt.Printf("PB %s: exact fixture SHA-256, nonce, AppID, owned hidden HWND, bounded ACK and clean exit verified\n", tag)
	return nil
}

func pipePair() (*os.File, *os.File, error) {
	var read, write syscall.Handle
	if err := syscall.CreatePipe(&read, &write, nil, 0); err != nil {
		return nil, nil, err
	}
	return os.NewFile(uintptr(read), "beta-probe-reader"), os.NewFile(uintptr(write), "beta-probe-writer"), nil
}

func cleanEnv(local string) []string {
	env := []string{"LOCALAPPDATA=" + local}
	for _, pair := range os.Environ() {
		k, _, _ := strings.Cut(pair, "=")
		k = strings.ToUpper(k)
		if k == "LOCALAPPDATA" || strings.HasPrefix(k, "HWIGOAT_") || strings.HasPrefix(k, "WEBVIEW2_") {
			continue
		}
		env = append(env, pair)
	}
	return env
}

func decode(line, nonce string) (uintptr, error) {
	suffix, ok := strings.CutPrefix(line, "HWIGOAT-NEXT-BETA-READY/1 " + nonce + " " + tag + " " + appID + " ")
	value := strings.TrimSuffix(suffix, "\n")
	n, err := strconv.ParseUint(value, 10, strconv.IntSize)
	if !ok || err != nil || n == 0 || strconv.FormatUint(n, 10)+"\n" != suffix {
		return 0, errors.New("beta child did not report the exact nonce, tag, AppID and canonical HWND")
	}
	return uintptr(n), nil
}

func ownedHiddenWindow(hwnd uintptr, pid uint32) bool {
	user32 := syscall.NewLazyDLL("user32.dll")
	owner := user32.NewProc("GetWindowThreadProcessId")
	visible := user32.NewProc("IsWindowVisible")
	var target uint32
	thread, _, _ := owner.Call(hwnd, uintptr(unsafe.Pointer(&target)))
	shown, _, _ := visible.Call(hwnd)
	return thread != 0 && target == pid && shown == 0
}

func managedCommand(args []string)error{
	s,err:=consent.Open(os.Getenv("LOCALAPPDATA"))
	if err!=nil{return err}
	switch args[0]{
	case "--beta-consent":
		if len(args)!=2{return errors.New("choose on or off explicitly")}
		switch args[1]{case "on":return s.Set(true);case "off":return s.Set(false)}
		return errors.New("choose on or off explicitly")
	case "--managed-session-fixture":
		if len(args)!=5{return errors.New("exact signed beta fixture and stable reference required")}
		return runSessionFixture(args[1],args[2],args[3],args[4],s)
	}
	return errors.New("unknown managed command")
}
