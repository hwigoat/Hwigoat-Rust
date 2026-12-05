package main

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/ed25519"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

func cefTestZip(t *testing.T, extra string) *zip.Reader {
	t.Helper()
	var b bytes.Buffer
	w := zip.NewWriter(&b)
	names := append([]string{}, cefFiles...)
	if extra != "" {
		names = append(names, extra)
	}
	for _, name := range names {
		f, e := w.Create(name)
		if e != nil {
			t.Fatal(e)
		}
		if _, e = f.Write([]byte("fixture")); e != nil {
			t.Fatal(e)
		}
	}
	if e := w.Close(); e != nil {
		t.Fatal(e)
	}
	r, e := zip.NewReader(bytes.NewReader(b.Bytes()), int64(b.Len()))
	if e != nil {
		t.Fatal(e)
	}
	return r
}

func TestCefSideBySideTransaction(t *testing.T) {
	parent := t.TempDir()
	old := filepath.Join(parent, "installed")
	if err := os.WriteFile(old, []byte("previous binary"), 0600); err != nil {
		t.Fatal(err)
	}
	profile := filepath.Join(parent, "profile")
	if err := os.WriteFile(profile, []byte("user data"), 0600); err != nil {
		t.Fatal(err)
	}
	dest := filepath.Join(parent, "cef-preview")
	health := func(exe string) error {
		if got, e := os.ReadFile(exe); e != nil || string(got) != "fixture" {
			t.Fatalf("wrong staged binary: %v", e)
		}
		if _, e := os.Stat(dest); !os.IsNotExist(e) {
			t.Fatal("committed before health passed")
		}
		return nil
	}
	for _, unsafe := range []string{"locales/../oops.pak", "locales/CON.pak", "LIBCEF.DLL", "locales/sample:stream.pak", "not-engine.exe"} {
		if e := commitCefPreview(cefTestZip(t, unsafe), dest, func(string) error { t.Fatal("health ran on rejected package"); return nil }); e == nil {
			t.Fatal("accepted unexpected member")
		}
	}
	if e := commitCefPreview(cefTestZip(t, ""), dest, func(exe string) error { _ = health(exe); return errors.New("test health failure") }); e == nil {
		t.Fatal("accepted failed health")
	}
	if n, e := os.ReadDir(parent); e != nil || len(n) != 2 {
		t.Fatalf("failed stage leaked: %v %v", n, e)
	}
	if e := commitCefPreview(cefTestZip(t, ""), dest, health); e != nil {
		t.Fatal(e)
	}
	if got, e := os.ReadFile(filepath.Join(dest, "libcef.dll")); e != nil || string(got) != "fixture" {
		t.Fatal("engine not installed")
	}
	for _, v := range []struct{ path, body string }{{old, "previous binary"}, {profile, "user data"}} {
		if got, e := os.ReadFile(v.path); e != nil || string(got) != v.body {
			t.Fatalf("changed existing state: %v", e)
		}
	}
	if e := commitCefPreview(cefTestZip(t, ""), dest, health); e == nil {
		t.Fatal("overwrote existing CEF")
	}
}

// Windows developer CI supplies an actual CEF package and smoke harness. The
// fixture signs metadata with a fresh test key, not the public update key.
func TestRealCEFUpdateRoundTrip(t *testing.T) {
	bundle, smoke := os.Getenv("CEF_TEST_ZIP"), os.Getenv("CEF_TEST_SMOKE_SCRIPT")
	if bundle == "" && smoke == "" {
		t.Skip("requires Windows CEF artifact")
	}
	if runtime.GOOS != "windows" || bundle == "" || smoke == "" {
		t.Fatal("requires both Windows CEF fixture inputs")
	}
	root := t.TempDir()
	const v = "1.3.0"
	info, e := os.Stat(bundle)
	if e != nil {
		t.Fatal(e)
	}
	if info.Size() <= 128<<20 {
		t.Fatalf("test must exercise legacy size limit: %d", info.Size())
	}
	hash, e := fileHash(bundle)
	if e != nil {
		t.Fatal(e)
	}
	m := manifest{Version: v, Size: info.Size(), SHA256: hash, File: assetName(v, true), Kind: "cef-preview-win64"}
	data, e := json.Marshal(m)
	if e != nil {
		t.Fatal(e)
	}
	pub, priv, e := ed25519.GenerateKey(nil)
	if e != nil {
		t.Fatal(e)
	}
	sig := []byte(base64.StdEncoding.EncodeToString(ed25519.Sign(priv, data)))
	if _, e = verifyManifest(data, sig, pub, "1.2.5"); e == nil {
		t.Fatal("stable channel accepted CEF manifest")
	}
	releases := []byte(fmt.Sprintf(`[{"tag_name":"v%s-cef-preview","assets":[{"name":"cef-preview.json"},{"name":"cef-preview.sig"},{"name":"%s"}]}]`, v, m.File))
	prefix := releaseBase + "v" + v + "-cef-preview/"
	fetch := func(u string, _ int64) ([]byte, error) {
		switch u {
		case releaseAPI:
			return releases, nil
		case prefix + "cef-preview.json":
			return data, nil
		case prefix + "cef-preview.sig":
			return sig, nil
		}
		return nil, fmt.Errorf("unexpected test metadata URL %s", u)
	}
	stages := []string{}
	report := func(phase, _, _ string) { stages = append(stages, phase) }
	download := func(u, path string, m manifest, progress func(int64, int64), verifying func()) error {
		if u != prefix+m.File {
			return fmt.Errorf("unexpected test bundle URL %s", u)
		}
		f, e := os.Open(bundle)
		if e != nil {
			return e
		}
		defer f.Close()
		return storeAsset(f, m.Size, path, m, progress, verifying)
	}
	got, e := prepareUpgradeType(root, pub, fetch, download, report, "123", true)
	if e != nil || got != m || strings.Join(stages, ",") != "checking,downloading,verifying,ready" {
		t.Fatalf("prepare: %v %v %v", got, e, stages)
	}
	_, path, e := pendingType(root, pub, installedVersion(root), true)
	if e != nil {
		t.Fatal(e)
	}
	opened, e := os.Open(path)
	if e != nil {
		t.Fatal(e)
	}
	defer opened.Close()
	archive, e := verifiedArchive(opened, m)
	if e != nil {
		t.Fatal(e)
	}
	profile := filepath.Join(root, "old-profile")
	if e = os.WriteFile(profile, []byte("leave me alone"), 0600); e != nil {
		t.Fatal(e)
	}
	dest := filepath.Join(root, "engines", v)
	e = commitCefPreview(archive, dest, func(exe string) error {
		ctx, cancel := context.WithTimeout(context.Background(), time.Minute)
		defer cancel()
		cmd := exec.CommandContext(ctx, "pwsh.exe", "-NoProfile", "-NonInteractive", "-File", smoke, "-Executable", exe)
		out, e := cmd.CombinedOutput()
		t.Logf("%s", out)
		return e
	})
	if e != nil {
		t.Fatal(e)
	}
	if _, e = os.Stat(filepath.Join(dest, "HwigoatRustCef.exe")); e != nil {
		t.Fatal(e)
	}
	if os.Getenv("CEF_TEST_REQUIRE_HELPER") == "1" {
		if _, e = os.Stat(filepath.Join(dest, "HwigoatRustCefUpdatePreview.exe")); e != nil {
			t.Fatal(e)
		}
	}
	if got, e := os.ReadFile(profile); e != nil || string(got) != "leave me alone" {
		t.Fatal("existing profile changed")
	}
}
