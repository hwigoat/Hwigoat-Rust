package nextupdate

import (
	"archive/zip"
	"bytes"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"io/fs"
	"testing"
)

var key = ed25519.NewKeyFromSeed(make([]byte, ed25519.SeedSize)) // Test fixture only.
var pinned = key.Public().(ed25519.PublicKey)

func pack(t *testing.T, name string, mode fs.FileMode, extra bool) []byte {
	t.Helper()
	var b bytes.Buffer
	w := zip.NewWriter(&b)
	header := &zip.FileHeader{Name: name, Method: zip.Deflate}
	header.SetMode(mode)
	f, err := w.CreateHeader(header)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := f.Write([]byte("MZ-test-only")); err != nil {
		t.Fatal(err)
	}
	if extra {
		if _, err := w.Create("extra.exe"); err != nil {
			t.Fatal(err)
		}
	}
	if err := w.Close(); err != nil {
		t.Fatal(err)
	}
	return b.Bytes()
}

func sign(m manifest, prefix string) ([]byte, []byte) {
	raw, _ := json.Marshal(m)
	return raw, []byte(base64.StdEncoding.EncodeToString(ed25519.Sign(key, append([]byte(prefix), raw...))))
}

func fixture(raw []byte, tag string) manifest {
	sum := sha256.Sum256(raw)
	return manifest{channel, tag, archiveName(tag), int64(len(raw)), hex.EncodeToString(sum[:]), true}
}

func TestSignedLetteredUpdate(t *testing.T) {
	data := pack(t, executable, 0644, false)
	m := fixture(data, "1.3.1d")
	raw, sig := sign(m, domain)
	for _, old := range []string{"1.3.1", "1.3.1b", "1.3.1c"} {
		a, err := Verify("1.3.1d", old, raw, sig, pinned)
		if err != nil || a.Version() != "1.3.1d" || !a.Required() {
			t.Fatalf("failed valid %s: %v", old, err)
		}
		if payload, err := a.ReadExecutable(bytes.NewReader(data)); err != nil || string(payload) != "MZ-test-only" {
			t.Fatalf("failed signed payload: %q %v", payload, err)
		}
	}
	for _, old := range []string{"1.2.7", "1.3.0b_pb", "1.3.1d", "1.3.1e", "1.3.2", "261217_1.3.1c", "1.3.1-c", "1.3.01c"} {
		if _, err := Verify("1.3.1d", old, raw, sig, pinned); err == nil {
			t.Errorf("accepted old or incompatible lane, replay, or downgrade: %s", old)
		}
	}
	if _, err := Verify("1.3.1e", "1.3.1c", raw, sig, pinned); err == nil {
		t.Error("accepted release tag mismatch")
	}
}

func TestSignatureAndArchiveRejection(t *testing.T) {
	data := pack(t, executable, 0644, false)
	m := fixture(data, "1.3.1d")
	raw, sig := sign(m, domain)
	_, wrong := sign(m, "different protocol\x00")
	if _, err := Verify(m.Version, "1.3.1c", raw, wrong, pinned); err == nil {
		t.Error("accepted other signature domain")
	}
	foreign := make(ed25519.PublicKey, ed25519.PublicKeySize)
	if _, err := Verify(m.Version, "1.3.1c", raw, sig, foreign); err == nil {
		t.Error("accepted other key")
	}
	modified := bytes.ReplaceAll(raw, []byte("true"), []byte("false"))
	if _, err := Verify(m.Version, "1.3.1c", modified, sig, pinned); err == nil {
		t.Error("accepted changed mandatory status")
	}
	repeated := append(bytes.Clone(raw[:len(raw)-1]), []byte(",\"required\":true}")...)
	duplicateSig := []byte(base64.StdEncoding.EncodeToString(ed25519.Sign(key, append([]byte(domain), repeated...))))
	if _, err := Verify(m.Version, "1.3.1c", repeated, duplicateSig, pinned); err == nil {
		t.Error("accepted duplicate manifest keys")
	}

	a, err := Verify(m.Version, "1.3.1c", raw, sig, pinned)
	if err != nil {
		t.Fatal(err)
	}
	tampered := bytes.Clone(data)
	tampered[1] ^= 1
	for _, bad := range [][]byte{data[:len(data)-1], append(bytes.Clone(data), 0), tampered} {
		if _, err := a.ReadExecutable(bytes.NewReader(bad)); err == nil {
			t.Error("accepted short, long or tampered ZIP")
		}
	}
	for _, bad := range [][]byte{
		pack(t, "../"+executable, 0644, false),
		pack(t, executable, 0644, true),
		pack(t, executable, fs.ModeSymlink|0777, false),
	} {
		m := fixture(bad, "1.3.1d")
		raw, sig := sign(m, domain)
		a, err := Verify(m.Version, "1.3.1c", raw, sig, pinned)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := a.ReadExecutable(bytes.NewReader(bad)); err == nil {
			t.Error("accepted signed traversal entry, symlink or extra file")
		}
	}
	if _, err := (Accepted{}).ReadExecutable(bytes.NewReader(data)); err == nil {
		t.Error("zero value was allowed to stage")
	}
}

func TestSelectRelease(t *testing.T) {
	release := func(tag string, draft, pre bool, fakeAssets bool) map[string]any {
		manifest, sig := manifestFile, signatureFile
		if fakeAssets {
			manifest, sig = "update.json", "update.sig"
		}
		return map[string]any{"tag_name":tag, "draft":draft, "prerelease":pre, "assets":[]map[string]any{
			{"name":archiveName(tag),"state":"uploaded","size":110},
			{"name":manifest,"state":"uploaded","size":220},
			{"name":sig,"state":"uploaded","size":88},
		}}
	}
	dup := release("1.3.1e", false, false, false)
	assets := dup["assets"].([]map[string]any)
	dup["assets"] = append(assets, assets[2])
	raw, err := json.Marshal([]any{
		release("1.2.7", false, false, false),
		release("1.3.1b", false, false, false),
		release("1.3.1f", false, false, true),
		release("1.3.1g", true, false, false),
		release("1.3.1h", false, true, false),
		release("1.3.1i_pb", false, false, false),
		release("1.3.1d", false, false, false),
		dup,
	})
	if err != nil { t.Fatal(err) }
	o, ok, err := SelectRelease(raw, "1.3.1c")
	if err != nil || !ok || o.Tag != "1.3.1d" || o.Manifest != manifestFile {
		t.Fatalf("wrong offer: %+v %v %v", o, ok, err)
	}
	if _, ok, err := SelectRelease(raw, "1.3.1d"); err != nil || ok {
		t.Fatalf("replayed offer: %v %v", ok, err)
	}
}
