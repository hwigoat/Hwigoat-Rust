package servicing

import (
	"context"
	"crypto/ed25519"
	"errors"
	"fmt"
	"io"
	"os"
)

var (
	// A confirmed withdrawal or replaced offer invalidates Ready. It must
	// never silently substitute a different version for the user's restart.
	ErrOfferChanged = errors.New("installed CEF update is no longer the staged offer")
	// No authoritative answer: defer, retain staged bytes, and try online
	// again. An offline result is not permission to install.
	ErrFeedUnavailable = errors.New("could not recheck the installed CEF update feed")
)

// Staged is a private temporary file in an updater-owned cache directory. It
// is not an installation or a durable Ready record. A process restart does
// not recover it. The caller owns cache lifecycle and directory permissions.
type Staged struct {
	manifest Manifest
	path     string
}

// Stage creates a new private cache file. No path or name from the received
// archive is extracted or executed. Failed/truncated copies are removed.
func Stage(cacheDir string, a Accepted, src io.Reader) (*Staged, error) {
	if src == nil || a.manifest.Size <= 0 || a.manifest.Size > archiveLimit {
		return nil, errors.New("no verified package to stage")
	}
	f, err := os.CreateTemp(cacheDir, "cef-successor-*.staged")
	if err != nil {
		return nil, err
	}
	path := f.Name()
	keep := false
	defer func() {
		_ = f.Close()
		if !keep {
			_ = os.Remove(path)
		}
	}()
	if err := a.VerifyArchive(io.TeeReader(src, f)); err != nil {
		return nil, err
	}
	if err := f.Sync(); err != nil {
		return nil, err
	}
	if err := f.Close(); err != nil {
		return nil, err
	}
	keep = true
	return &Staged{manifest: a.manifest, path: path}, nil
}

func (s *Staged) Discard() error {
	if s == nil || s.path == "" {
		return nil
	}
	err := os.Remove(s.path)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	return err
}

// FreshLookup is the trusted caller's online fetch of the exact offered
// version. It must not read cache or user/page-supplied locations, and must
// return present=false for a confirmed absent, draft or withdrawn release.
// Transport/availability faults are errors, not authoritative absence.
type FreshLookup func(ctx context.Context, version string) (manifest, signature []byte, present bool, err error)

// WithFreshArchive ensures the exact staged manifest is still available,
// independently verifies its signature with the product key and current
// installed version, and rehashes the local bytes before invoking use.
// The reader must not escape use. A transaction still must validate the
// archive inventory, staging paths, and file integrity before activation.
func (s *Staged) WithFreshArchive(ctx context.Context, lookup FreshLookup, key ed25519.PublicKey, current string, use func(Accepted, io.ReaderAt) error) error {
	if s == nil || s.path == "" || lookup == nil || use == nil {
		return errors.New("missing staged update, lookup, or archive consumer")
	}
	if err := ctx.Err(); err != nil {
		return fmt.Errorf("%w: %w", ErrFeedUnavailable, err)
	}
	raw, sig, present, err := lookup(ctx, s.manifest.Version)
	if err != nil {
		return fmt.Errorf("%w: %w", ErrFeedUnavailable, err)
	}
	if err := ctx.Err(); err != nil {
		return fmt.Errorf("%w: %w", ErrFeedUnavailable, err)
	}
	if !present {
		return ErrOfferChanged
	}
	accepted, err := Verify(raw, sig, key, current)
	if err != nil {
		return err
	}
	if accepted.manifest != s.manifest {
		return ErrOfferChanged
	}
	entry, err := os.Lstat(s.path)
	if err != nil || !entry.Mode().IsRegular() || entry.Size() != accepted.manifest.Size {
		return errors.New("invalid staged archive entry")
	}
	f, err := os.Open(s.path)
	if err != nil {
		return err
	}
	defer f.Close()
	opened, err := f.Stat()
	if err != nil || !opened.Mode().IsRegular() || !os.SameFile(entry, opened) {
		return errors.New("staged archive changed before verification")
	}
	reader := io.NewSectionReader(f, 0, accepted.manifest.Size+1)
	if err := accepted.VerifyArchive(reader); err != nil {
		return err
	}
	if err := ctx.Err(); err != nil {
		return err
	}
	return use(accepted, io.NewSectionReader(f, 0, accepted.manifest.Size))
}
