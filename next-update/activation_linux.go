//go:build linux

package nextupdate

import (
	"errors"
	"os"
	"syscall"
)

// The product is Windows-only. Equivalent disposable verifier semantics on
// Linux keep invariants exercised without choosing a second deployment target.
func takeLock(path string, exclusive bool) (*os.File, error) {
	fd, err := syscall.Open(path, syscall.O_CREAT|syscall.O_RDWR|syscall.O_CLOEXEC|syscall.O_NOFOLLOW, 0o600)
	if err != nil {
		return nil, err
	}
	var info syscall.Stat_t
	if err := syscall.Fstat(fd, &info); err != nil || info.Mode&syscall.S_IFMT != syscall.S_IFREG {
		_ = syscall.Close(fd)
		return nil, errors.New("invalid Next servicing lock")
	}
	mode := syscall.LOCK_SH
	if exclusive {
		mode = syscall.LOCK_EX
	}
	if err := syscall.Flock(fd, mode|syscall.LOCK_NB); err != nil {
		_ = syscall.Close(fd)
		return nil, err
	}
	return os.NewFile(uintptr(fd), path), nil
}

func atomicReplace(src, dst string) error {
	return os.Rename(src, dst)
}

func indirect(info os.FileInfo) bool {
	return !info.Mode().IsRegular() && !info.IsDir()
}
