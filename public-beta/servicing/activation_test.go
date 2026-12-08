package servicing

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"os"
	"path/filepath"
	"testing"
)

func TestActivateKeepsOldEngineUntilCommitAndPreservesProfile(t *testing.T) {
	for _, pair := range [][2]string{{"1.3.0", "1.3.1"}, {"261208_1.3.0", "261208_1.3.0b"}} {
		t.Run(pair[1], func(t *testing.T) { testActivateKeepsOldEngineUntilCommitAndPreservesProfile(t, pair[0], pair[1]) })
	}
}
func testActivateKeepsOldEngineUntilCommitAndPreservesProfile(t *testing.T, baseline, next string) {
	ctx := context.Background()
	base := t.TempDir()
	root := filepath.Join(base, "cef-engines")
	oldDir := filepath.Join(root, baseline)
	if err := os.MkdirAll(oldDir, 0o700); err != nil {
		t.Fatal(err)
	}
	oldPath := filepath.Join(oldDir, runtimeExe)
	profile := filepath.Join(base, "profile.json")
	for _, p := range []string{oldPath, profile} {
		if err := os.WriteFile(p, []byte("keep"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	g, err := AcquireInstallFrom(root, baseline)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = g.Close() })
	if other, err := AcquireInstallFrom(root, baseline); err == nil {
		_ = other.Close()
		t.Fatal("concurrent activation gate acquired")
	}
	m, key, priv, _ := testEnvelope(t)
	m.Version, m.Archive = next, successorArchive(next)
	data := runtimeFixture(t, runtimeBase())
	digest := sha256.Sum256(data)
	m.Size, m.SHA256 = int64(len(data)), hex.EncodeToString(digest[:])
	raw := wire(m)
	sig := sign(priv, raw, domain)
	a, err := Verify(raw, sig, key, baseline)
	if err != nil {
		t.Fatal(err)
	}
	s, err := Stage(t.TempDir(), a, bytes.NewReader(data))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = s.Discard() })
	newDir := filepath.Join(root, m.Version)
	modes := []string{"broken-stage", "broken-installed", "mutated", "withdrawn-after-probe", "offline-after-probe", "marker-write-failure", "success"}
	for _, mode := range modes {
		t.Run(mode, func(t *testing.T) {
			checks := 0
			probes := 0
			lookup := func(_ context.Context, v string) ([]byte, []byte, bool, error) {
				if v != m.Version {
					t.Fatalf("wrong lookup version %s", v)
				}
				checks++
				if checks == 2 {
					switch mode {
					case "withdrawn-after-probe":
						return nil, nil, false, nil
					case "offline-after-probe":
						return nil, nil, false, errors.New("fixture network failure")
					case "marker-write-failure":
						if err := os.Mkdir(filepath.Join(root, activationFile), 0o700); err != nil {
							t.Fatal(err)
						}
					}
				}
				return raw, sig, true, nil
			}
			probe := func(_ context.Context, path string) error {
				probes++
				v, p, err := ActiveEngineFrom(root, baseline)
				if err != nil || v != baseline || p != oldPath {
					t.Fatalf("active engine changed too early: %s %s %v", v, p, err)
				}
				if path == oldPath {
					t.Fatal("probe launched the old engine")
				}
				b, err := os.ReadFile(path)
				if err != nil || len(b) == 0 {
					t.Fatal("missing probe fixture")
				}
				if mode == "broken-stage" || (mode == "broken-installed" && probes == 2) {
					return errors.New("fixture readiness failure")
				}
				if mode == "mutated" && probes == 2 {
					b[0] ^= 1
					return os.WriteFile(path, b, 0o600)
				}
				return nil
			}
			err := g.Activate(ctx, s, lookup, key, probe)
			if mode == "marker-write-failure" {
				if e := os.Remove(filepath.Join(root, activationFile)); e != nil {
					t.Fatal(e)
				}
			}
			if mode == "success" {
				if err != nil || checks != 2 || probes != 2 {
					t.Fatalf("success did not reach commit: %v / %d / %d", err, checks, probes)
				}
				v, p, e := ActiveEngineFrom(root, baseline)
				if e != nil || v != m.Version || p != filepath.Join(newDir, runtimeExe) {
					t.Fatalf("wrong activated version: %s %s %v", v, p, e)
				}
			} else {
				if err == nil {
					t.Fatal("accepted failed activation")
				}
				v, p, e := ActiveEngineFrom(root, baseline)
				if e != nil || v != baseline || p != oldPath {
					t.Fatalf("old launch lost: %s %s %v", v, p, e)
				}
				if _, e = os.Lstat(newDir); !os.IsNotExist(e) {
					t.Fatalf("failed candidate directory retained: %v", e)
				}
			}
			for _, p := range []string{oldPath, profile} {
				b, e := os.ReadFile(p)
				if e != nil || string(b) != "keep" {
					t.Fatal("prior engine or profile changed")
				}
			}
		})
	}
	if err := g.Activate(ctx, s, func(context.Context, string) ([]byte, []byte, bool, error) { return raw, sig, true, nil }, key, func(context.Context, string) error { t.Fatal("same version probed"); return nil }); err == nil {
		t.Fatal("same-version activation accepted")
	}
	if err := g.Close(); err != nil {
		t.Fatal(err)
	}
	g, err = AcquireInstallFrom(root, baseline)
	if err != nil {
		t.Fatal(err)
	}
	defer g.Close()
	if v, _, err := ActiveEngineFrom(root, baseline); v != m.Version || err != nil {
		t.Fatalf("not durable after releasing the gate: %s %v", v, err)
	}
}

func TestActiveEngineRejectsInvalidPointerInsteadOfLaunchingOldRuntime(t *testing.T) {
	root := t.TempDir()
	for _, data := range []string{"1.2.4\n", "1.3.0\n", "1.03.1\n", "../1.3.1\n", "1.3.1"} {
		if err := os.WriteFile(filepath.Join(root, activationFile), []byte(data), 0o600); err != nil {
			t.Fatal(err)
		}
		if _, _, err := ActiveEngine(root); err == nil {
			t.Fatalf("invalid pointer accepted: %q", data)
		}
	}
}
