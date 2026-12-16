//go:build windows

package nextupdate

import (
	"bytes"
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// An explicit, no-deploy entry point. This tests actual historic WebView2
// executables with test-only release signatures and a disposable smoke profile.
func TestHistoricalWindowsBrowserReadiness(t *testing.T) {
	fixtureDir := os.Getenv("HWIGOAT_NEXT_ACTIVATION_FIXTURES")
	if fixtureDir == "" {
		t.Skip("requires the two hash-pinned public Windows fixture packages")
	}
	run := func(tag, sha string) updateFixture {
		z, err := os.ReadFile(filepath.Join(fixtureDir, archiveName(tag)))
		if err != nil || fmt.Sprintf("%x", sha256.Sum256(z)) != sha {
			t.Fatalf("unexpected historical archive %s: %v", tag, err)
		}
		raw, sig := sign(fixture(z, tag), domain)
		a, err := Verify(tag, "1.3.1", raw, sig, pinned)
		if err != nil {
			t.Fatal(err)
		}
		s, err := a.stageIn(t.TempDir(), bytes.NewReader(z))
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func(){ _ = s.Discard() })
		return updateFixture{s, z, raw, sig}
	}
	b := run("1.3.1b", "a2e0e2d098988733e5e42c40a4a1d03b79fe6d5d11f7f79123b9f9f0b425395a")
	c := run("1.3.1c", "91f1d3b6abdccf547ae8ea722d735501d7af92c77b4698b75c3826a4666cf493")
	i, err := NewInstaller(t.TempDir(), pinned)
	if err != nil {
		t.Fatal(err)
	}
	probe := func(ctx context.Context, tag, exe string) error {
		temp := t.TempDir()
		userCache := filepath.Join(temp, "localappdata")
		if err := os.Mkdir(userCache, 0700); err != nil {
			return err
		}
		mark := filepath.Join(temp, "ready.txt")
		ctx, cancel := context.WithTimeout(ctx, 95*time.Second)
		defer cancel()
		cmd := exec.CommandContext(ctx, exe)
		cmd.Dir = temp
		for _, entry := range os.Environ() {
			k, _, _ := strings.Cut(entry, "=")
			k = strings.ToUpper(k)
			if k != "LOCALAPPDATA" && !strings.HasPrefix(k, "HWIGOAT_") {
				cmd.Env = append(cmd.Env, entry)
			}
		}
		cmd.Env = append(cmd.Env, "LOCALAPPDATA="+userCache, "HWIGOAT_SMOKE_FILE="+mark)
		if err := cmd.Run(); err != nil {
			return fmt.Errorf("isolated WebView2 UI/DOM smoke process: %w", err)
		}
		actual, err := os.ReadFile(mark)
		if err != nil {
			return err
		}
		internal := "1.3.1-"+strings.TrimPrefix(tag, "1.3.1")
		if string(actual) != "UI IPC and content DOM verified\nversion="+internal+"\n" {
			return errors.New("historical browser did not report the exact expected readiness marker")
		}
		t.Logf("isolated WebView2 confirmed %s and exited normally", tag)
		return nil
	}
	ctx := context.Background()
	if err := i.InstallFirst(ctx, b.s, bytes.NewReader(b.data), b.lookup, probe); err != nil {
		t.Fatal(err)
	}
	before := mustActive(t, i, "1.3.1b")
	if err := i.ApplyAfterClose(ctx, c.s, bytes.NewReader(c.data), c.lookup, probe); err == nil {
		t.Fatal("version switched while the first launch lease remained")
	}
	_ = before.Close()
	if err := i.ApplyAfterClose(ctx, c.s, bytes.NewReader(c.data), c.lookup, probe); err != nil {
		t.Fatal(err)
	}
	after := mustActive(t, i, "1.3.1c")
	if after.Path() == before.Path() {
		t.Fatal("historical browser was installed in-place")
	}
	_ = after.Close()
	if err := i.RecoverPrevious(ctx, "1.3.1b", probe); err != nil {
		t.Fatal(err)
	}
	_ = mustActive(t, i, "1.3.1b").Close()
	state, err := i.state()
	if err != nil || state.Floor != "1.3.1c" {
		t.Fatalf("explicit recovery lowered high-water: %+v %v", state, err)
	}
}
