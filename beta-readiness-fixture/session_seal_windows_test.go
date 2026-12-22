//go:build hwigoat_beta_fixture && windows && amd64

package main

import(
	"archive/zip"
	"bytes"
	"crypto/ed25519"
	"crypto/rand"
	"encoding/base64"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

// Build an ephemeral, nonproduction fixture receipt in the disposable CI
// runner. Only its public key is written; the secret never leaves this test.
func TestSealSessionFixture(t *testing.T) {
	src, out := os.Getenv("HWIGOAT_FIXTURE_SEAL_INPUT"), os.Getenv("HWIGOAT_FIXTURE_SEAL_OUTPUT")
	if src == "" || out == "" {t.Skip("fixture assembly is not requested")}
	if filepath.Base(src) != exeName {t.Fatal("unexpected fixture path")}
	payload, err := readBounded(src, maxPayload)
	if err != nil {t.Fatal(err)}
	var b bytes.Buffer
	z := zip.NewWriter(&b)
	f, err := z.Create(exeName)
	if err != nil {t.Fatal(err)}
	if _, err := f.Write(payload); err != nil {t.Fatal(err)}
	if err := z.Close(); err != nil {t.Fatal(err)}
	a := b.Bytes()
	if len(a) > maxPayload {t.Fatal("bundle limit")}
	raw, err := json.Marshal(sessionReceipt{sessionLane, tag, len(a), digestBytes(a), digestBytes(payload)})
	if err != nil {t.Fatal(err)}
	pub, key, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {t.Fatal(err)}
	sig := ed25519.Sign(key, append([]byte(sessionDomain), raw...))
	for _, files := range []struct{name string; body []byte}{
		{"beta.zip", a}, {"receipt.json", raw}, {"receipt.sig", sig}, {"public.txt", []byte(base64.StdEncoding.EncodeToString(pub))},
	} {
		if err := os.WriteFile(filepath.Join(out, files.name), files.body, 0600); err != nil {t.Fatal(err)}
	}
}
