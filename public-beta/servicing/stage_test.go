package servicing

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"os"
	"testing"
)

func TestStagedOfferMustStillBeAvailableAtRestart(t *testing.T) {
	m, key, private, payload := testEnvelope(t)
	raw := wire(m)
	sig := sign(private, raw, domain)
	accepted, err := Verify(raw, sig, key, "1.3.0")
	if err != nil {
		t.Fatal(err)
	}
	s, err := Stage(t.TempDir(), accepted, bytes.NewReader(payload))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = s.Discard() })
	ctx := context.Background()
	invocations := 0
	consume := func(a Accepted, r io.ReaderAt) error {
		invocations++
		data, err := io.ReadAll(io.NewSectionReader(r, 0, a.Manifest().Size))
		if err != nil || !bytes.Equal(data, payload) {
			t.Fatalf("did not reuse the exact staged bytes: %v", err)
		}
		return nil
	}
	lookupCalls := 0
	offline := errors.New("offline fixture")
	changed := m
	digest := sha256.Sum256([]byte("different signed package"))
	changed.SHA256 = hex.EncodeToString(digest[:])
	scenarios := []struct {
		data, sig []byte
		present   bool
		failure   error
		want      error
	}{
		{nil, nil, false, nil, ErrOfferChanged},
		{nil, nil, false, offline, ErrFeedUnavailable},
		{wire(changed), sign(private, wire(changed), domain), true, nil, ErrOfferChanged},
		{raw, sig, true, nil, nil},
	}
	for _, step := range scenarios {
		prev := invocations
		err := s.WithFreshArchive(ctx, func(_ context.Context, version string) ([]byte, []byte, bool, error) {
			lookupCalls++
			if version != "1.3.1" {
				t.Fatalf("wrong exact version %s", version)
			}
			return step.data, step.sig, step.present, step.failure
		}, key, "1.3.0", consume)
		if !errors.Is(err, step.want) {
			t.Fatalf("got %v; want %v", err, step.want)
		}
		if step.want != nil && invocations != prev {
			t.Fatal("archive consumer ran without current approval")
		}
	}
	if invocations != 1 || lookupCalls != 4 {
		t.Fatalf("expected fresh checks for all four attempts and one use, got %d/%d", lookupCalls, invocations)
	}
	changedBytes := bytes.Clone(payload)
	changedBytes[0] ^= 1
	if err := os.WriteFile(s.path, changedBytes, 0o600); err != nil {
		t.Fatal(err)
	}
	err = s.WithFreshArchive(ctx, func(context.Context, string) ([]byte, []byte, bool, error) {
		return raw, sig, true, nil
	}, key, "1.3.0", consume)
	if err == nil || invocations != 1 {
		t.Fatal("tampered staged bytes reached the consumer")
	}
}

func TestFailedStageLeavesNoCacheFile(t *testing.T) {
	m, key, private, payload := testEnvelope(t)
	raw := wire(m)
	accepted, err := Verify(raw, sign(private, raw, domain), key, "1.3.0")
	if err != nil {
		t.Fatal(err)
	}
	dir := t.TempDir()
	for _, bad := range [][]byte{nil, payload[:len(payload)-1], append(bytes.Clone(payload), '!')} {
		if s, err := Stage(dir, accepted, bytes.NewReader(bad)); err == nil || s != nil {
			t.Fatal("invalid payload staged")
		}
	}
	if entries, err := os.ReadDir(dir); err != nil || len(entries) != 0 {
		t.Fatalf("failed copies left cache files: %v %v", entries, err)
	}
}
