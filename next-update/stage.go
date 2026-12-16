package nextupdate

import (
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
)

const stagedFilename = "payload.bin"

// Staged describes a verified payload in a disposable directory, not an
// installation. Its zero value is inert. This package never launches it.
type Staged struct {
	verified Accepted
	dir      string
	identity os.FileInfo
}

// Version and Required are set only on a successfully rechecked staged file.
func (s Staged) Version() string { return s.verified.Version() }
func (s Staged) Required() bool  { return s.verified.Required() }
func (s Staged) Path() string {
	if s.dir == "" {
		return ""
	}
	return filepath.Join(s.dir, stagedFilename)
}

// Stage uses the current user's OS cache root (%LOCALAPPDATA% on Windows,
// where a newly created directory inherits the user's ACL). No application,
// install, stable feed, or caller-supplied destination path is accessed.
func (a Accepted) Stage(r io.Reader) (Staged, error) {
	root, err := os.UserCacheDir()
	if err != nil {
		return Staged{}, fmt.Errorf("locate private staging root: %w", err)
	}
	return a.stageIn(root, r)
}

func (a Accepted) stageIn(root string, r io.Reader) (staged Staged, problem error) {
	// Reject the entire package before making any disk change.
	body, err := a.ReadExecutable(r)
	if err != nil {
		return Staged{}, err
	}
	info, err := os.Lstat(root)
	if err != nil || !filepath.IsAbs(root) || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 {
		return Staged{}, errors.New("staging root must be an existing trusted directory")
	}
	dir, err := os.MkdirTemp(root, "hwigoat-next-stage-")
	if err != nil {
		return Staged{}, fmt.Errorf("create disposable staging directory: %w", err)
	}
	// On Windows Lstat may resolve an identity lazily by path. Capture it
	// from a directory handle before any payload writes.
	identity, err := directoryIdentity(dir)
	if err != nil {
		return Staged{}, errors.Join(err, os.Remove(dir))
	}
	entry := Staged{dir: dir, identity: identity}
	path := entry.Path()
	defer func() {
		if problem != nil {
			problem = errors.Join(problem, entry.Discard())
		}
	}()
	exe, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return Staged{}, fmt.Errorf("create disposable payload: %w", err)
	}
	n, writeErr := exe.Write(body)
	syncErr := exe.Sync()
	closeErr := exe.Close()
	if n != len(body) && writeErr == nil {
		writeErr = io.ErrShortWrite
	}
	if err := errors.Join(writeErr, syncErr, closeErr); err != nil {
		return Staged{}, fmt.Errorf("write disposable payload: %w", err)
	}
	if err := verifyStagedFile(path, int64(len(body)), sha256.Sum256(body)); err != nil {
		return Staged{}, err
	}
	current, err := os.Lstat(dir)
	if err != nil || !current.IsDir() || !os.SameFile(identity, current) {
		return Staged{}, errors.New("staging directory changed")
	}
	return Staged{a, dir, identity}, nil
}

func verifyStagedFile(path string, size int64, expected [sha256.Size]byte) error {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || indirect(info) || info.Size() != size {
		return errors.New("staged payload must be a regular file of the expected size")
	}
	file, err := os.Open(path)
	if err != nil {
		return fmt.Errorf("reopen staged payload: %w", err)
	}
	defer file.Close()
	opened, err := file.Stat()
	if err != nil || !opened.Mode().IsRegular() || indirect(opened) || !os.SameFile(info, opened) {
		return errors.New("staged payload changed before verification")
	}
	hash := sha256.New()
	n, err := io.Copy(hash, io.LimitReader(file, size+1))
	if err != nil || n != size || ([sha256.Size]byte(hash.Sum(nil))) != expected {
		return errors.New("staged payload hash mismatch")
	}
	return nil
}

// Discard removes only this payload and its now-empty staging directory. It
// will not recursively remove directory contents or discard a replaced path.
func (s Staged) Discard() error {
	if s.dir == "" {
		return nil
	}
	now, err := os.Lstat(s.dir)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil || !now.IsDir() || !os.SameFile(s.identity, now) {
		return errors.New("refusing to discard a changed staging directory")
	}
	return removeStageFiles(s.Path(), s.dir)
}

func removeStageFiles(path, dir string) error {
	remove := func(where string) error {
		if err := os.Remove(where); err != nil && !errors.Is(err, os.ErrNotExist) {
			return fmt.Errorf("remove staging item: %w", err)
		}
		return nil
	}
	return errors.Join(remove(path), remove(dir))
}

// Capture a stable identity from a descriptor, not only the name.
func directoryIdentity(path string) (os.FileInfo, error) {
	before, err := os.Lstat(path)
	if err != nil || !before.IsDir() || before.Mode()&os.ModeSymlink != 0 {
		return nil, errors.New("invalid newly created staging directory")
	}
	file, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	opened, err := file.Stat()
	if err != nil || !opened.IsDir() || !os.SameFile(before, opened) {
		return nil, errors.New("staging directory changed before writing")
	}
	return opened, nil
}
