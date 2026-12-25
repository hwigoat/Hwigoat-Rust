//go:build windows

package nextupdate

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"os"
	"path/filepath"
	"syscall"
	"unsafe"
)

const FixedEntryRootName = "HwigoatTheNextUpdater"
const fixedEntryExe = "Hwigoat-Next.exe"
const fixedEntryMax = 32 << 20

func fixedDigest(s string) bool {
	raw, err := hex.DecodeString(s)
	return err == nil && len(raw) == sha256.Size && hex.EncodeToString(raw) == s
}

func fixedWorkerPath(root, digest string) (string, error) {
	if !fixedDigest(digest) {
		return "", errors.New("missing pinned worker digest")
	}
	return filepath.Join(root, "launcher", digest, fixedEntryExe), nil
}

// OpenPinnedWorker's read handle explicitly prohibits writes and replacement
// while the dispatcher starts/runs the exact accepted worker.
func OpenPinnedWorker(root, digest string) (string, *os.File, error) {
	if filepath.Base(root) != FixedEntryRootName {
		return "", nil, errors.New("invalid fixed worker root")
	}
	worker, err := fixedWorkerPath(root, digest)
	if err != nil {
		return "", nil, err
	}
	f, err := openFixedExe(worker, digest)
	return worker, f, err
}

func openFixedExe(path, digest string) (*os.File, error) {
	if !fixedDigest(digest) {
		return nil, errors.New("missing fixed executable digest")
	}
	if err := checkRoot(filepath.Dir(path)); err != nil {
		return nil, err
	}
	name, err := syscall.UTF16PtrFromString(path)
	if err != nil {
		return nil, err
	}
	h, err := syscall.CreateFile(name, syscall.GENERIC_READ, syscall.FILE_SHARE_READ, nil,
		syscall.OPEN_EXISTING, syscall.FILE_FLAG_OPEN_REPARSE_POINT, 0)
	if err != nil {
		return nil, err
	}
	f := os.NewFile(uintptr(h), path)
	var info syscall.ByHandleFileInformation
	err = syscall.GetFileInformationByHandle(h, &info)
	if err != nil || info.FileAttributes&(syscall.FILE_ATTRIBUTE_REPARSE_POINT|syscall.FILE_ATTRIBUTE_DIRECTORY) != 0 {
		_ = f.Close()
		return nil, errors.New("invalid fixed executable")
	}
	stat, err := f.Stat()
	if err != nil || !stat.Mode().IsRegular() || stat.Size() < 2 || stat.Size() > fixedEntryMax {
		_ = f.Close()
		return nil, errors.New("invalid fixed executable size")
	}
	var magic [2]byte
	hasher := sha256.New()
	if _, err := io.ReadFull(io.TeeReader(f, hasher), magic[:]); err != nil || string(magic[:]) != "MZ" {
		_ = f.Close()
		return nil, errors.New("invalid fixed executable PE header")
	}
	n, err := io.Copy(hasher, io.LimitReader(f, fixedEntryMax+1))
	if err != nil || n+2 != stat.Size() || hex.EncodeToString(hasher.Sum(nil)) != digest {
		_ = f.Close()
		return nil, errors.New("fixed executable does not match pinned bytes")
	}
	return f, nil
}

func installFixedDir(path string) error {
	if err := checkRoot(filepath.Dir(path)); err != nil {
		return err
	}
	if err := os.Mkdir(path, 0700); err != nil && !errors.Is(err, os.ErrExist) {
		return err
	}
	return checkRoot(path)
}

func firstWriteFixedExe(dst, digest string, src *os.File) error {
	existing, err := openFixedExe(dst, digest)
	if err == nil {
		return existing.Close()
	}
	if !errors.Is(err, os.ErrNotExist) {
		return err // Never replace a different fixed entry or occupied worker.
	}
	if _, err := src.Seek(0, io.SeekStart); err != nil {
		return err
	}
	f, err := os.CreateTemp(filepath.Dir(dst), ".next-pinned-")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	_, copyErr := io.Copy(f, io.LimitReader(src, fixedEntryMax+1))
	if err := errors.Join(copyErr, f.Sync(), f.Close()); err != nil {
		return err
	}
	check, err := openFixedExe(f.Name(), digest)
	if err != nil {
		return err
	}
	if err := check.Close(); err != nil {
		return err
	}
	from, err := syscall.UTF16PtrFromString(f.Name())
	if err != nil {
		return err
	}
	to, err := syscall.UTF16PtrFromString(dst)
	if err != nil {
		return err
	}
	// Same-directory, no replacement. If another identical setup won the
	// race, verify its final file before treating this attempt as a success.
	const moveWriteThrough = 0x8
	ok, _, moveErr := syscall.NewLazyDLL("kernel32.dll").NewProc("MoveFileExW").Call(
		uintptr(unsafe.Pointer(from)), uintptr(unsafe.Pointer(to)), moveWriteThrough)
	final, err := openFixedExe(dst, digest)
	if err != nil {
		if ok == 0 {
			return errors.Join(moveErr, err)
		}
		return err
	}
	return final.Close()
}

// InstallFixedEntry is a local-only setup path. Both source pins must come
// from the exact authenticated setup binary, not from command arguments or
// a payload manifest. It never overwrites a fixed entry or active worker.
func InstallFixedEntry(root, source, entryDigest, workerDigest string) (string, error) {
	if filepath.Base(root) != FixedEntryRootName || !fixedDigest(entryDigest) || entryDigest == workerDigest {
		return "", errors.New("invalid fixed entry setup pins")
	}
	if err := checkRoot(root); err != nil {
		return "", err
	}
	guard,err:=takeLock(filepath.Join(root,".next-fixed-entry-lock"),true)
	if err!=nil{return "",err}
	defer guard.Close()
	dst, err := fixedWorkerPath(root, workerDigest)
	if err != nil {
		return "", err
	}
	entry, err := openFixedExe(filepath.Join(source, "dispatcher.exe"), entryDigest)
	if err != nil {
		return "", err
	}
	defer entry.Close()
	worker, err := openFixedExe(filepath.Join(source, "worker.exe"), workerDigest)
	if err != nil {
		return "", err
	}
	defer worker.Close()
	for _, dir := range []string{filepath.Join(root, "launcher"), filepath.Dir(dst), filepath.Join(root, "entry")} {
		if err := installFixedDir(dir); err != nil {
			return "", err
		}
	}
	target := filepath.Join(root, "entry", fixedEntryExe)
	// Check an existing entry under the setup lock before staging new worker bytes.
	if prior,e:=openFixedExe(target,entryDigest);e==nil {
		if e=prior.Close();e!=nil{return "",e}
	}else if !errors.Is(e,os.ErrNotExist){return "",e}
	if err := firstWriteFixedExe(dst, workerDigest, worker); err != nil {
		return "", err
	}
	if err := firstWriteFixedExe(target, entryDigest, entry); err != nil {
		return "", err
	}
	return target, nil
}
