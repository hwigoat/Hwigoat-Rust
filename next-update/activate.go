package nextupdate

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"sync"
)

const (
	activeLedger = "next-active-v1.json"
	slotArchive = "verified.zip"
	activationLock = ".next-servicing-lock"
	ledgerMax = 4096
)

// Installer is an isolated transaction layer, not a transport or a launcher.
// Only the trusted installed helper should supply a root it owns and an
// immutable publisher key embedded at build time.
type Installer struct {
	root string
	key ed25519.PublicKey
}

func NewInstaller(root string, pinned ed25519.PublicKey) (*Installer, error) {
	if len(pinned) != ed25519.PublicKeySize {
		return nil, errors.New("missing trusted updater signing key")
	}
	if err := checkRoot(root); err != nil {
		return nil, err
	}
	return &Installer{root: root, key: bytes.Clone(pinned)}, nil
}

func checkRoot(root string) error {
	if !filepath.IsAbs(root) || filepath.Clean(root) != root {
		return errors.New("invalid private install path")
	}
	for p := root; ; p = filepath.Dir(p) {
		info, err := os.Lstat(p)
		if err != nil || !info.IsDir() || indirect(info) {
			return errors.New("install path contains an indirect or missing directory")
		}
		if p == filepath.Dir(p) {
			return nil
		}
	}
}

type slot struct {
	Version string `json:"version"`
	Dir     string `json:"dir"`
}

type ledger struct {
	Active    slot `json:"active"`
	Previous *slot `json:"previous"`
	Floor  string `json:"floor"`
}

func validSlot(s slot) bool {
	if _, ok := version(s.Version); !ok {
		return false
	}
	tail, ok := strings.CutPrefix(s.Dir, "next-slot-")
	if !ok || len(tail) == 0 || len(tail) > 20 {
		return false
	}
	for _, c := range tail {
		if c < '0' || c > '9' {
			return false
		}
	}
	return true
}

func (i *Installer) state() (ledger, error) {
	var got ledger
	raw, err := readRegular(filepath.Join(i.root, activeLedger), ledgerMax)
	if err != nil {
		return got, err
	}
	if err := json.Unmarshal(raw, &got); err != nil {
		return got, errors.New("invalid installed pointer")
	}
	canonical, err := json.Marshal(got)
	floor, valid := version(got.Floor)
	active, _ := version(got.Active.Version)
	if err != nil || !bytes.Equal(canonical, raw) || !valid || !validSlot(got.Active) || newer(active, floor) {
		return got, errors.New("invalid installed pointer or update high-water version")
	}
	if got.Previous != nil {
		previous, _ := version(got.Previous.Version)
		if !validSlot(*got.Previous) || got.Previous.Dir == got.Active.Dir ||
			got.Previous.Version == got.Active.Version || newer(previous, floor) {
			return got, errors.New("invalid retained recovery pointer")
		}
	}
	return got, nil
}

func readRegular(path string, limit int64) ([]byte, error) {
	info, err := os.Lstat(path)
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() || indirect(info) || info.Size() > limit {
		return nil, errors.New("invalid installed file")
	}
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	opened, err := f.Stat()
	if err != nil || !opened.Mode().IsRegular() || !os.SameFile(opened, info) {
		return nil, errors.New("installed file changed before opening")
	}
	b, err := io.ReadAll(io.LimitReader(f, limit+1))
	if err != nil || int64(len(b)) > limit || int64(len(b)) != opened.Size() {
		return nil, errors.New("invalid installed file length")
	}
	return b, nil
}

func writeSync(w *os.File, b []byte) error {
	n, err := w.Write(b)
	if n != len(b) && err == nil {
		err = io.ErrShortWrite
	}
	return errors.Join(err, w.Sync(), w.Close())
}

func writeExclusive(path string, b []byte, mode os.FileMode) error {
	f, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, mode)
	if err != nil {
		return err
	}
	return writeSync(f, b)
}

func (i *Installer) commit(s ledger) error {
	raw, err := json.Marshal(s)
	if err != nil {
		return err
	}
	f, err := os.CreateTemp(i.root, ".next-pointer-")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	if err := writeSync(f, raw); err != nil {
		return err
	}
	return atomicReplace(f.Name(), filepath.Join(i.root, activeLedger))
}

func (i *Installer) verifiedPath(s slot) (string, error) {
	if !validSlot(s) {
		return "", errors.New("invalid retained installation slot")
	}
	base := filepath.Join(i.root, s.Dir)
	if err := checkRoot(base); err != nil {
		return "", err
	}
	raw, err := readRegular(filepath.Join(base, manifestFile), manifestMax)
	if err != nil {
		return "", err
	}
	sig, err := readRegular(filepath.Join(base, signatureFile), int64(2*ed25519.SignatureSize))
	if err != nil {
		return "", err
	}
	a, err := verifyExact(s.Version, raw, sig, i.key)
	if err != nil {
		return "", err
	}
	z, err := readRegular(filepath.Join(base, slotArchive), a.info.Size)
	if err != nil {
		return "", err
	}
	body, err := a.ReadExecutable(bytes.NewReader(z))
	if err != nil {
		return "", err
	}
	path := filepath.Join(base, executable)
	if err := verifyStagedFile(path, int64(len(body)), sha256.Sum256(body)); err != nil {
		return "", err
	}
	return path, nil
}

// LaunchLease must outlive all real browser processes opened through it. With
// any live shared lease, the atomic active pointer cannot be changed.
type LaunchLease struct {
	file *os.File
	once sync.Once
	version string
	path string
}

func (l *LaunchLease) Version() string { return l.version }
func (l *LaunchLease) Path() string { return l.path }
func (l *LaunchLease) Close() error {
	if l == nil || l.file == nil { return nil }
	var err error
	l.once.Do(func(){ err = l.file.Close() })
	return err
}

func (i *Installer) OpenActive() (*LaunchLease, error) {
	if err := checkRoot(i.root); err != nil {
		return nil, err
	}
	lock, err := takeLock(filepath.Join(i.root, activationLock), false)
	if err != nil {
		return nil, err
	}
	state, err := i.state()
	if err == nil {
		var path string
		path, err = i.verifiedPath(state.Active)
		if err == nil {
			return &LaunchLease{file: lock, version: state.Active.Version, path: path}, nil
		}
	}
	_ = lock.Close()
	return nil, err
}

// Lookup reauthorizes the exact offer with fresh signed bytes from a trusted
// fixed transport. The transaction verifies what it gets; the callback cannot
// authorize an unsigned update. Probe must open a disposable profile, wait for
// validated readiness, cleanly close it and return synchronously. It never
// receives or changes the normal profile path from this package.
type Lookup func(context.Context, string) (raw, signature []byte, err error)
type Probe func(context.Context, string, string) error

// InstallFirst is for a bootstrap installer with no committed Next slot. It
// cannot reset an installed high-water receipt or take over an existing install.
func (i *Installer) InstallFirst(ctx context.Context, s Staged, archive io.Reader, lookup Lookup, probe Probe) error {
	return i.apply(ctx, true, s, archive, lookup, probe, nil)
}

func (i *Installer) ApplyAfterClose(ctx context.Context, s Staged, archive io.Reader, lookup Lookup, probe Probe) error {
	return i.apply(ctx, false, s, archive, lookup, probe, nil)
}

func (i *Installer) apply(ctx context.Context, first bool, s Staged, archive io.Reader, lookup Lookup, probe Probe, beforeCommit func() (func(), error)) (problem error) {
	if ctx == nil || !s.verified.verified || archive == nil || lookup == nil || probe == nil {
		return errors.New("missing staged update, fresh authorization or readiness probe")
	}
	if err := checkRoot(i.root); err != nil {
		return err
	}
	lock, err := takeLock(filepath.Join(i.root, activationLock), true)
	if err != nil {
		return fmt.Errorf("activation needs the last browser window to close: %w", err)
	}
	defer lock.Close()
	current, err := i.state()
	if first {
		if !errors.Is(err, os.ErrNotExist) {
			return errors.New("bootstrap requires an uninitialized installation")
		}
		items, err := os.ReadDir(i.root)
		if err != nil {
			return err
		}
		for _, item := range items {
			if strings.HasPrefix(item.Name(), "next-slot-") {
				return errors.New("retained slot without pointer requires repair, not bootstrap")
			}
		}
		current.Floor = "1.3.1"
	} else if err != nil {
		return err
	} else if _, err := i.verifiedPath(current.Active); err != nil {
		return fmt.Errorf("current installation did not verify: %w", err)
	}
	if err := ctx.Err(); err != nil {
		return err
	}
	tag := s.Version()
	raw, sig, err := lookup(ctx, tag)
	if err != nil {
		return err
	}
	a, err := Verify(tag, current.Floor, raw, sig, i.key)
	if err != nil {
		return err
	}
	if a.info != s.verified.info {
		return errors.New("fresh offer differs from verified staging receipt")
	}
	z, err := io.ReadAll(io.LimitReader(archive, a.info.Size+1))
	if err != nil {
		return err
	}
	body, err := a.ReadExecutable(bytes.NewReader(z))
	if err != nil {
		return err
	}
	stagedDir, err := os.Lstat(s.dir)
	if err != nil || !stagedDir.IsDir() || indirect(stagedDir) || !os.SameFile(s.identity, stagedDir) {
		return errors.New("staged directory changed")
	}
	if err := verifyStagedFile(s.Path(), int64(len(body)), sha256.Sum256(body)); err != nil {
		return err
	}
	candidate, err := os.MkdirTemp(i.root, "next-slot-")
	if err != nil {
		return err
	}
	committed := false
	defer func(){
		if !committed {
			for _, name := range []string{slotArchive, manifestFile, signatureFile, executable, ""} {
				if err := os.Remove(filepath.Join(candidate, name)); err != nil && !errors.Is(err, os.ErrNotExist) {
					problem = errors.Join(problem, err)
				}
			}
		}
	}()
	for _, f := range []struct{name string; bytes []byte; mode os.FileMode}{
		{slotArchive,z,0600}, {manifestFile,raw,0600}, {signatureFile,sig,0600}, {executable,body,0700},
	} {
		if err := writeExclusive(filepath.Join(candidate, f.name), f.bytes, f.mode); err != nil {
			return err
		}
	}
	next := slot{tag, filepath.Base(candidate)}
	if err := i.ready(ctx, next, probe); err != nil {
		return err
	}
	live, liveSig, err := lookup(ctx, tag)
	if err != nil {
		return err
	}
	recheck, err := Verify(tag, current.Floor, live, liveSig, i.key)
	if err != nil || recheck.info != a.info {
		return errors.New("update changed or was withdrawn before commit")
	}
	if _, err := i.verifiedPath(next); err != nil {
		return err
	}
	if err := ctx.Err(); err != nil {
		return err
	}
	updated := ledger{Active: next, Floor: tag}
	if !first {
		updated.Previous = &current.Active
	}
	if err := i.requireUnchanged(current, first); err != nil {
		return err
	}
	if beforeCommit != nil {
		release, err := beforeCommit()
		if err != nil { return err }
		defer release()
		if err := ctx.Err(); err != nil { return err }
	}
	if err := i.commit(updated); err != nil {
		return err
	}
	committed = true
	return nil
}

func (i *Installer) ready(ctx context.Context, s slot, probe Probe) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	path, err := i.verifiedPath(s)
	if err != nil {
		return err
	}
	if err := probe(ctx, s.Version, path); err != nil {
		return fmt.Errorf("candidate did not become ready: %w", err)
	}
	if err := ctx.Err(); err != nil {
		return err
	}
	_, err = i.verifiedPath(s)
	return err
}

// RecoverPrevious is a distinct explicit action for a local trusted UI. The
// UI must request exactly the retained version; automatic code never calls it.
// A retained signed receipt may authorize an exact official re-download after
// payload cleanup. Local existing payloads are rechecked; the high-water never drops.
func (i *Installer) RecoverPrevious(ctx context.Context, requested string, probe Probe) error {
    return i.recoverPrevious(ctx,requested,probe,i.OfficialFeed)
}

func (i *Installer) recoverPrevious(ctx context.Context, requested string, probe Probe, makeFeed func()(*OfficialFeed,error)) error {
	if ctx == nil || probe == nil || requested == "" {
		return errors.New("explicit retained version and readiness probe required")
	}
	if err := checkRoot(i.root); err != nil {
		return err
	}
	lock, err := takeLock(filepath.Join(i.root, activationLock), true)
	if err != nil {
		return fmt.Errorf("recovery needs the last browser window to close: %w", err)
	}
	defer lock.Close()
	s, err := i.state()
	if err != nil {
		return err
	}
	if s.Previous == nil || s.Previous.Version != requested {
		return errors.New("requested recovery version is not the verified previous installation")
	}
    if _,err:=i.verifiedPath(s.Active);err!=nil{return err}
    a,raw,sig,online,err:=i.recoveryReceipt(*s.Previous)
    if err!=nil{return err}
    if online{
        // Only missing managed payloads opt into reinstallation. A tampered
        // present package is never converted into a trusted recovery target.
        f,err:=makeFeed()
        if err!=nil{return err}
        if f==nil || !bytes.Equal(f.pinned,i.key){return errors.New("recovery feed trust mismatch")}
        z,err:=f.downloadRecovery(ctx,a,raw,sig)
        if err!=nil{return err}
        return i.restoreDownloaded(ctx,s,a,raw,sig,z,probe,func()error{return f.matchRecoveryReceipt(ctx,a,raw,sig)})
    }
	if err := i.ready(ctx, *s.Previous, probe); err != nil {
		return err
	}
	if err := i.requireUnchanged(s, false); err != nil {
		return err
	}
	return i.commit(ledger{Active: *s.Previous, Previous: &s.Active, Floor: s.Floor})
}

func (i *Installer) requireUnchanged(before ledger, first bool) error {
	now, err := i.state()
	if first && errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if first || err != nil || now.Floor != before.Floor || now.Active != before.Active ||
		(now.Previous == nil) != (before.Previous == nil) ||
		(now.Previous != nil && *now.Previous != *before.Previous) {
		return errors.New("installed pointer changed during readiness verification")
	}
	return nil
}

