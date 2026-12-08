package main

import (
	"context"
	"crypto/ed25519"
	"encoding/base64"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"

	"../servicing"
)

// Explicitly registered only in the real Windows verification workflow.
// Neither a private feed URL nor any test switch is available to the launcher.
func TestRealInstalledCEFSuccessor(t *testing.T) {
	old, dist := os.Getenv("REAL_CEF_BASELINE"), os.Getenv("REAL_CEF_SUCCESSOR")
	if old == "" && dist == "" {
		t.Skip("enable only in disposable real CEF rehearsal")
	}
	if old == "" || dist == "" {
		t.Fatal("real rehearsal needs both runtime trees")
	}
	local := t.TempDir()
	root := filepath.Join(local, "Programs", "Hwigoat Rust", "cef-engines")
	base := filepath.Join(root, "1.3.0")
	if err := os.MkdirAll(root, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.CopyFS(base, os.DirFS(old)); err != nil {
		t.Fatal(err)
	}
	prof := filepath.Join(local, "HwigoatRust-Cef")
	if err := os.MkdirAll(prof, 0o700); err != nil {
		t.Fatal(err)
	}
	prefs := filepath.Join(prof, "browser.json")
	if err := os.WriteFile(prefs, []byte(`{"auto_update":true,"bookmarks":[{"title":"Keep rehearsal bookmark","url":"https://example.org/"}]}`), 0o600); err != nil {
		t.Fatal(err)
	}
	verifyProfile := func() {
		t.Helper()
		b, e := os.ReadFile(prefs)
		if e != nil {
			t.Fatal(e)
		}
		var p struct {
			Bookmarks []struct {
				Title string
				URL   string
			}
			Auto bool `json:"auto_update"`
		}
		e = json.Unmarshal(b, &p)
		if e != nil || !p.Auto || len(p.Bookmarks) != 1 ||
			p.Bookmarks[0].Title != "Keep rehearsal bookmark" || p.Bookmarks[0].URL != "https://example.org/" {
			t.Fatal("installed CEF profile was not preserved")
		}
	}
	read := func(path string) []byte {
		b, e := os.ReadFile(filepath.Join(dist, path))
		if e != nil {
			t.Fatal(e)
		}
		return b
	}
	v, path, err := servicing.ActiveEngine(root)
	if err != nil || v != "1.3.0" {
		t.Fatal("could not resolve real baseline", err)
	}
	if err := checkShell(path, local); err != nil {
		t.Fatal("normal installed baseline did not start", err)
	}
	verifyProfile()

	key, err := base64.StdEncoding.Strict().DecodeString(os.Getenv("REAL_CEF_TEST_PUBLIC_KEY"))
	if err != nil || len(key) != ed25519.PublicKeySize {
		t.Fatal("missing disposable signing key")
	}
	raw, sig := read("cef-installed-update.json"), read("cef-installed-update.sig")
	a, err := servicing.Verify(raw, sig, key, v)
	if err != nil || a.Manifest().Version != "1.3.1" {
		t.Fatal("real successor not verified", err)
	}
	archive, err := os.Open(filepath.Join(dist, a.Manifest().Archive))
	if err != nil {
		t.Fatal(err)
	}
	s, err := servicing.Stage(t.TempDir(), a, archive)
	if e := errors.Join(err, archive.Close()); e != nil {
		t.Fatal(e)
	}
	defer s.Discard()
	g, err := servicing.AcquireInstall(root)
	if err != nil {
		t.Fatal(err)
	}
	defer g.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
	defer cancel()
	if err := g.Activate(ctx, s, func(context.Context, string) ([]byte, []byte, bool, error) {
		return raw, sig, true, nil
	}, key, func(_ context.Context, path string) error {
		return checkIsolatedShell(path)
	}); err != nil {
		t.Fatal("real isolated CEF update activation failed", err)
	}
	if err := g.Close(); err != nil {
		t.Fatal(err)
	}
	v, path, err = servicing.ActiveEngine(root)
	if err != nil || v != "1.3.1" {
		t.Fatal("could not resolve real successor", err)
	}
	if err := checkShell(path, local); err != nil {
		t.Fatal("normal installed successor did not start", err)
	}
	verifyProfile()
	if _, err := os.Stat(filepath.Join(base, "HwigoatRustCef.exe")); err != nil {
		t.Fatal("old runtime no longer present", err)
	}
}
