package servicing

import (
	"bytes"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"testing"
)

func sign(private ed25519.PrivateKey, bytes []byte, inDomain string) []byte {
	return []byte(base64.StdEncoding.EncodeToString(ed25519.Sign(private, append([]byte(inDomain), bytes...))))
}

func testEnvelope(t *testing.T) (Manifest, ed25519.PublicKey, ed25519.PrivateKey, []byte) {
	t.Helper()
	public, private, err := ed25519.GenerateKey(nil)
	if err != nil {
		t.Fatal(err)
	}
	payload := []byte("fixture, not an executable")
	digest := sha256.Sum256(payload)
	m := Manifest{
		Channel: channel, Version: "1.3.1",
		Archive: "Hwigoat_Rust_CEF_Installed_v1.3.1_x64.zip",
		Size:    int64(len(payload)), SHA256: hex.EncodeToString(digest[:]),
	}
	return m, public, private, payload
}

func wire(m Manifest) []byte {
	result, _ := json.Marshal(m)
	return result
}

func TestInstalledCEFEnvelopeAndExactArchive(t *testing.T) {
	m, public, private, payload := testEnvelope(t)
	data := wire(m)
	a, err := Verify(data, sign(private, data, domain), public, "1.3.0")
	if err != nil || a.Manifest() != m {
		t.Fatalf("valid package not accepted: %v", err)
	}
	if err := a.VerifyArchive(bytes.NewReader(payload)); err != nil {
		t.Fatal(err)
	}
	changed := bytes.Clone(payload)
	changed[0] ^= 1
	for _, bad := range [][]byte{changed, payload[:len(payload)-1], append(bytes.Clone(payload), 0)} {
		if err := a.VerifyArchive(bytes.NewReader(bad)); err == nil {
			t.Fatal("invalid archive accepted")
		}
	}
	if err := (Accepted{}).VerifyArchive(bytes.NewReader(payload)); err == nil {
		t.Fatal("unverified envelope accepted")
	}
}

func TestRejectsWrongTrustDomainAndAmbiguousOrStaleMetadata(t *testing.T) {
	m, public, private, _ := testEnvelope(t)
	data := wire(m)
	valid := sign(private, data, domain)
	foreign, _, err := ed25519.GenerateKey(nil)
	if err != nil {
		t.Fatal(err)
	}
	duplicate := append([]byte(`{"version":"1.3.1",`), data[1:]...)
	trailing := append(bytes.Clone(data), ' ')
	preview := m
	preview.Channel = "cef-preview-win64"
	badPath := m
	badPath.Archive = "../" + m.Archive
	oversize := m
	oversize.Size = archiveLimit + 1
	cases := []struct {
		name      string
		data, sig []byte
		key       ed25519.PublicKey
		floor     string
	}{
		{"wrong key", data, valid, foreign, "1.3.0"},
		{"legacy signature domain", data, sign(private, data, ""), public, "1.3.0"},
		{"changed bytes", trailing, valid, public, "1.3.0"},
		{"duplicate signed field", duplicate, sign(private, duplicate, domain), public, "1.3.0"},
		{"signed whitespace", trailing, sign(private, trailing, domain), public, "1.3.0"},
		{"same version", data, valid, public, "1.3.1"},
		{"legacy install", data, valid, public, "1.2.4"},
		{"older version", data, valid, public, "1.3.10"},
		{"invalid floor", data, valid, public, "1.03.0"},
		{"preview channel", wire(preview), sign(private, wire(preview), domain), public, "1.3.0"},
		{"archive path", wire(badPath), sign(private, wire(badPath), domain), public, "1.3.0"},
		{"archive too big", wire(oversize), sign(private, wire(oversize), domain), public, "1.3.0"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			if _, err := Verify(c.data, c.sig, c.key, c.floor); err == nil {
				t.Fatal("invalid installed CEF envelope accepted")
			}
		})
	}
}

func TestDatedReleaseOrder(t *testing.T) {
	for _, pair := range [][2]string{
		{"1.3.0", "1.3.0b"},
		{"1.3.0b", "1.3.1"},
		{"1.3.0", "261208_1.3.0"},
		{"261208_1.3.0", "261208_1.3.0b"},
		{"261208_1.3.0b", "261209_1.3.0"},
		{"261230_1.3.0b", "261208_1.3.1"},
		{"1.3.1", "1.3.1.1"},
	} {
		old, e := version(pair[0])
		next, ne := version(pair[1])
		if e != nil || ne != nil || !orderedAfter(next, old) || orderedAfter(old, next) ||
			orderedAfter(next, next) {
			t.Errorf("wrong order: %v %v %v", pair, e, ne)
		}
	}
	for _, id := range []string{"261308_1.3.0", "261230_1.3.0.0", "261230_01.3.0", "261208_1.3.0.1b",
		"261208_1.3.0bb", "261208_1.3.0%2fb", "261208_../1.3.0", "1.3.0bb", "1.3.0.1b", "1.3.0b_pb", "1.3.0_dev", "1.3.0_pb", "v1.3.0", "261208_1.3.0/"} {
		if _, e := version(id); e == nil {
			t.Errorf("accepted bad ID %q", id)
		}
	}
}
