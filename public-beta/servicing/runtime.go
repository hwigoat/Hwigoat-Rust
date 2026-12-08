package servicing

import (
	"archive/zip"
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
)

const expandedLimit = 768 << 20
const runtimeEntryLimit = 300

// This package format carries the app and complete CEF runtime together.
// It does not carry the compatibility launcher, profile or preview updater.
var requiredRuntime = [...]string{
	"HwigoatRustCef.exe", "HwigoatRustCef.dll", "HwigoatRustCef.exe.manifest",
	"libcef.dll", "chrome_elf.dll", "resources.pak", "icudtl.dat",
	"chrome_100_percent.pak", "chrome_200_percent.pak", "v8_context_snapshot.bin",
	"locales/en-US.pak", "LICENSE.txt", "CREDITS.html", "archive.json",
}

var optionalRuntime = [...]string{
	"d3dcompiler_47.dll", "dxcompiler.dll", "dxil.dll", "libEGL.dll", "libGLESv2.dll",
	"vulkan-1.dll", "vk_swiftshader.dll", "vk_swiftshader_icd.json", "snapshot_blob.bin",
}

func runtimeName(name string) bool {
	for _, known := range requiredRuntime {
		if name == known {
			return true
		}
	}
	for _, known := range optionalRuntime {
		if name == known {
			return true
		}
	}
	locale, ok := strings.CutPrefix(name, "locales/")
	if !ok || !strings.HasSuffix(locale, ".pak") {
		return false
	}
	stem := strings.TrimSuffix(locale, ".pak")
	// Chromium ships optional grammatical-gender resource variants.
	// Strip only its three exact suffixes; the base locale still goes
	// through the same reserved Windows name and character checks.
	for _, suffix := range []string{"_FEMININE", "_MASCULINE", "_NEUTER"} {
		if base, matched := strings.CutSuffix(stem, suffix); matched {
			stem = base
			break
		}
	}

	if len(stem) < 2 || len(stem) > 30 || strings.HasPrefix(stem, "-") ||
		strings.HasSuffix(stem, "-") || strings.Contains(stem, "--") {
		return false
	}
	switch strings.ToLower(stem) {
	case "con", "prn", "aux", "nul":
		return false
	}
	if len(stem) == 4 && stem[3] >= '0' && stem[3] <= '9' &&
		(strings.EqualFold(stem[:3], "com") || strings.EqualFold(stem[:3], "lpt")) {
		return false
	}
	for _, c := range stem {
		if !(c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' || c == '-') {
			return false
		}
	}
	return true
}

func checkRuntimeEntries(r *zip.Reader) error {
	if len(r.File) > runtimeEntryLimit {
		return errors.New("too many CEF archive entries")
	}
	var sum uint64
	seen := make(map[string]struct{}, len(r.File))
	present := make(map[string]bool, len(r.File))
	for _, f := range r.File {
		isDir := f.Mode().IsDir()
		if (isDir && (f.Name != "locales/" || f.UncompressedSize64 != 0)) ||
			(!isDir && (!f.Mode().IsRegular() || !runtimeName(f.Name) || f.UncompressedSize64 == 0)) {
			return fmt.Errorf("unexpected CEF archive member %q", f.Name)
		}
		key := strings.ToLower(strings.TrimSuffix(f.Name, "/"))
		if _, exists := seen[key]; exists {
			return fmt.Errorf("repeated CEF archive member %q", f.Name)
		}
		seen[key] = struct{}{}
		present[f.Name] = !isDir
		if f.UncompressedSize64 > expandedLimit-sum {
			return errors.New("expanded CEF archive exceeds limit")
		}
		sum += f.UncompressedSize64
	}
	for _, name := range requiredRuntime {
		if !present[name] {
			return fmt.Errorf("required CEF file missing: %s", name)
		}
	}
	return nil
}

type runtimeFile struct {
	size int64
	hash [sha256.Size]byte
}

// RuntimeTree carries the expected files for a single private staging tree.
type RuntimeTree struct {
	path  string
	files map[string]runtimeFile
}

func (t RuntimeTree) Dir() string { return t.path }

// Verify checks the expanded tree against the exact bytes read from the
// signed ZIP. Use again after any smoke launch and just before activation.
func (t RuntimeTree) Verify() error {
	if t.path == "" || len(t.files) < len(requiredRuntime) {
		return errors.New("no expected CEF tree")
	}
	seen := 0
	err := filepath.WalkDir(t.path, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		info, err := d.Info()
		if err != nil {
			return err
		}
		if specialRuntimeEntry(info) {
			return errors.New("unexpected special path in CEF tree")
		}
		rel, err := filepath.Rel(t.path, path)
		if err != nil {
			return err
		}
		name := filepath.ToSlash(rel)
		if d.IsDir() {
			if name == "." || name == "locales" {
				return nil
			}
			return errors.New("unexpected directory in CEF tree")
		}
		want, ok := t.files[name]
		if !ok || !info.Mode().IsRegular() || info.Size() != want.size {
			return errors.New("unexpected file in CEF tree")
		}
		f, err := os.Open(path)
		if err != nil {
			return err
		}
		defer f.Close()
		opened, err := f.Stat()
		if err != nil || !os.SameFile(info, opened) || specialRuntimeEntry(opened) {
			return errors.New("CEF file changed before verification")
		}
		h := sha256.New()
		size, err := io.Copy(h, io.LimitReader(f, want.size+1))
		if err != nil || size != want.size || [sha256.Size]byte(h.Sum(nil)) != want.hash {
			return errors.New("CEF file differs from verified archive")
		}
		seen++
		return nil
	})
	if err != nil {
		return err
	}
	if seen != len(t.files) {
		return errors.New("CEF files missing from staged tree")
	}
	return nil
}

func writeRuntimeFile(root string, z *zip.File) (runtimeFile, error) {
	var dst runtimeFile
	in, err := z.Open()
	if err != nil {
		return dst, err
	}
	defer in.Close()
	path := filepath.Join(root, filepath.FromSlash(z.Name))
	out, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return dst, err
	}
	h := sha256.New()
	size, err := io.Copy(io.MultiWriter(out, h), io.LimitReader(in, int64(z.UncompressedSize64)+1))
	if err == nil && size != int64(z.UncompressedSize64) {
		err = errors.New("expanded CEF file length mismatch")
	}
	if err == nil {
		err = out.Sync()
	}
	closeErr := out.Close()
	if err != nil {
		return dst, err
	}
	if closeErr != nil {
		return dst, closeErr
	}
	return runtimeFile{size: size, hash: [sha256.Size]byte(h.Sum(nil))}, nil
}

// WithRuntimeTree extracts only after fresh reauthorization. The temporary
// tree is removed on return, including if setup or the callback fails. The
// private, updater-owned root must not allow concurrent untrusted writers.
// It neither launches the binary nor changes the current installation.
func (s *Staged) WithRuntimeTree(ctx context.Context, root string, lookup FreshLookup, key ed25519.PublicKey, current string, use func(Accepted, RuntimeTree) error) error {
	if use == nil {
		return errors.New("runtime consumer missing")
	}
	return s.WithFreshArchive(ctx, lookup, key, current, func(a Accepted, data io.ReaderAt) (retErr error) {
		r, err := zip.NewReader(data, a.Manifest().Size)
		if err != nil {
			return err
		}
		if err := checkRuntimeEntries(r); err != nil {
			return err
		}
		dir, err := os.MkdirTemp(root, ".cef-runtime-")
		if err != nil {
			return err
		}
		defer func() { retErr = errors.Join(retErr, os.RemoveAll(dir)) }()
		if err := os.Mkdir(filepath.Join(dir, "locales"), 0o700); err != nil {
			return err
		}
		tree := RuntimeTree{path: dir, files: make(map[string]runtimeFile)}
		for _, z := range r.File {
			if err := ctx.Err(); err != nil {
				return err
			}
			if z.Mode().IsDir() {
				continue
			}
			file, err := writeRuntimeFile(dir, z)
			if err != nil {
				return err
			}
			tree.files[z.Name] = file
		}
		if err := tree.Verify(); err != nil {
			return err
		}
		if err := ctx.Err(); err != nil {
			return err
		}
		return use(a, tree)
	})
}
