package main

import (
	"archive/zip"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

const stockID = "261211_1.2.6"
const nextID = "1.3.0"
const tagNext = "1.3.0b_pb"
const archiveName = "Hwigoat-The-Next-1.3.0b-pb-Windows-x64.zip"
const archiveSize = 252666355
const archiveHash = "433c37ee557ee275e101c40b8911cdabed84c26696a4125e4af1ef807baa6842"
const sourceNext = "65b39fe8680355ee32c88d5f53a29ea2c9e8dadb"
const profileNext = "HwigoatRust-Cef-1.3.0-PublicBeta"

// These are public verification data, fixed at packaging. No switchable key,
// override URL, test-key mode, or untrusted version or file parameter.
var nextSignature, stockHash string

func descriptor() string {
	return fmt.Sprintf("Hwigoat/opt-in/windows-x64/v1\n%s\n%s\n%s\n%s\n%s\n%d\n%s\n", deploymentID, tagNext, nextID, sourceNext, archiveName, archiveSize, archiveHash)
}
func authentic(key ed25519.PublicKey, sig string) error {
	s, e := base64.StdEncoding.DecodeString(sig)
	if e != nil || len(key) != ed25519.PublicKeySize || !ed25519.Verify(key, []byte(descriptor()), s) {
		return errors.New("invalid opt-in signature")
	}
	return nil
}
func eligible(root string) error {
	v := recordedVersion(root)
	if v != deploymentID || !newer(nextID, v) || activeNext(root) {
		return errors.New("ineligible installation or replay")
	}
	return nil
}
func plain(p string, dir bool) error {
	st, e := os.Lstat(p)
	if e != nil {
		return e
	}
	if linked(st) || st.IsDir() != dir || (!dir && !st.Mode().IsRegular()) {
		return errors.New("unsafe installation path")
	}
	return nil
}
func sub(parent, name string) (string, error) {
	p := filepath.Join(parent, name)
	if e := os.Mkdir(p, 0700); e != nil && !os.IsExist(e) {
		return "", e
	}
	return p, plain(p, true)
}
func fetchNext(dst string) error {
	dest := releaseBase + tagNext + "/" + archiveName
	req, e := http.NewRequest("GET", dest, nil)
	if e != nil || !trustedUpdateURL(req.URL) {
		return errors.New("invalid release URL")
	}
	req.Header.Set("User-Agent", "Hwigoat/1.2.6-ExplicitBeta")
	r, e := updateClient.Do(req)
	if e != nil {
		return e
	}
	defer r.Body.Close()
	if r.StatusCode != 200 || r.ContentLength > archiveSize {
		return errors.New("unavailable or oversized package")
	}
	f, e := os.CreateTemp(filepath.Dir(dst), ".download-*")
	if e != nil {
		return e
	}
	defer os.Remove(f.Name())
	h := sha256.New()
	n, e := io.Copy(io.MultiWriter(f, h), io.LimitReader(r.Body, archiveSize+1))
	if e == nil {
		e = f.Sync()
	}
	ce := f.Close()
	if e != nil || ce != nil || n != archiveSize || fmt.Sprintf("%x", h.Sum(nil)) != archiveHash {
		return errors.New("download integrity failure")
	}
	if _, e = os.Lstat(dst); !os.IsNotExist(e) {
		return errors.New("download path changed")
	}
	return os.Rename(f.Name(), dst)
}
func member(p string) (string, error) {
	prefix := strings.TrimSuffix(archiveName, ".zip") + "/"
	name, ok := strings.CutPrefix(p, prefix)
	if !ok || !filepath.IsLocal(name) || strings.ContainsAny(name, "\\:\x00") {
		return "", errors.New("invalid archive path")
	}
	parts := strings.Split(name, "/")
	if len(parts) > 2 || len(parts) == 2 && parts[0] != "locales" {
		return "", errors.New("unexpected directory")
	}
	for _, part := range parts {
		if part == "" || strings.TrimRight(part, ". ") != part {
			return "", errors.New("noncanonical member")
		}
	}
	return filepath.FromSlash(name), nil
}

// Keep the authenticated archive for offline re-verification. Reject extra
// installed files, including stray DLLs and injected locale directories.
func engine(archive, dir string, extract bool) error {
	if e := plain(archive, false); e != nil {
		return e
	}
	if e := plain(dir, true); e != nil {
		return e
	}
	f, e := os.Open(archive)
	if e != nil {
		return e
	}
	defer f.Close()
	h := sha256.New()
	n, e := io.Copy(h, io.LimitReader(f, archiveSize+1))
	if e != nil || n != archiveSize || fmt.Sprintf("%x", h.Sum(nil)) != archiveHash {
		return errors.New("archive integrity failure")
	}
	z, e := zip.NewReader(f, n)
	if e != nil {
		return e
	}
	if extract {
		if _, e = sub(dir, "locales"); e != nil {
			return e
		}
	}
	if e = plain(filepath.Join(dir, "locales"), true); e != nil {
		return e
	}
	var total uint64
	seen := map[string]bool{}
	for _, file := range z.File {
		if file.FileInfo().IsDir() {
			continue
		}
		name, e := member(file.Name)
		if e != nil {
			return e
		}
		key := strings.ToLower(name)
		if seen[key] || !file.Mode().IsRegular() || file.UncompressedSize64 > (768<<20)-total {
			return errors.New("invalid package member")
		}
		total += file.UncompressedSize64
		seen[key] = true
		path := filepath.Join(dir, name)
		in, e := file.Open()
		if e != nil {
			return e
		}
		sum := sha256.New()
		var out io.Writer = sum
		var dst *os.File
		if extract {
			dst, e = os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
			if e != nil {
				in.Close()
				return e
			}
			out = io.MultiWriter(dst, sum)
		}
		count, e := io.Copy(out, io.LimitReader(in, int64(file.UncompressedSize64)+1))
		ce := in.Close()
		if dst != nil {
			if err := dst.Close(); err != nil {
				return err
			}
		}
		if e != nil || ce != nil || uint64(count) != file.UncompressedSize64 {
			return errors.New("incomplete ZIP member")
		}
		if e = plain(path, false); e != nil {
			return e
		}
		if e = verifyHash(path, fmt.Sprintf("%x", sum.Sum(nil))); e != nil {
			return e
		}
	}
	for _, key := range []string{"hwigoatrustcef.exe", "hwigoatrustcef.dll", "libcef.dll", "source.txt"} {
		if !seen[key] {
			return errors.New("incomplete runtime")
		}
	}
	b, e := boundedUpdateRead(filepath.Join(dir, "SOURCE.txt"), 128)
	if e != nil || strings.TrimSpace(string(b)) != sourceNext {
		return errors.New("source mismatch")
	}
	return filepath.WalkDir(dir, func(path string, d os.DirEntry, e error) error {
		if e != nil {
			return e
		}
		if e = plain(path, d.IsDir()); e != nil {
			return e
		}
		r, e := filepath.Rel(dir, path)
		if e != nil {
			return e
		}
		if d.IsDir() && (r == "." || r == "locales") || !d.IsDir() && seen[strings.ToLower(r)] {
			return nil
		}
		return errors.New("unexpected installed file")
	})
}

type item struct {
	URL   string `json:"url"`
	Title string `json:"title"`
}
type window struct {
	Tabs   []item `json:"tabs"`
	Active int    `json:"active"`
}
type session struct {
	Windows    []window `json:"windows"`
	Tabs       []item   `json:"tabs"`
	Active     int      `json:"active"`
	Bookmarks  []item   `json:"bookmarks"`
	Shortcuts  []item   `json:"shortcuts"`
	Light      bool     `json:"light"`
	AutoUpdate bool     `json:"auto_update"`
	Restore    bool     `json:"cef_restore_tabs"`
}

func durable(s string) bool {
	u, e := url.Parse(s)
	if e != nil || len(s) > 8192 || u.User != nil || u.Hostname() == "" || (u.Scheme != "http" && u.Scheme != "https") {
		return false
	}
	host := strings.TrimSuffix(strings.ToLower(u.Hostname()), ".")
	if host == "localhost" || strings.HasSuffix(host, ".localhost") || host == "127.0.0.1" || host == "::1" {
		return false
	}
	lower := strings.ToLower(host + u.Path)
	for _, part := range []string{"oauth", "signin", "login", "authorize", "/auth", "password", "/callback", "/token", "/saml", "accounts."} {
		if strings.Contains(lower, part) {
			return false
		}
	}
	for _, q := range []string{u.RawQuery, u.Fragment} {
		args, e := url.ParseQuery(q)
		if e != nil {
			return false
		}
		for k := range args {
			k = strings.ToLower(k)
			if strings.Contains(k, "token") || strings.Contains(k, "secret") || strings.Contains(k, "password") || k == "code" || k == "session" || k == "samlresponse" {
				return false
			}
		}
	}
	return true
}
func migrate(raw []byte) ([]byte, error) {
	var old session
	if err := json.Unmarshal(raw, &old); err != nil {
		return nil, err
	}
	out := session{Windows: []window{}, Tabs: []item{}, Bookmarks: []item{}, Shortcuts: []item{}, Light: old.Light}
	if len(old.Windows) == 0 {
		old.Windows = []window{{old.Tabs, old.Active}}
	}
	// Restore one supported window. Flatten secondary windows without
	// importing credentials, WebView2 storage, history, or unrelated fields.
	for _, w := range old.Windows {
		for i, t := range w.Tabs {
			if len(out.Tabs) < 80 && durable(t.URL) {
				if i <= w.Active && len(out.Windows) == 0 {
					out.Active = len(out.Tabs)
				}
				out.Tabs = append(out.Tabs, t)
			}
		}
		if len(out.Tabs) > 0 && len(out.Windows) == 0 {
			out.Windows = append(out.Windows, window{})
		}
	}
	if len(out.Tabs) > 0 {
		out.Windows[0] = window{out.Tabs, out.Active}
		out.Restore = true
	}
	for _, b := range old.Bookmarks {
		if len(out.Bookmarks) < 500 && durable(b.URL) {
			out.Bookmarks = append(out.Bookmarks, b)
		}
	}
	for _, b := range old.Shortcuts {
		if len(out.Shortcuts) < 50 && durable(b.URL) {
			out.Shortcuts = append(out.Shortcuts, b)
		}
	}
	return json.Marshal(out)
}

func launchNext(dir string) error {
	app := filepath.Join(dir, "engine", "HwigoatRustCef.exe")
	data := filepath.Join(dir, "data")
	if e := plain(data, true); e != nil {
		return e
	}
	if e := plain(filepath.Join(data, profileNext), true); e != nil {
		return e
	}
	c := exec.Command(app)
	c.Dir = filepath.Dir(app)
	// The independently installed manual beta keeps its own profile.
	c.Env = envWith(os.Environ(), "LOCALAPPDATA="+data)
	return watchNext(c)
}

func checkSignature() error {
	key, e := trustedKey()
	if e != nil {
		return e
	}
	return authentic(key, nextSignature)
}
func reopen(root string) error {
	if recordedVersion(root) != deploymentID || !activeNext(root) {
		return errors.New("beta not committed")
	}
	if e := anchor(root, false); e != nil {
		return e
	}
	base := filepath.Join(root, betaDir)
	dir := filepath.Join(base, "installed")
	for _, p := range []string{root, base, dir} {
		if e := plain(p, true); e != nil {
			return e
		}
	}
	if e := engine(filepath.Join(base, "payload.zip"), filepath.Join(dir, "engine"), false); e != nil {
		return e
	}
	return launchNext(dir)
}

func transition(root, base, profile string) error {
	if e := eligible(root); e != nil {
		return e
	}
	if e := anchor(root, false); e != nil {
		return e
	}
	raw, e := boundedUpdateRead(profile, 32<<20)
	if e != nil {
		return e
	}
	prefs, e := migrate(raw)
	if e != nil {
		return e
	}
	if e = writeSmall(base, "session-before.json", string(raw)); e != nil {
		return e
	}
	snapshot := fmt.Sprintf("%x", sha256.Sum256(raw))
	if e = verifyHash(filepath.Join(base, "session-before.json"), snapshot); e != nil {
		return e
	}
	archive := filepath.Join(base, "payload.zip")
	if _, e = os.Lstat(archive); os.IsNotExist(e) {
		if e = writeSmall(base, "progress.txt", "downloading"); e != nil {
			return e
		}
		if e = fetchNext(archive); e != nil {
			return e
		}
	} else if e != nil {
		return e
	}
	// An existing genuine installation reuses its separate profile only.
	installed := filepath.Join(base, "installed")
	if _, err := os.Lstat(installed); err == nil {
		if plain(installed, true) != nil || plain(filepath.Join(installed, "engine"), true) != nil {
			return errors.New("installation conflict")
		}
		if e = engine(archive, filepath.Join(installed, "engine"), false); e != nil {
			return e
		}
		if e = checkIdle(root); e != nil {
			return e
		}
		if e = verifyHash(profile, snapshot); e != nil {
			return e
		}
		if e = launchNext(installed); e != nil {
			return e
		}
		return writeSmall(root, modeFile, tagNext)
	} else if !os.IsNotExist(err) {
		return err
	}
	stage, e := os.MkdirTemp(base, ".staged-")
	if e != nil {
		return e
	}
	defer os.RemoveAll(stage)
	runtime, e := sub(stage, "engine")
	if e != nil {
		return e
	}
	if e = engine(archive, runtime, true); e != nil {
		return e
	}
	data, e := sub(stage, "data")
	if e != nil {
		return e
	}
	dest, e := sub(data, profileNext)
	if e != nil {
		return e
	}
	if e = writeSmall(dest, "browser.json", string(prefs)); e != nil {
		return e
	}
	if e = verifyHash(profile, snapshot); e != nil {
		return e
	}
	if e = eligible(root); e != nil {
		return e
	}
	if e = closeBrowser(root); e != nil {
		return e
	}
	if e = writeSmall(base, "progress.txt", "verified"); e != nil {
		return e
	}

	if _, e = os.Lstat(installed); !os.IsNotExist(e) {
		return errors.New("installation conflict")
	}
	if e = os.Rename(stage, installed); e != nil {
		return e
	}
	if e = engine(archive, filepath.Join(installed, "engine"), false); e != nil {
		return e
	}
	if e = launchNext(installed); e != nil {
		return e
	}
	if e = eligible(root); e != nil {
		return e
	}
	return writeSmall(root, modeFile, tagNext)
}

// Incomplete opt-in returns to stock without lowering the signed-agent floor.
func restoreStock(root, exe string) error {
	if e := eligible(root); e != nil {
		return e
	}
	if e := anchor(root, false); e != nil {
		return e
	}
	if e := checkIdle(root); e != nil {
		return e
	}
	if e := fixedWrite(filepath.Join(root, "update-agent-"+stockID+".exe"), stockAgent, shippedSetup); e != nil {
		return e
	}
	return fixedWrite(exe, stockBrowser, shippedExe)
}
func convert(root string) error {
	unlock, e := acquireSetupLock(filepath.Join(root, "update-agent-lock"))
	if e != nil {
		return e
	}
	defer unlock()
	release, e := acquireUpgradeGate()
	if e != nil {
		return e
	}
	defer release()
	installation, e := acquireSetupLock(root)
	if e != nil {
		return e
	}
	defer installation()
	if e = eligible(root); e != nil {
		return e
	}
	local := filepath.Dir(root)
	program := filepath.Join(local, "Programs", "Hwigoat Rust")
	paths := installTargets(program)
	if len(paths) != 1 {
		return errors.New("ambiguous legacy shortcuts")
	}
	exe := paths[0]
	for _, dir := range []string{local, root, filepath.Join(local, "Programs"), program, filepath.Dir(exe), filepath.Join(local, "HwigoatRust")} {
		if e = plain(dir, true); e != nil {
			return e
		}
	}
	if e = plain(exe, false); e != nil {
		return e
	}
	if e = verifyHash(exe, fmt.Sprintf("%x", sha256.Sum256(prebuiltBinary))); e != nil {
		return e
	}
	if e = anchor(root, false); e != nil {
		return e
	}
	if !activeNext(root) {
		ch, err := boundedUpdateRead(filepath.Join(root, modeFile), 200)
		if err != nil || string(ch) != "stable" {
			return errors.New("invalid channel state")
		}
	}
	if e = os.Setenv("HWIGOAT_AUTOMATIC", "1"); e != nil {
		return e
	}
	if e = closeBrowser(root); e != nil {
		return e
	}
	profile := filepath.Join(local, "HwigoatRust", "session.json")
	if e = plain(profile, false); e != nil {
		return e
	}
	base, e := sub(root, betaDir)
	if e != nil {
		return e
	}
	if e = transition(root, base, profile); e != nil {
		if r := restoreStock(root, exe); r != nil {
			return fmt.Errorf("rollback failed: %w", r)
		}
		return fmt.Errorf("stock restored: %w", e)
	}
	return nil
}
func runChoice(root string) bool {
	if len(os.Args) < 2 {
		return false
	}
	switch os.Args[1] {
	case "--return-stable", "--choose-again":
		if len(os.Args) != 2 {
			os.Exit(2)
		}
		externalReturn(root, os.Args[1] == "--choose-again")
		return true
	case "--open-next":
		if len(os.Args) != 2 || reopen(root) != nil {
			alert("베타 파일 확인 또는 시작에 실패했습니다. 시작 메뉴에서 ‘휘고트 1.2.6 복귀’를 실행할 수 있습니다.")
			os.Exit(1)
		}
		monitor(root)
		return true
	case "--optin-next":
		if len(os.Args) != 4 || !validRequest(os.Args[3]) || !strings.HasPrefix(os.Args[3], os.Args[2]+"-") {
			os.Exit(2)
		}
		data, e := io.ReadAll(io.LimitReader(os.Stdin, 100))
		if e != nil || string(data) != tagNext+" "+os.Args[3] || eligible(root) != nil {
			os.Exit(2)
		}
		if !selectorParent(root, os.Args[2]) {
			os.Exit(2)
		}
		if _, e = os.Stdout.Write([]byte("OK")); e != nil {
			os.Exit(2)
		}
		out = io.Discard // the private acknowledgement pipe is closed by the selector
		if e = waitUpgradeParent(os.Args[2]); e != nil {
			os.Exit(3)
		}
		if e = convert(root); e != nil {
			// No paths or profile contents in user-visible status.
			cause := "deferred"
			if strings.HasPrefix(e.Error(), "stock restored: ") {
				cause = "stock restored"
				for _, reason := range []string{"archive integrity failure", "installation conflict", "invalid opt-in signature", "beta window did not become ready"} {
					if strings.HasSuffix(e.Error(), reason) {
						cause += ": " + reason
					}
				}
			}
			_ = writeSmall(root, "next-result.txt", cause)
			if v := recordedVersion(root); v == stockID || v == deploymentID {
				_ = relaunchUpgradeBrowser()
			}
			os.Exit(1)
		}
		_ = writeSmall(root, "next-result.txt", "ready")
		monitor(root)
		return true
	}
	return false
}
