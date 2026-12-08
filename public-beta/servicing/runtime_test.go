package servicing

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"os"
	"path/filepath"
	"testing"
)

type zipEntry struct {
	name string
	mode os.FileMode
}

func runtimeFixture(t *testing.T, entries []zipEntry) []byte {
	t.Helper()
	var buf bytes.Buffer
	z := zip.NewWriter(&buf)
	for _, e := range entries {
		header := &zip.FileHeader{Name: e.name, Method: zip.Store}
		header.SetMode(e.mode)
		f, err := z.CreateHeader(header)
		if err != nil {
			t.Fatal(err)
		}
		if !e.mode.IsDir() {
			if _, err := f.Write([]byte("fixture only: " + e.name)); err != nil {
				t.Fatal(err)
			}
		}
	}
	if err := z.Close(); err != nil {
		t.Fatal(err)
	}
	return buf.Bytes()
}

func runtimeBase() []zipEntry {
	entries := []zipEntry{{"locales/", os.ModeDir | 0o700}}
	for _, name := range requiredRuntime {
		entries = append(entries, zipEntry{name, 0o600})
	}
	return entries
}

func exerciseRuntime(t *testing.T, entries []zipEntry, root string, use func(Accepted, RuntimeTree) error) error {
	t.Helper()
	m, key, private, _ := testEnvelope(t)
	data := runtimeFixture(t, entries)
	digest := sha256.Sum256(data)
	m.SHA256, m.Size = hex.EncodeToString(digest[:]), int64(len(data))
	raw := wire(m)
	sig := sign(private, raw, domain)
	a, err := Verify(raw, sig, key, "1.3.0")
	if err != nil {
		t.Fatal(err)
	}
	cache := t.TempDir()
	s, err := Stage(cache, a, bytes.NewReader(data))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = s.Discard() })
	return s.WithRuntimeTree(context.Background(), root, func(context.Context, string) ([]byte, []byte, bool, error) {
		return raw, sig, true, nil
	}, key, "1.3.0", use)
}

func TestRuntimeTreeRechecksBytesAndCleansTemporaryTree(t *testing.T) {
	root := t.TempDir()
	prior := filepath.Join(root, "existing-profile.json")
	if err := os.WriteFile(prior, []byte("untouched"), 0o600); err != nil {
		t.Fatal(err)
	}
	forced := errors.New("forced failure after staging")
	reached := false
	err := exerciseRuntime(t, append(runtimeBase(), zipEntry{"locales/ko.pak", 0o600}, zipEntry{"locales/af_FEMININE.pak", 0o600}, zipEntry{"locales/pt-BR_MASCULINE.pak", 0o600}, zipEntry{"locales/zh-CN_NEUTER.pak", 0o600}), root,
		func(_ Accepted, tree RuntimeTree) error {
			reached = true
			if err := tree.Verify(); err != nil {
				t.Fatal(err)
			}
			extra := filepath.Join(tree.Dir(), "extra.dll")
			if err := os.WriteFile(extra, []byte("unexpected"), 0o600); err != nil {
				t.Fatal(err)
			}
			if err := tree.Verify(); err == nil {
				t.Fatal("verification accepted extra file")
			}
			if err := os.Remove(extra); err != nil {
				t.Fatal(err)
			}
			target := filepath.Join(tree.Dir(), "HwigoatRustCef.dll")
			data, err := os.ReadFile(target)
			if err != nil {
				t.Fatal(err)
			}
			data[0] ^= 1
			if err := os.WriteFile(target, data, 0o600); err != nil {
				t.Fatal(err)
			}
			if err := tree.Verify(); err == nil {
				t.Fatal("verification accepted same-length mutation")
			}
			return forced
		})
	if !reached || !errors.Is(err, forced) {
		t.Fatalf("staging did not reach the expected point: %v", err)
	}
	entries, err := os.ReadDir(root)
	if err != nil || len(entries) != 1 || entries[0].Name() != filepath.Base(prior) {
		t.Fatalf("unexpected files after staging: %v %v", entries, err)
	}
	if original, err := os.ReadFile(prior); err != nil || string(original) != "untouched" {
		t.Fatal("staging modified an existing file")
	}
}

func TestRuntimeRejectsUnsafeOrIncompleteInventory(t *testing.T) {
	for _, e := range []zipEntry{
		{"../browser.json", 0o600},
		{"locales/en-us.pak", 0o600}, // duplicates en-US on Windows
		{"locales/CON.pak", 0o600},
		{"locales/CON_FEMININE.pak", 0o600},
		{"locales/ko_UNKNOWN.pak", 0o600},
		{"locales/ko_FEMININE_NEUTER.pak", 0o600},
		{"locales/ko.pak", os.ModeSymlink | 0o777},
		{"HwigoatRustCefUpdatePreview.exe", 0o600},
		{"libcef.dll:extra", 0o600},
	} {
		t.Run(e.name, func(t *testing.T) {
			root := t.TempDir()
			if err := exerciseRuntime(t, append(runtimeBase(), e), root,
				func(Accepted, RuntimeTree) error { t.Fatal("unsafe inventory reached consumer"); return nil }); err == nil {
				t.Fatal("unsafe archive was accepted")
			}
			if files, err := os.ReadDir(root); err != nil || len(files) != 0 {
				t.Fatal("invalid inventory produced a tree")
			}
		})
	}
	list := runtimeBase()
	root := t.TempDir()
	if err := exerciseRuntime(t, list[:len(list)-1], root,
		func(Accepted, RuntimeTree) error { t.Fatal("incomplete inventory reached consumer"); return nil }); err == nil {
		t.Fatal("archive without provenance record was accepted")
	}
}
