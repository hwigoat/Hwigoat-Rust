// CEF distribution staging, shared by the packaging CI and migration tests.
package main

import (
	"archive/zip"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

const maxCefExpanded = 768 << 20

var cefFiles = []string{
	"HwigoatRustCef.exe", "HwigoatRustCef.dll", "libcef.dll", "chrome_elf.dll",
	"resources.pak", "icudtl.dat", "chrome_100_percent.pak", "chrome_200_percent.pak",
	"v8_context_snapshot.bin", "locales/en-US.pak", "LICENSE.txt", "CREDITS.html",
}

func safeCefName(name string, dir bool) bool {
	if dir {
		name = strings.TrimSuffix(name, "/")
		return name == "locales"
	}
	if len(name) > 140 || name == "" {
		return false
	}
	for _, r := range name {
		if !(r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' || r >= '0' && r <= '9' || strings.ContainsRune("._-/", r)) {
			return false
		}
	}
	parts := strings.Split(name, "/")
	for _, part := range parts {
		if part == "" || part == "." || part == ".." || strings.HasSuffix(part, ".") {
			return false
		}
		// Reject Windows device basenames, which are reserved even with extensions.
		base := strings.ToUpper(strings.SplitN(part, ".", 2)[0])
		switch base {
		case "", "CON", "PRN", "AUX", "NUL":
			return false
		}
		if len(base) == 4 && (strings.HasPrefix(base, "COM") || strings.HasPrefix(base, "LPT")) && base[3] >= '0' && base[3] <= '9' {
			return false
		}
	}
	if len(parts) == 2 {
		return parts[0] == "locales" && strings.HasSuffix(strings.ToLower(parts[1]), ".pak")
	}
	if len(parts) != 1 {
		return false
	}
	switch strings.ToLower(filepath.Ext(name)) {
	case ".dll", ".pak", ".dat", ".bin", ".json":
		return true
	}
	switch name {
	case "HwigoatRustCef.exe", "HwigoatRustCefUpdatePreview.exe", "HwigoatRustCef.exe.manifest", "LICENSE.txt", "CREDITS.html":
		return true
	}
	return false
}

func stageCEF(r *zip.Reader, scratch string) error {
	if len(r.File) > 300 {
		return errors.New("CEF file limit exceeded")
	}
	var sum uint64
	names := map[string]bool{}
	for _, z := range r.File {
		mode := z.Mode()
		if !safeCefName(z.Name, mode.IsDir()) || (!mode.IsRegular() && !mode.IsDir()) {
			return fmt.Errorf("unexpected CEF member %q", z.Name)
		}
		key := strings.ToLower(strings.TrimSuffix(z.Name, "/"))
		if _, dup := names[key]; dup {
			return fmt.Errorf("duplicate CEF member %q", z.Name)
		}
		names[key] = mode.IsRegular()
		if z.UncompressedSize64 > maxCefExpanded-sum {
			return errors.New("expanded CEF size limit exceeded")
		}
		sum += z.UncompressedSize64
	}
	for _, must := range cefFiles {
		if !names[strings.ToLower(must)] {
			return fmt.Errorf("required CEF runtime file missing: %s", must)
		}
	}
	for _, z := range r.File {
		if z.Mode().IsDir() {
			continue
		}
		dest := filepath.Join(scratch, filepath.FromSlash(z.Name))
		if err := os.MkdirAll(filepath.Dir(dest), 0755); err != nil {
			return err
		}
		in, err := z.Open()
		if err != nil {
			return err
		}
		out, err := os.OpenFile(dest, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0700)
		if err != nil {
			_ = in.Close()
			return err
		}
		n, err := io.Copy(out, io.LimitReader(in, int64(z.UncompressedSize64)+1))
		if err == nil {
			err = out.Sync()
		}
		errOut, errIn := out.Close(), in.Close()
		if err != nil {
			return err
		}
		if errOut != nil {
			return errOut
		}
		if errIn != nil {
			return errIn
		}
		if n != int64(z.UncompressedSize64) {
			return errors.New("CEF size mismatch")
		}
	}
	return nil
}

// Install only to a new side-by-side version directory; prior installations
// and every browser profile are outside this transaction. A caller must first
// verify the signed package, and then supply a health check of the staged app.
func commitCefPreview(bundle *zip.Reader, dest string, health func(string) error) error {
	if health == nil {
		return errors.New("CEF health check required")
	}
	parent := filepath.Dir(dest)
	if e := os.MkdirAll(parent, 0700); e != nil {
		return e
	}
	if _, e := os.Lstat(dest); !os.IsNotExist(e) {
		return errors.New("CEF target already exists or unavailable")
	}
	stage, e := os.MkdirTemp(parent, ".cef-stage-")
	if e != nil {
		return e
	}
	defer os.RemoveAll(stage)
	if e = stageCEF(bundle, stage); e != nil {
		return e
	}
	if e = health(filepath.Join(stage, "HwigoatRustCef.exe")); e != nil {
		return e
	}
	return os.Rename(stage, dest)
}

// Verify the same open handle handed to the ZIP reader.
func verifiedArchive(f *os.File, m manifest) (*zip.Reader, error) {
	st, e := f.Stat()
	if e != nil {
		return nil, e
	}
	if !st.Mode().IsRegular() || st.Size() != m.Size || m.Size <= 0 || m.Size > maxUpdate {
		return nil, errors.New("CEF archive size mismatch")
	}
	hash := sha256.New()
	if n, e := io.Copy(hash, io.NewSectionReader(f, 0, m.Size)); e != nil || n != m.Size || hex.EncodeToString(hash.Sum(nil)) != m.SHA256 {
		return nil, errors.New("CEF archive digest mismatch")
	}
	return zip.NewReader(f, m.Size)
}

// Embedded in the first Beta 2 agent by CI. Empty preserves the earlier
// compatibility test harness; the separate preview ledger never reads stable
// upgrade state.
var cefBuildVersion string

func cefUpdateFloor(root string) string {
	base := installedVersion(root)
	if newer(cefBuildVersion, base) {
		return cefBuildVersion
	}
	return base
}
