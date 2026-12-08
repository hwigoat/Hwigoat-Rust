package main

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"sync/atomic"
	"testing"

	"../servicing"
)

type simulatedFeed struct {
	data, raw, sig []byte
	downloaded     string
	mode           string
	checks         atomic.Int32
}

func (f *simulatedFeed) Discover(_ context.Context, key ed25519.PublicKey, v string) (servicing.Accepted, bool, error) {
	a, e := servicing.Verify(f.raw, f.sig, key, v)
	return a, e == nil, e
}

func (f *simulatedFeed) Download(_ context.Context, a servicing.Accepted, root string) (*servicing.Staged, error) {
	s, e := servicing.Stage(root, a, bytes.NewReader(f.data))

	if e != nil && s != nil {
		_ = s.Discard()
	}
	return s, e
}

func (f *simulatedFeed) Lookup(_ context.Context, v string) ([]byte, []byte, bool, error) {
	if v != "1.3.1" {
		return nil, nil, false, errors.New("wrong version")
	}
	f.checks.Add(1)
	switch f.mode {
	case "withdrawn":
		return nil, nil, false, nil
	case "offline":
		return nil, nil, false, errors.New("offline")
	default:
		return f.raw, f.sig, true, nil
	}
}

const fixtureSource = `package main
import("os";"path/filepath";"time")
func main(){
 actual,_:=os.Executable()
 place := filepath.Base(filepath.Dir(actual))
 if len(os.Args)>1 && os.Args[1]=="--probe" {return}
 if marker:=os.Getenv("HWIGOAT_FIXTURE_LAUNCH"); marker!="" {
  if err:=os.WriteFile(marker,[]byte(place),0600);err!=nil{os.Exit(2)}
 }
 if os.Getenv("HWIGOAT_FIXTURE_MODE")=="first-migrated-opt-in"{
  time.Sleep(250*time.Millisecond)
  if err:=os.WriteFile(filepath.Join(os.Getenv("LOCALAPPDATA"),"HwigoatRust-Cef","browser.json"),[]byte("{\"auto_update\":true,\"preserve\":42}"),0600);err!=nil{os.Exit(6)}
 }
 if marker:=os.Getenv("HWIGOAT_FIXTURE_STAGED"); marker!="" {
  limit:=time.Now().Add(12*time.Second)
  for {if _,err:=os.Stat(marker);err==nil{break};if time.Now().After(limit){os.Exit(3)};time.Sleep(25*time.Millisecond)}
 }
 switch os.Getenv("HWIGOAT_FIXTURE_MODE"){
 case "unclean":os.Exit(7)
 case "opted-out-after-download":
  if err:=os.WriteFile(filepath.Join(os.Getenv("LOCALAPPDATA"),"HwigoatRust-Cef","browser.json"),[]byte("{\"auto_update\":false,\"preserve\":42}"),0600);err!=nil{os.Exit(5)}
 }
}`

func buildFixture(t *testing.T) []byte {
	t.Helper()
	d := t.TempDir()
	src := filepath.Join(d, "engine.go")
	out := filepath.Join(d, "engine.exe")
	if err := os.WriteFile(src, []byte(fixtureSource), 0o600); err != nil {
		t.Fatal(err)
	}
	if log, err := exec.Command("go", "build", "-o", out, src).CombinedOutput(); err != nil {
		t.Fatalf("fixture engine compile %v %s", err, log)
	}
	b, err := os.ReadFile(out)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func feedFixture(t *testing.T, exe []byte) (ed25519.PublicKey, *simulatedFeed) {
	t.Helper()
	var b bytes.Buffer
	w := zip.NewWriter(&b)
	for _, name := range []string{"HwigoatRustCef.exe", "HwigoatRustCef.dll", "HwigoatRustCef.exe.manifest", "libcef.dll", "chrome_elf.dll", "resources.pak", "icudtl.dat", "chrome_100_percent.pak", "chrome_200_percent.pak", "v8_context_snapshot.bin", "locales/en-US.pak", "LICENSE.txt", "CREDITS.html", "archive.json"} {
		f, e := w.Create(name)
		if e != nil {
			t.Fatal(e)
		}
		d := []byte("launcher test inventory placeholder")
		switch name {
		case "HwigoatRustCef.exe":
			d = exe
		case "HwigoatRustCef.exe.manifest":
			// Windows validates an external manifest before launching this
			// binary. A placeholder here prevents the readiness probe from
			// ever running, regardless of the updater's correctness.
			d = []byte(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity name="Hwigoat.Cef.Servicing.Fixture" version="1.0.0.0" processorArchitecture="amd64" type="win32"/>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security><requestedPrivileges>
      <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
    </requestedPrivileges></security>
  </trustInfo>
</assembly>`)
		}
		if _, e = f.Write(d); e != nil {
			t.Fatal(e)
		}
	}
	if err := w.Close(); err != nil {
		t.Fatal(err)
	}
	data := b.Bytes()
	hash := sha256.Sum256(data)
	m := servicing.Manifest{Channel: "cef-installed-win64-v1", Version: "1.3.1", Archive: "Hwigoat_Rust_CEF_Installed_v1.3.1_x64.zip", Size: int64(len(data)), SHA256: hex.EncodeToString(hash[:])}
	raw, e := json.Marshal(m)
	if e != nil {
		t.Fatal(e)
	}
	key, priv, e := ed25519.GenerateKey(nil)
	if e != nil {
		t.Fatal(e)
	}
	sig := ed25519.Sign(priv, append([]byte("HwigoatRust installed CEF update v1\x00"), raw...))
	return key, &simulatedFeed{data: data, raw: raw, sig: []byte(base64.StdEncoding.EncodeToString(sig))}
}

func TestLauncherUsesNewVersionOnlyAfterCleanOptedInExit(t *testing.T) {
	exe := buildFixture(t)
	for _, mode := range []string{"success", "first-migrated-opt-in", "withdrawn", "offline", "unclean", "opted-out-after-download", "unsigned-launcher", "opted-out"} {
		t.Run(mode, func(t *testing.T) {
			local := t.TempDir()
			root := filepath.Join(local, "Programs", "Hwigoat Rust", "cef-engines")
			engine := filepath.Join(root, "1.3.0", "HwigoatRustCef.exe")
			if err := os.MkdirAll(filepath.Dir(engine), 0o700); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(engine, exe, 0o700); err != nil {
				t.Fatal(err)
			}
			prefs := filepath.Join(local, "HwigoatRust-Cef", "browser.json")
			if err := os.MkdirAll(filepath.Dir(prefs), 0o700); err != nil {
				t.Fatal(err)
			}
			wantProfile := []byte(`{"auto_update":true,"preserve":42}`)
			if mode == "opted-out" {
				wantProfile = []byte(`{"auto_update":false,"preserve":42}`)
			}
			if mode != "first-migrated-opt-in" {
				if err := os.WriteFile(prefs, wantProfile, 0o600); err != nil {
					t.Fatal(err)
				}
			}
			key, f := feedFixture(t, exe)
			marker := filepath.Join(local, "launch.txt")
			f.mode, f.downloaded = mode, filepath.Join(local, "staged.txt")
			t.Setenv("LOCALAPPDATA", local)
			t.Setenv("HWIGOAT_FIXTURE_LAUNCH", marker)
			t.Setenv("HWIGOAT_FIXTURE_STAGED", f.downloaded)
			t.Setenv("HWIGOAT_FIXTURE_MODE", mode)
			if mode == "unsigned-launcher" || mode == "opted-out" {
				t.Setenv("HWIGOAT_FIXTURE_STAGED", "")
				if mode == "unsigned-launcher" {
					key = nil
				}
			}
			probe := func(ctx context.Context, path string) error {
				cmd := exec.CommandContext(ctx, path, "--probe")
				cmd.Dir = filepath.Dir(path)
				return cmd.Run()
			}
			var mu sync.Mutex
			var outcomes []string
			observe := func(stage string, detail error) {
				mu.Lock()
				defer mu.Unlock()
				if detail != nil {
					outcomes = append(outcomes, stage+": "+detail.Error())
				} else {
					outcomes = append(outcomes, stage)
				}
				if stage == "ready" {
					if err := os.WriteFile(f.downloaded, []byte("ready"), 0o600); err != nil {
						t.Error(err)
					}
				}
			}
			err := runWithServicing(root, local, nil, f, key, probe, observe)
			if (mode == "unclean") != (err != nil) {
				t.Fatalf("unexpected normal process result: %v", err)
			}
			if actual, e := os.ReadFile(marker); e != nil || string(actual) != "1.3.0" {
				t.Fatalf("initial shortcut selected %q, %v", actual, e)
			}
			wantVersion := "1.3.0"
			if mode == "success" || mode == "first-migrated-opt-in" {
				wantVersion = "1.3.1"
			}
			got, _, err := servicing.ActiveEngine(root)
			if err != nil || got != wantVersion {
				mu.Lock()
				defer mu.Unlock()
				t.Fatalf("version = %s; want %s: %v; outcome: %v", got, wantVersion, err, outcomes)
			}
			checks := int32(0)
			if mode == "success" || mode == "first-migrated-opt-in" {
				checks = 2
			} else if mode == "offline" || mode == "withdrawn" {
				checks = 1
			}
			if f.checks.Load() != checks {
				t.Fatalf("wrong restart check count %d", f.checks.Load())
			}
			if mode == "opted-out-after-download" {
				wantProfile = []byte(`{"auto_update":false,"preserve":42}`)
			}
			if actual, e := os.ReadFile(prefs); e != nil || !bytes.Equal(actual, wantProfile) {
				t.Fatal("profile modified by servicing")
			}
			t.Setenv("HWIGOAT_FIXTURE_STAGED", "")
			t.Setenv("HWIGOAT_FIXTURE_MODE", "")
			if err := runWithServicing(root, local, []string{"--url=https://example.test"}, nil, nil, nil, nil); err != nil {
				t.Fatal(err)
			}
			if actual, e := os.ReadFile(marker); e != nil || string(actual) != wantVersion {
				t.Fatalf("next shortcut selected %q, %v", actual, e)
			}
		})
	}
}

func TestConcurrentShortcutReadersExcludeUpdater(t *testing.T) {
	root := t.TempDir()
	a, err := servicing.AcquireLaunch(root)
	if err != nil {
		t.Fatal(err)
	}
	defer a.Close()
	b, err := servicing.AcquireLaunch(root)
	if err != nil {
		t.Fatal("second shortcut could not enter", err)
	}
	defer b.Close()
	if w, err := servicing.AcquireInstall(root); err == nil {
		_ = w.Close()
		t.Fatal("writer entered during browser launch")
	}
	if err = a.Close(); err != nil {
		t.Fatal(err)
	}
	if err = b.Close(); err != nil {
		t.Fatal(err)
	}
	w, err := servicing.AcquireInstall(root)
	if err != nil {
		t.Fatal(err)
	}
	defer w.Close()
	if a, err := servicing.AcquireLaunch(root); err == nil {
		_ = a.Close()
		t.Fatal("launch entered during activation")
	}
}
