package nextupdate

// This file is a verifier-only compatibility proof. The beta fixture admission
// function is not compiled into the installer or launcher and cannot affect a
// user profile, production policy, network feed, shortcut, or active slot.

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
)

const (
	fixture132Tag     = "1.3.2_pb"
	fixture132Channel = "next-webview2-win64-pb-fixture"
	fixture132Domain  = "Hwigoat WebView2 isolated beta fixture only\x00"
)

func stageBeta132Fixture(root string, optedIn bool, requested string, prerel bool, raw, sig, archive []byte, fixtureKey ed25519.PublicKey) (Staged, error) {
	if !optedIn || requested != fixture132Tag || !prerel {
		return Staged{}, errors.New("separate beta opt-in, literal target and pre-release status are required")
	}
	if len(raw) == 0 || len(raw) > manifestMax || len(sig) != base64.StdEncoding.EncodedLen(ed25519.SignatureSize) || len(fixtureKey) != ed25519.PublicKeySize {
		return Staged{}, errors.New("invalid fixture metadata size or signing key")
	}
	signature, err := base64.StdEncoding.Strict().DecodeString(string(sig))
	if err != nil || base64.StdEncoding.EncodeToString(signature) != string(sig) ||
		!ed25519.Verify(fixtureKey, append([]byte(fixture132Domain), raw...), signature) {
		return Staged{}, errors.New("beta fixture signature mismatch")
	}
	var m manifest
	if err := json.Unmarshal(raw, &m); err != nil {
		return Staged{}, err
	}
	canonical, err := json.Marshal(m)
	digest := sha256.Sum256(archive)
	if err != nil || !bytes.Equal(canonical, raw) || m.Channel != fixture132Channel ||
		m.Version != requested || m.Archive != archiveName(requested) || m.Required ||
		m.Size <= 0 || m.Size > artifactMax || m.Size != int64(len(archive)) || m.SHA256 != hex.EncodeToString(digest[:]) {
		return Staged{}, errors.New("beta fixture manifest does not bind the exact optional archive")
	}
	// Test-only adapter to the existing exact one-EXE stage validator. Do not
	// convert beta receipts into stable Accepted values in release code.
	return (Accepted{verified: true, info: m}).stageIn(root, bytes.NewReader(archive))
}

func TestSignedBeta132FixtureIsolation(t *testing.T) {
	ctx := context.Background()
	i, _ := bootstrap(t)
	d := makeUpdate(t, "1.3.1d")
	if err := i.ApplyAfterClose(ctx, d.s, bytes.NewReader(d.data), d.lookup, fixtureProbe); err != nil {
		t.Fatal(err)
	}
	wantPointer, err := os.ReadFile(filepath.Join(i.root, activeLedger))
	if err != nil {
		t.Fatal(err)
	}
	profile := filepath.Join(t.TempDir(), "HwigoatTheNext131WebView2-session.json")
	wantProfile := []byte(`{"bookmarks":["stable-profile-marker"]}`)
	if err := os.WriteFile(profile, wantProfile, 0600); err != nil {
		t.Fatal(err)
	}
	stageRoot := t.TempDir()
	betaSigner := ed25519.NewKeyFromSeed(bytes.Repeat([]byte{0x13}, ed25519.SeedSize))
	betaPub := betaSigner.Public().(ed25519.PublicKey)
	signed := func(data []byte, required bool) ([]byte, []byte) {
		m := fixture(data, fixture132Tag)
		m.Channel, m.Required = fixture132Channel, required
		raw, err := json.Marshal(m)
		if err != nil {
			t.Fatal(err)
		}
		return raw, []byte(base64.StdEncoding.EncodeToString(ed25519.Sign(betaSigner, append([]byte(fixture132Domain), raw...))))
	}
	beta := pack(t, executable, 0644, false)
	raw, sig := signed(beta, false)
	reqRaw, reqSig := signed(beta, true)
	badPackage := pack(t, executable, 0644, true)
	badRaw, badSig := signed(badPackage, false)
	for _, c := range []struct {
		name string
		optIn bool
		tag string
		pre bool
		raw, sig, archive []byte
		pinned ed25519.PublicKey
	}{
		{"no-opt-in", false, fixture132Tag, true, raw, sig, beta, betaPub},
		{"stable-tag-alias", true, "1.3.2", true, raw, sig, beta, betaPub},
		{"no-prerelease-status", true, fixture132Tag, false, raw, sig, beta, betaPub},
		{"wrong-key", true, fixture132Tag, true, raw, sig, beta, pinned},
		{"changed-archive", true, fixture132Tag, true, raw, sig, append(bytes.Clone(beta), 0), betaPub},
		{"no-mandatory-beta", true, fixture132Tag, true, reqRaw, reqSig, beta, betaPub},
		{"reject-portable-extra-file", true, fixture132Tag, true, badRaw, badSig, badPackage, betaPub},
	} {
		t.Run(c.name, func(t *testing.T) {
			if staged, err := stageBeta132Fixture(stageRoot, c.optIn, c.tag, c.pre, c.raw, c.sig, c.archive, c.pinned); err == nil {
				_ = staged.Discard()
				t.Fatal("accepted a rejected beta fixture")
			}
		})
	}
	if entries, err := os.ReadDir(stageRoot); err != nil || len(entries) != 0 {
		t.Fatalf("rejected fixture produced staging files: %v %v", entries, err)
	}
	s, err := stageBeta132Fixture(stageRoot, true, fixture132Tag, true, raw, sig, beta, betaPub)
	if err != nil {
		t.Fatal(err)
	}
	defer s.Discard()
	if b, err := os.ReadFile(s.Path()); err != nil || string(b) != "MZ-test-only" {
		t.Fatalf("staged wrong file: %q %v", b, err)
	}
	if _, err := Verify(fixture132Tag, "1.3.1d", raw, sig, betaPub); err == nil {
		t.Fatal("stable verifier accepted beta tag and signature")
	}
	if _, err := Verify("1.3.2", "1.3.1d", raw, sig, betaPub); err == nil {
		t.Fatal("stable verifier accepted beta metadata via formal tag alias")
	}
	githubRaw, err := json.Marshal([]any{map[string]any{
		"tag_name": fixture132Tag, "draft": false, "prerelease": true,
		"assets": []map[string]any{
			{"name": archiveName(fixture132Tag), "state": "uploaded", "size": len(beta)},
			{"name": manifestFile, "state": "uploaded", "size": len(raw)},
			{"name": signatureFile, "state": "uploaded", "size": len(sig)},
		},
	}})
	if err != nil {
		t.Fatal(err)
	}
	if _, offered, err := SelectRelease(githubRaw, "1.3.1d"); err != nil || offered {
		t.Fatalf("stable release discovery crossed beta lane: offered=%t err=%v", offered, err)
	}
	if err := i.ApplyAfterClose(ctx, s, bytes.NewReader(beta),
		func(context.Context, string)([]byte, []byte, error){ return raw, sig, nil },
		func(context.Context, string, string) error { t.Error("beta reached stable native readiness"); return nil }); err == nil {
		t.Fatal("stable activation accepted an isolated beta stage")
	}
	if err := s.Discard(); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(s.Path()); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("discard left beta payload behind: %v", err)
	}
	_ = mustActive(t, i, "1.3.1d").Close()
	if got, err := os.ReadFile(filepath.Join(i.root, activeLedger)); err != nil || !bytes.Equal(got, wantPointer) {
		t.Fatalf("stable ledger changed: %v", err)
	}
	if got, err := os.ReadFile(profile); err != nil || !bytes.Equal(got, wantProfile) {
		t.Fatalf("stable profile marker changed: %v", err)
	}
}
