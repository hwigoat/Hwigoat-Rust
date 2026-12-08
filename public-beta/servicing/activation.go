package servicing

import (
	"context"
	"crypto/ed25519"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

const baselineVersion = "1.3.0"
const activationFile = ".cef-active-v1"
const runtimeExe = "HwigoatRustCef.exe"

func checkEngineRoot(root string) error {
	if !filepath.IsAbs(root) || filepath.Clean(root) != root {
		return errors.New("invalid installed CEF root")
	}
	// This root must be owned by the installation's user. Reject static
	// links/junctions in the entire tree leading to it, not just leaf files.
	for path := root; ; path = filepath.Dir(path) {
		f, err := os.Lstat(path)
		if err != nil || !f.IsDir() || specialRuntimeEntry(f) {
			return errors.New("installed CEF root has a missing or indirect directory")
		}
		if path == filepath.Dir(path) {
			return nil
		}
	}
}

func versionAt(root, baseline string) (string, error) {
	if !IsInitialDeployment(baseline) {
		return "", errors.New("invalid CEF deployment baseline")
	}
	floor, _ := version(baseline)
	name := filepath.Join(root, activationFile)
	info, err := os.Lstat(name)
	if errors.Is(err, os.ErrNotExist) {
		return baseline, nil
	}
	if err != nil || !info.Mode().IsRegular() || specialRuntimeEntry(info) || info.Size() > 40 {
		return "", errors.New("invalid CEF activation record")
	}
	f, err := os.Open(name)
	if err != nil {
		return "", err
	}
	defer f.Close()
	opened, err := f.Stat()
	if err != nil || !os.SameFile(info, opened) || specialRuntimeEntry(opened) {
		return "", errors.New("CEF activation record changed before read")
	}
	raw, err := io.ReadAll(io.LimitReader(f, 41))
	v, ok := strings.CutSuffix(string(raw), "\n")
	n, parseErr := version(v)
	if err != nil || !ok || parseErr != nil || !orderedAfter(n, floor) {
		return "", errors.New("invalid installed CEF version record")
	}
	return v, nil
}

func executableAt(root, v string) (string, error) {
	dir := filepath.Join(root, v)
	f, err := os.Lstat(dir)
	if err != nil || !f.IsDir() || specialRuntimeEntry(f) {
		return "", errors.New("missing or indirect installed CEF directory")
	}
	path := filepath.Join(dir, runtimeExe)
	f, err = os.Lstat(path)
	if err != nil || !f.Mode().IsRegular() || specialRuntimeEntry(f) {
		return "", errors.New("missing or indirect installed CEF executable")
	}
	return path, nil
}

// ActiveEngine identifies the committed engine without network access.
// The version record is separate from the stock installer ledger and from
// user profile data. A missing record on an unmodified bridge means 1.3.0.
// A corrupt record is not permission to run an older engine on a new profile.
func ActiveEngine(root string) (string, string, error) {
	return ActiveEngineFrom(root, baselineVersion)
}
func ActiveEngineFrom(root, baseline string) (string, string, error) {
	if err := checkEngineRoot(root); err != nil {
		return "", "", err
	}
	v, err := versionAt(root, baseline)
	if err != nil {
		return "", "", err
	}
	path, err := executableAt(root, v)
	return v, path, err
}

func commitActive(root, v string) error {
	tmp, err := os.CreateTemp(root, ".cef-active-tmp-")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	_, writeErr := io.WriteString(tmp, v+"\n")
	err = errors.Join(writeErr, tmp.Sync(), tmp.Close())
	if err != nil {
		return err
	}
	return atomicActivationReplace(tmp.Name(), filepath.Join(root, activationFile))
}

// InstallGate is a nonblocking same-user installation lock. A future launcher
// must hold it while the normal browser is open as well as during activation.
// Always close it before the launcher exits; OS closes it on process death.
type InstallGate struct {
	root      string
	baseline  string
	handle    *os.File
	exclusive bool
}

func AcquireInstall(root string) (*InstallGate, error) {
	return AcquireInstallFrom(root, baselineVersion)
}

func AcquireInstallFrom(root, baseline string) (*InstallGate, error) {
	if !IsInitialDeployment(baseline) {
		return nil, errors.New("invalid CEF deployment baseline")
	}
	g, e := acquireGate(root, true)
	if e == nil {
		g.baseline = baseline
	}
	return g, e
}

// AcquireLaunch permits concurrent normal shortcut launches to keep their
// existing behavior, but those browsers collectively exclude activation.
func AcquireLaunch(root string) (*InstallGate, error) {
	return acquireGate(root, false)
}

func acquireGate(root string, exclusive bool) (*InstallGate, error) {
	if err := checkEngineRoot(root); err != nil {
		return nil, err
	}
	f, err := takeInstallLock(filepath.Join(root, ".cef-servicing-lock"), exclusive)
	if err != nil {
		return nil, err
	}
	return &InstallGate{root: root, baseline: baselineVersion, handle: f, exclusive: exclusive}, nil
}

func (g *InstallGate) Close() error {
	if g == nil || g.handle == nil {
		return nil
	}
	err := g.handle.Close()
	g.handle = nil
	return err
}

// Activate promotes a staged authenticated runtime under the existing
// launcher gate, but never changes shortcuts, the stock ledger, or profiles.
// Probe must run an isolated profile, wait for readiness and exit synchronously.
// The old engine remains active on every failure before the pointer commit.
func (g *InstallGate) Activate(ctx context.Context, s *Staged, lookup FreshLookup, key ed25519.PublicKey, probe func(context.Context, string) error) error {
	if g == nil || g.handle == nil || !g.exclusive || s == nil || lookup == nil || probe == nil {
		return errors.New("installed updater not ready to activate")
	}
	current, _, err := ActiveEngineFrom(g.root, g.baseline)
	if err != nil {
		return err
	}
	return s.WithRuntimeTree(ctx, g.root, lookup, key, current, func(a Accepted, tree RuntimeTree) error {
		v := a.manifest.Version
		target := filepath.Join(g.root, v)
		moved := false
		committed := false
		defer func() {
			if moved && !committed {
				_ = os.RemoveAll(target)
			}
		}()
		if err := probe(ctx, filepath.Join(tree.Dir(), runtimeExe)); err != nil {
			return fmt.Errorf("isolated staged engine failed: %w", err)
		}
		if err := tree.Verify(); err != nil {
			return err
		}
		if err := ctx.Err(); err != nil {
			return err
		}
		if _, err := os.Lstat(target); errors.Is(err, os.ErrNotExist) {
			if err = os.Rename(tree.Dir(), target); err != nil {
				return err
			}
			moved = true
		} else if err != nil {
			return err
		}
		// A process crash just before commit may leave a version directory.
		// Never overwrite it or use it unless it is exactly the signed tree.
		tree.path = target
		if err := tree.Verify(); err != nil {
			return err
		}
		if err := probe(ctx, filepath.Join(target, runtimeExe)); err != nil {
			return fmt.Errorf("isolated installed engine failed: %w", err)
		}
		if err := tree.Verify(); err != nil {
			return err
		}
		if err := checkEngineRoot(g.root); err != nil {
			return err
		}
		again, err := versionAt(g.root, g.baseline)
		if err != nil || again != current {
			return errors.New("installed version changed while activating")
		}
		// The probe may take time. A second public recheck prevents a known
		// withdrawn/replaced offer from committing after smoke tests.
		raw, sig, present, err := lookup(ctx, v)
		if err != nil {
			return fmt.Errorf("%w: %w", ErrFeedUnavailable, err)
		}
		if !present {
			return ErrOfferChanged
		}
		recheck, err := Verify(raw, sig, key, current)
		if err != nil {
			return err
		}
		if recheck.manifest != a.manifest {
			return ErrOfferChanged
		}
		if err := ctx.Err(); err != nil {
			return err
		}
		if err := tree.Verify(); err != nil {
			return err
		}
		if err := ctx.Err(); err != nil {
			return err
		}
		if err := commitActive(g.root, v); err != nil {
			return err
		}
		committed = true
		return nil
	})
}
