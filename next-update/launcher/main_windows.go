//go:build windows

// Native WebView2 launcher. Ordinary launch is offline by default; an explicit per-user choice may
// enable a signed startup check and the guarded after-close path.
package main

import (
	"bufio"
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"regexp"
	"strconv"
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
 return installBundlePinned(ctx,i,first,tag,dir,key,"")
}

func installBundlePinned(ctx context.Context, i *update.Installer, first bool, tag, dir string, key ed25519.PublicKey, pin string) error {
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
		if pin!="" && fmt.Sprintf("%x",sha256.Sum256(raw))!=pin {return nil,nil,errors.New("initial bundle manifest pin mismatch")}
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
	type ready struct { hwnd uintptr; err error }
	answered := make(chan ready, 1)
	notes := make(chan string, 8)
	go func(){
		defer close(notes)
		scanner := bufio.NewScanner(io.LimitReader(out, 1024))
		if !scanner.Scan() {
			answered <- ready{err: errors.New("signed browser did not return native readiness")}
			return
		}
		suffix, ok := strings.CutPrefix(scanner.Text(), want+" ")
		n, err := strconv.ParseUint(suffix, 10, strconv.IntSize)
		if !ok || err != nil || n == 0 {
			answered <- ready{err: errors.New("signed browser did not return the exact native readiness message and HWND")}
			return
		}
		answered <- ready{hwnd: uintptr(n)}
		prefix := "HWIGOAT-NEXT-CLOSE/1 " + ticket + " "
		for scanner.Scan() {
			phase, ok := strings.CutPrefix(scanner.Text(), prefix)
			if !ok { return }
			select { case notes <- phase: default: return }
		}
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
	var hwnd uintptr
	select{
	case ready := <-answered:
		if ready.err != nil { return ready.err }
		hwnd = ready.hwnd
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
	pid := uint32(cmd.Process.Pid)
	if err := closeProbeWindow(pid, hwnd); err != nil {
		return err
	}
	fmt.Printf("PROBE %s: posted WM_CLOSE to exact hidden browser HWND 0x%x, PID %d\n", tag, hwnd, pid)
	phases := []string{}
	for {
		select {
		case phase, ok := <-notes:
			if !ok {
				notes = nil
			} else {
				phases = append(phases,phase)
			}
		case err := <-exited:
			observedExit = true
			if err != nil { return fmt.Errorf("isolated browser did not close normally (%v): %w", phases, err) }
			for notes != nil {
				select {
				case phase, ok := <-notes:
					if !ok { notes = nil } else { phases = append(phases,phase) }
				case <-ctx.Done():
					return fmt.Errorf("close acknowledgement channel did not drain (%v): %w", phases, ctx.Err())
				}
			}
			if strings.Join(phases, ",") != "close-request,writer-drained,profile-saved,window-dropped" {
				return fmt.Errorf("incomplete normal-close acknowledgement: %v", phases)
			}
			fmt.Printf("READY %s %s; isolated native browser saved profile, dropped window and exited normally\n",tag,appID)
			return nil
		case <-ctx.Done():
			return fmt.Errorf("isolated browser exit after exact HWND WM_CLOSE timed out (phases %v): %w", phases,ctx.Err())
		}
	}
}

func closeProbeWindow(pid uint32, hwnd uintptr) error {
	user32 := syscall.NewLazyDLL("user32.dll")
	owner := user32.NewProc("GetWindowThreadProcessId")
	isVisible := user32.NewProc("IsWindowVisible")
	post := user32.NewProc("PostMessageW")
	var target uint32
	thread, _, _ := owner.Call(hwnd, uintptr(unsafe.Pointer(&target)))
	visible, _, _ := isVisible.Call(hwnd)
	if thread == 0 || target != pid || visible != 0 {
		return fmt.Errorf("native readiness HWND 0x%x was not a hidden window of child PID %d",hwnd,pid)
	}
	ok, _, err := post.Call(hwnd, 0x0010, 0, 0) // WM_CLOSE.
	if ok == 0 {
		return err
	}
	return nil
}


var ownerPolicyKey string // Separate fixed owner-policy public trust; empty is not provisioned.

func maintenanceAuthority() ed25519.PublicKey {
 k,err:=base64.StdEncoding.Strict().DecodeString(ownerPolicyKey)
 if err!=nil||len(k)!=ed25519.PublicKeySize||base64.StdEncoding.EncodeToString(k)!=ownerPolicyKey{return nil}
 product,e:=trustedKey()
 if e!=nil||bytes.Equal(k,product){return nil} // never authorize maintenance with product signing key
 return ed25519.PublicKey(k)
}
func checkLaunchMaintenance(ctx context.Context,i *update.Installer)error{
 key:=maintenanceAuthority()
 if key==nil{
  if ownerPolicyKey!=""{return errors.New("설치된 운영 정책 권한이 유효하지 않습니다. 사용자 데이터는 변경하지 않았습니다.")}
  enrolled,e:=i.HasAppMaintenanceReceipt()
  if e!=nil{return e}
  if enrolled{return errors.New("기존 운영 정책 연결을 확인할 수 없습니다. 등록된 권한의 복구가 필요합니다.")}
  return nil // deliberately unprovisioned; normal product-signed updater remains independent
 }
 l,err:=i.OpenActive()
 if err!=nil{return err}
 version:=l.Version()
 if err=l.Close();err!=nil{return err}
 d,err:=i.AppMaintenance(ctx,key,version,time.Now())
 if err!=nil{return err}
 if !d.BlockLaunch{return nil}
 if d.RequireUpdate{
  // Existing verified official manifest/control, explicit local auto-update
  // choice and no-active-session checks remain prerequisites.
  if consent,cerr:=i.AutomaticPolicy();cerr==nil&&consent==update.AutomaticRequiredAfterClose{
   if feed,ferr:=i.OfficialFeed();ferr==nil {
    if err=feed.ApplyExplicit(ctx,i,d.MinimumVersion,probe);err==nil{
     if _,cleanupErr:=i.PruneInactiveOfficial(ctx);cleanupErr!=nil{fmt.Fprintln(os.Stderr,"Update succeeded; old-version cleanup deferred:",cleanupErr)}
     l,err=i.OpenActive()
     if err!=nil{return err}
     version=l.Version()
     if err=l.Close();err!=nil{return err}
     d,err=i.AppMaintenance(ctx,key,version,time.Now())
     if err!=nil{return err}
     if !d.BlockLaunch{return nil}
    }
   }
  }
 }
 return errors.New("휘고트 브라우저 점검 또는 필수 업데이트 중입니다. 기존 데이터는 변경하지 않았습니다. 잠시 후 다시 실행해 주세요.")
}

// Running browser stays in control of its own normal close lifecycle. Never
// send OS shutdown, force-close, kill, or target any other process.
func watchAppMaintenance(ctx context.Context,i *update.Installer,owner ed25519.PublicKey){
	ticker:=time.NewTicker(time.Minute)
	defer ticker.Stop()
	for{
		select{
		case <-ctx.Done():return
		case <-ticker.C:
			l,err:=i.OpenActive()
			if err!=nil{continue}
			current:=l.Version()
			_ = l.Close()
			d,err:=i.AppMaintenance(ctx,owner,current,time.Now())
			if err!=nil||!d.AskSafeClose||ctx.Err()!=nil{continue}
			_,_ = showDialog("휘고트 브라우저 점검","점검 또는 필수 업데이트가 요청되었습니다. 작업과 다운로드를 안전하게 저장한 뒤 브라우저를 닫아 주세요. 강제 종료하지 않습니다.",msgOK|iconInformation)
			return
		}
	}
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
	if ((args[0] == "--install" || args[0] == "--setup-ui") && len(args)==3) || (args[0]=="--setup-package" && len(args)==1) {
		if err := os.Mkdir(root, 0700); err != nil && !errors.Is(err, os.ErrExist) {
			return err
		}
	}
	i, err := update.NewInstaller(root, k)
	if err != nil {
		return err
	}
	ctx,cancel:=signal.NotifyContext(context.Background(),os.Interrupt)
	defer cancel()
	switch {
	case len(args)==3 && args[0]=="--bootstrap-initial-ui":
		return bootstrapInitialInterface(ctx,i,k,args[1],args[2])
	case len(args)==1 && args[0]=="--setup-package":
		return installPackage(ctx,i,root,k)
	case len(args)==3 && args[0]=="--setup-ui":
		return setupInterface(ctx,i,func() error{return installBundle(ctx,i,true,args[1],args[2],k)})
	case len(args)==1 && args[0]=="--import-cef-installed-ui":
		return chooseInstalledCEFImport(ctx,i,cache)
	case len(args)==1 && args[0]=="--import-cef-installed-menu":
		if err:=chooseInstalledCEFImport(ctx,i,cache);err!=nil{
			_,popupErr:=showDialog(titleInstalledCEF,"기존 데이터는 그대로 남습니다.\n\n"+err.Error(),msgOK|iconInformation)
			return popupErr
		}
		return nil
	case len(args)==1 && args[0]=="--import-cef-standalone-ui":
		return chooseCEFImport(ctx,i,cache)
	case len(args)==1 && args[0]=="--import-cef-standalone-menu":
		if err:=chooseCEFImport(ctx,i,cache);err!=nil {
			_,popupErr:=showDialog(titleCEFImport,"데이터를 가져오지 않았습니다. 기존 파일은 변경하지 않았습니다.\n\n"+err.Error(),msgOK|iconInformation)
			return popupErr
		}
		return nil
	case len(args)==1 && args[0]=="--import-legacy-ui":
		return chooseLegacyImport(i,cache)
	case len(args)==1 && args[0]=="--import-legacy-menu":
		if err:=chooseLegacyImport(i,cache);err!=nil{
			_,popupErr:=showDialog(titleLegacy,err.Error(),msgOK|iconInformation)
			return popupErr
		}
		return nil
	case len(args)==1 && args[0]=="--beta-settings-ui":
		if err:=chooseBetaConsent(i,cache);err!=nil{
			_,popupErr:=showDialog(titleBeta,"베타 설정을 저장하지 못했습니다. 정식판은 변경하지 않았습니다.",msgOK|iconInformation)
			if popupErr!=nil{return popupErr}
			return err
		}
		return nil
	case len(args)==1 && args[0]=="--update-settings-ui":
		l,err:=i.OpenActive()
		if err!=nil{return err}
		if err:=l.Close();err!=nil{return err}
		return chooseUpdates(i,false)
	case len(args)==1 && args[0]=="--recovery-ui":
		return chooseRecovery(ctx,i)
	case len(args)==3 && (args[0]=="--install" || args[0]=="--apply"):
		if err:=installBundle(ctx, i, args[0]=="--install", args[1], args[2], k);err!=nil{return err}
        if args[0]=="--apply"{if _,err:=i.PruneInactiveOfficial(ctx);err!=nil{fmt.Fprintln(os.Stderr,"Update succeeded; old-version cleanup deferred:",err)}}
        return nil
	case len(args)==2 && args[0]=="--recover":
		if err:=i.RecoverPrevious(ctx,args[1],probe);err!=nil{return err}
        if _,err:=i.PruneInactiveOfficial(ctx);err!=nil{fmt.Fprintln(os.Stderr,"Recovery succeeded; old-version cleanup deferred:",err)}
        return nil
	case len(args)==1 && args[0]=="--check-official":
		f,err:=i.OfficialFeed()
		if err!=nil { return err }
		floor,err:=i.UpdateFloor()
		if err!=nil { return err }
		o,ok,err:=f.Discover(ctx,floor)
		if err!=nil { return err }
		if !ok {
			fmt.Println("No newer verified stable WebView2 release.")
			return nil
		}
		fmt.Printf("Verified offer %s; required notice=%t. No installation was attempted.\n",o.Version(),o.RequiredNotice())
		return nil
	case len(args)==2 && args[0]=="--apply-official":
		f,err:=i.OfficialFeed()
		if err!=nil { return err }
		if err:=f.ApplyExplicit(ctx,i,args[1],probe);err!=nil{return err}
        if _,err:=i.PruneInactiveOfficial(ctx);err!=nil{fmt.Fprintln(os.Stderr,"Update succeeded; old-version cleanup deferred:",err)}
        return nil
	case (len(args)==1||len(args)==2) && args[0]=="--auto-updates":
		if len(args)==2{
			if err:=i.SetAutomaticPolicy(update.AutomaticPolicy(args[1]));err!=nil{return err}
		}
		policy,err:=i.AutomaticPolicy()
		if err!=nil{return err}
		fmt.Printf("Automatic updates: %s\n",policy)
		return nil
	case len(args)==1 && (args[0]=="--updater-status" || args[0]=="--updater-status-ui"):
		managed:="관리되는 브라우저 없음 또는 검증 불가"
		managedOK:=false
		if l,err:=i.OpenActive();err==nil {
			managed="관리되는 브라우저: "+l.Version()
			managedOK=true
			if err=l.Close();err!=nil{return err}
		}
		trust:="원격 운영 정책 미연결 (일반 서명 업데이트만 지원)"
		if ownerPolicyKey=="" {
			present,e:=i.HasAppMaintenanceReceipt();if e!=nil{return e}
			if present{trust="기존 운영 정책 권한 복구 필요 (실행 보호 중)"}
		} else if maintenanceAuthority()==nil {trust="운영 정책 공개 키 검증 실패 (실행 보호 중)"}
		if owner:=maintenanceAuthority();len(owner)==ed25519.PublicKeySize && !bytes.Equal(owner,k) {
			trust="운영 정책 공개 키 설정됨 (실시간 연결 미확인)"
		}
		policy,err:=i.AutomaticPolicy()
		if err!=nil {return err}
		text:="업데이터 설치됨\n"+managed+"\n"+trust+"\n자동 업데이트 설정: "+string(policy)+"\n기존 비관리 브라우저는 자동 변경되지 않습니다."
		if args[0]=="--updater-status-ui" {
			if err:=standaloneUpdaterInterface(ctx,i,k,text,managedOK);err!=nil{
				_,_=showDialog(titleStandaloneUpdater,"업데이트 작업을 완료하지 못했습니다. 기존 데이터는 그대로 유지됩니다.\n\n"+err.Error(),msgOK|iconInformation)
				return err
			}
			return nil
		}
		fmt.Println(text)
		return nil
	case len(args)==1 && args[0]=="--status":
		l,err:=i.OpenActive()
		if err!=nil{return err}
		defer l.Close()
		fmt.Println(l.Version())
		return nil
	case len(args)==1 && args[0]=="--launch":
		if err:=checkLaunchMaintenance(ctx,i);err!=nil{return err}
		out,err:=i.RunManaged(ctx,func(path string)(func() error,error){
			cmd:=exec.Command(path,"--next-managed-launch")
			cmd.Env=processEnv("")
			if err:=cmd.Start();err!=nil{return nil,err}
			waitCtx,cancelWait:=context.WithCancel(ctx)
			if owner:=maintenanceAuthority();owner!=nil{
				go watchAppMaintenance(waitCtx,i,owner)
			}
			return func()error{defer cancelWait();return cmd.Wait()},nil
		},probe)
		if out.UpdateError!=nil{
			fmt.Fprintf(os.Stderr,"No automatic update applied: %v\n",out.UpdateError)
		}else if out.Applied{
			fmt.Printf("Verified update %s applied after last close; browser not relaunched.\n",out.OfferVersion)
            if _,err:=i.PruneInactiveOfficial(ctx);err!=nil{fmt.Fprintln(os.Stderr,"Update succeeded; old-version cleanup deferred:",err)}
		}else if out.OfferVersion!= "" {
			fmt.Printf("Verified official offer: %s. No automatic update applied.\n",out.OfferVersion)
		}
		return err
	}
	return errors.New("usage: --setup-package | --setup-ui TAG BUNDLE | --update-settings-ui | --recovery-ui | --import-legacy-ui | --import-cef-standalone-ui | --install TAG BUNDLE | --apply TAG BUNDLE | --recover TAG | --check-official | --apply-official TAG | --auto-updates [off|required-after-close] | --status | --launch")
}

func main(){
	args := os.Args[1:]
	// A packaged Setup is a distinct file. The durable copy keeps the launcher
	// filename, so double-clicks on installed shortcuts do not re-enter setup.
	setup := len(args)==0 && strings.EqualFold(filepath.Base(os.Args[0]),setupExe)
	if setup { args=[]string{"--setup-package"} }
	if err := run(args); err != nil {
		if setup { _,_=showDialog(titleSetup,"설치하지 못했습니다.\n\n"+err.Error(),msgOK|0x10) }
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
