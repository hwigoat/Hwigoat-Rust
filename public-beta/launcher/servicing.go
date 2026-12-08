package main

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"syscall"
	"time"

	"../servicing"
)

// Exact same public trust root as the stock bridge. Unsigned CI/test launchers
// intentionally leave it empty: they must not download or activate updates.
var installedUpdatePublicKey string

type updateFeed interface {
	Discover(context.Context, ed25519.PublicKey, string) (servicing.Accepted, bool, error)
	Download(context.Context, servicing.Accepted, string) (*servicing.Staged, error)
	Lookup(context.Context, string) ([]byte, []byte, bool, error)
}

func keyForInstalledUpdates() ed25519.PublicKey {
	raw, err := base64.StdEncoding.Strict().DecodeString(installedUpdatePublicKey)
	if err != nil || len(raw) != ed25519.PublicKeySize ||
		base64.StdEncoding.EncodeToString(raw) != installedUpdatePublicKey {
		return nil
	}
	return ed25519.PublicKey(raw)
}

func installedOptIn(local string) bool {
	const preferenceLimit = 8 << 20
	reparse := func(f os.FileInfo) bool {
		attr, ok := f.Sys().(*syscall.Win32FileAttributeData)
		return !ok || attr.FileAttributes&syscall.FILE_ATTRIBUTE_REPARSE_POINT != 0
	}
	dir := filepath.Join(local, "HwigoatRust-Cef")
	root, e := os.Lstat(dir)
	if e != nil || !root.IsDir() || reparse(root) {
		return false
	}
	path := filepath.Join(dir, "browser.json")
	info, e := os.Lstat(path)
	if e != nil || !info.Mode().IsRegular() || reparse(info) || info.Size() > preferenceLimit {
		return false
	}
	f, e := os.Open(path)
	if e != nil {
		return false
	}
	defer f.Close()
	now, e := f.Stat()
	if e != nil || !os.SameFile(info, now) || reparse(now) {
		return false
	}
	raw, e := io.ReadAll(io.LimitReader(f, preferenceLimit+1))
	if e != nil || len(raw) > preferenceLimit {
		return false
	}
	// Read only the explicit boolean; never consult the legacy raw profile
	// once the CEF updater is in charge. Missing, invalid and false opt out.
	d := json.NewDecoder(bytes.NewReader(raw))
	start, e := d.Token()
	if e != nil || start != json.Delim('{') {
		return false
	}
	seen, value := false, false
	for d.More() {
		k, e := d.Token()
		if e != nil {
			return false
		}
		var field json.RawMessage
		if d.Decode(&field) != nil {
			return false
		}
		if k == "auto_update" {
			if seen || (string(field) != "true" && string(field) != "false") {
				return false
			}
			seen, value = true, string(field) == "true"
		}
	}
	if _, e = d.Token(); e != nil {
		return false
	}
	var trailing json.RawMessage
	return seen && value && d.Decode(&trailing) == io.EOF
}

func runInstalled(root string, args []string) error {
	var key = keyForInstalledUpdates()
	return runWithServicing(root, os.Getenv("LOCALAPPDATA"), args, servicing.NewFeed(), key,
		func(ctx context.Context, path string) error {
			if err := ctx.Err(); err != nil {
				return err
			}
			return checkIsolatedShell(path)
		}, nil)
}

// readyPackage hands ownership of a fully verified package to the launcher.
// Unlike a rendezvous channel, readiness cannot be lost if the child exits
// after publication but before its updater goroutine returns.
type readyPackage struct {
	mu      sync.Mutex
	stopped bool
	value   *servicing.Staged
}

func (r *readyPackage) publish(s *servicing.Staged) bool {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.stopped {
		return false
	}
	r.value = s
	return true
}

func (r *readyPackage) take() *servicing.Staged {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.stopped = true
	s := r.value
	r.value = nil
	return s
}

// Observe only codes in product telemetry; the local test callback also
// receives the underlying error for diagnosing disposable fixtures.
type updateObserver func(stage string, detail error)

func (o updateObserver) emit(stage string, detail error) {
	if o != nil {
		o(stage, detail)
	}
}

func runWithServicing(root, local string, args []string, feed updateFeed, key ed25519.PublicKey,
	probe func(context.Context, string) error, observe updateObserver) error {
	run, err := servicing.AcquireLaunch(root)
	if err != nil {
		return fmt.Errorf("브라우저 엔진을 사용할 수 없습니다. 업데이트가 진행 중이면 잠시 후 다시 실행해 주세요. (%w)", err)
	}
	defer run.Close()
	current, engine, err := servicing.ActiveEngineFrom(root, bootstrapDeploymentID)
	if err != nil {
		return fmt.Errorf("CEF 엔진 파일이 없거나 손상되었습니다. 브라우저 프로필을 삭제하지 마세요. (%w)", err)
	}
	cmd := exec.Command(engine, args...)
	cmd.Dir = filepath.Dir(engine)
	if err = cmd.Start(); err != nil {
		return err
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	var staged readyPackage
	if feed != nil && len(key) == ed25519.PublicKeySize {
		go prepareDuringSession(ctx, feed, key, current, root, local, &staged, observe)
	}
	// Normal browser close has passed the Rust checked session commit.
	// A crash never applies a package. Cancel unfinished transfers without
	// making the browser wait for an online response.
	err = cmd.Wait()
	candidate := staged.take()
	cancel()
	if candidate != nil {
		defer candidate.Discard()
	}
	if closeErr := run.Close(); closeErr != nil {
		return errors.Join(err, closeErr)
	}
	if err != nil {
		return fmt.Errorf("CEF browser exited: %w", err)
	}
	if candidate == nil {
		observe.emit("not-ready", nil)
		return nil
	}
	if !installedOptIn(local) {
		observe.emit("disabled-at-exit", nil)
		return nil
	}
	install, err := servicing.AcquireInstallFrom(root, bootstrapDeploymentID)
	if err != nil {
		observe.emit("activation-busy", err)
		return nil
	}
	defer install.Close()
	if v, _, err := servicing.ActiveEngineFrom(root, bootstrapDeploymentID); err != nil || v != current {
		observe.emit("active-changed", err)
		return nil
	}
	applyCtx, stop := context.WithTimeout(context.Background(), 2*time.Minute)
	defer stop()
	if err := install.Activate(applyCtx, candidate, feed.Lookup, key, probe); err != nil {
		observe.emit("activation-failed", err)
	} else {
		observe.emit("activated", nil)
	}
	return nil
}

func waitForInstalledPreference(ctx context.Context, local string) bool {
	bounded, cancel := context.WithTimeout(ctx, 8*time.Second)
	defer cancel()
	tick := time.NewTicker(100 * time.Millisecond)
	defer tick.Stop()
	pref := filepath.Join(local, "HwigoatRust-Cef", "browser.json")
	for {
		if bounded.Err() != nil {
			return false
		}
		// An existing opt-out or invalid file is authoritative; only a
		// missing file may be a first-run legacy import still in progress.
		_, err := os.Lstat(pref)
		if !errors.Is(err, os.ErrNotExist) {
			return err == nil && installedOptIn(local)
		}
		select {
		case <-bounded.Done():
			return false
		case <-tick.C:
		}
	}
}

func prepareDuringSession(ctx context.Context, feed updateFeed, key ed25519.PublicKey, current, root, local string, out *readyPackage, observe updateObserver) {
	if !waitForInstalledPreference(ctx, local) {
		return
	}
	a, ok, err := feed.Discover(ctx, key, current)
	if err != nil {
		observe.emit("discovery-failed", err)
		return
	}
	if !ok {
		return
	}
	s, err := feed.Download(ctx, a, root)
	if err != nil {
		observe.emit("download-failed", err)
		return
	}
	if !out.publish(s) {
		_ = s.Discard()
		return
	}
	observe.emit("ready", nil)
}
