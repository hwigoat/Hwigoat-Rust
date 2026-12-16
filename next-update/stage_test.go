package nextupdate

import (
	"bytes"
	"crypto/sha256"
	"errors"
	"os"
	"path/filepath"
	"testing"
)

func stageFixture(t *testing.T) (Accepted, []byte) {
	t.Helper()
	archive := pack(t, executable, 0644, false)
	m := fixture(archive, "1.3.1d")
	raw, sig := sign(m, domain)
	a, err := Verify("1.3.1d", "1.3.1c", raw, sig, pinned)
	if err != nil {
		t.Fatal(err)
	}
	return a, archive
}

func TestStageDoesNotTouchActiveInstall(t *testing.T) {
	root := t.TempDir()
	active := filepath.Join(root, executable)
	before := []byte("MZ-running-1.3.1c")
	if err := os.WriteFile(active, before, 0600); err != nil {
		t.Fatal(err)
	}
	running, err := os.Open(active)
	if err != nil {
		t.Fatal(err)
	}
	defer running.Close()

	a, data := stageFixture(t)
	for i := 0; i < 2; i++ {
		s, err := a.stageIn(root, bytes.NewReader(data))
		if err != nil {
			t.Fatal(err)
		}
		defer s.Discard()
		if s.Version() != "1.3.1d" || !s.Required() || s.Path() == active || filepath.Base(s.Path()) != "payload.bin" {
			t.Fatalf("invalid verified-stage status: %v", s)
		}
		if got, err := os.ReadFile(s.Path()); err != nil || string(got) != "MZ-test-only" {
			t.Fatalf("wrong staged bytes: %q %v", got, err)
		}
		if got, err := os.ReadFile(active); err != nil || !bytes.Equal(before, got) {
			t.Fatalf("version 1.3.1c changed: %q %v", got, err)
		}
	}
	files, err := os.ReadDir(root)
	if err != nil || len(files) != 3 {
		t.Fatalf("expected one active file plus two separate stages: %v %v", files, err)
	}
}

func TestBadPackageLeavesNothingAndDiscardCleans(t *testing.T) {
	root := t.TempDir()
	a, data := stageFixture(t)
	edited := bytes.Clone(data)
	edited[2] ^= 0xff
	badZip := pack(t, "../"+executable, 0644, false)
	raw, sig := sign(fixture(badZip, "1.3.1d"), domain)
	forged, err := Verify("1.3.1d", "1.3.1c", raw, sig, pinned)
	if err != nil {
		t.Fatal(err)
	}
	for _, input := range []struct {
		plan Accepted
		data []byte
	}{{a, edited}, {a, data[:len(data)-1]}, {forged, badZip}, {Accepted{}, data}} {
		s, err := input.plan.stageIn(root, bytes.NewReader(input.data))
		if err == nil || s.Path() != "" || s.Version() != "" || s.Required() {
			t.Fatal("bad package returned a staging receipt")
		}
		if files, err := os.ReadDir(root); err != nil || len(files) != 0 {
			t.Fatalf("failed stage left residue: %v %v", files, err)
		}
	}
	s, err := a.stageIn(root, bytes.NewReader(data))
	if err != nil {
		t.Fatal(err)
	}
	if err := s.Discard(); err != nil {
		t.Fatal(err)
	}
	if err := s.Discard(); err != nil {
		t.Fatal("discard should be idempotent:", err)
	}
	if _, err := os.Lstat(s.Path()); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("staged file still exists: %v", err)
	}
	if files, err := os.ReadDir(root); err != nil || len(files) != 0 {
		t.Fatalf("cleanup left residue: %v %v", files, err)
	}
}

func TestDiscardRejectsReplacedStagingDirectory(t *testing.T) {
	root := t.TempDir()
	a, data := stageFixture(t)
	s, err := a.stageIn(root, bytes.NewReader(data))
	if err != nil {
		t.Fatal(err)
	}
	oldDir := s.dir + ".old"
	if err := os.Rename(s.dir, oldDir); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(s.dir, 0700); err != nil {
		t.Fatal(err)
	}
	sentinel := []byte("unrelated data")
	if err := os.WriteFile(s.Path(), sentinel, 0600); err != nil {
		t.Fatal(err)
	}
	if err := s.Discard(); err == nil {
		t.Fatal("discard accepted a replaced directory")
	}
	if got, err := os.ReadFile(s.Path()); err != nil || !bytes.Equal(got, sentinel) {
		t.Fatalf("discard overwrote unrelated bytes: %q %v", got, err)
	}
}

func TestReopenChecksStageDigest(t *testing.T) {
	path := filepath.Join(t.TempDir(), stagedFilename)
	good, bad := []byte("MZ-good"), []byte("MZ-badd")
	if err := os.WriteFile(path, bad, 0600); err != nil {
		t.Fatal(err)
	}
	if err := verifyStagedFile(path, int64(len(good)), sha256.Sum256(good)); err == nil {
		t.Fatal("reopened staged file accepted changed bytes")
	}
}
