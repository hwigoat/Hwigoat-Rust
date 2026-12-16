// Package nextupdate authenticates a future Windows x64 WebView2 update.
// It is intentionally not wired into the 1.2.x, CEF, or live release feeds.
package nextupdate

import (
	"archive/zip"
	"bytes"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"strings"
)

const (
	channel      = "next-webview2-win64-v1"
	domain       = "Hwigoat The Next WebView2 update v1\x00"
	manifestMax  = 8192
	artifactMax  = 32 << 20
	executable   = "hwigoat-rust.exe"
	manifestFile = "next-webview2-update.json"
	signatureFile = "next-webview2-update.sig"
)

type releaseOrder [4]int

// Version is the literal formal tag, not Cargo's prerelease or a legacy wire ID.
func version(s string) (releaseOrder, bool) {
	var result releaseOrder
	if len(s) > 0 && s[len(s)-1] >= 'a' && s[len(s)-1] <= 'z' {
		result[3] = int(s[len(s)-1]-'a') + 1
		s = s[:len(s)-1]
	}
	parts := strings.Split(s, ".")
	if len(parts) != 3 {
		return result, false
	}
	for i, p := range parts {
		if len(p) == 0 || len(p) > 6 || (len(p) > 1 && p[0] == '0') {
			return result, false
		}
		for _, c := range p {
			if c < '0' || c > '9' {
				return result, false
			}
			result[i] = result[i]*10 + int(c-'0')
		}
	}
	return result, true
}

func newer(a, b releaseOrder) bool {
	for i := range a {
		if a[i] != b[i] {
			return a[i] > b[i]
		}
	}
	return false
}

func archiveName(tag string) string {
	return "Hwigoat-The-Next-" + tag + "-Windows-x64.zip"
}

type manifest struct {
	Channel  string `json:"channel"`
	Version  string `json:"version"`
	Archive  string `json:"archive"`
	Size     int64  `json:"size"`
	SHA256   string `json:"sha256"`
	Required bool   `json:"required"`
}

// Accepted holds metadata only after signature, channel and ordering checks.
// The zero value cannot stage an executable.
type Accepted struct {
	verified bool
	info manifest
}

func (a Accepted) Version() string { return a.info.Version }

// Required means schedule at a safe close, not interrupt a running browser.
func (a Accepted) Required() bool { return a.verified && a.info.Required }

// Verify is deliberately transport-independent. Call with the literal formal
// tag and the public key embedded by the installer, never a key from the feed.
// Manifest bytes must equal the compact JSON encoding in field order above.
func Verify(tag, installed string, raw, rawSignature []byte, pinned ed25519.PublicKey) (Accepted, error) {
	next, nextOK := version(tag)
	current, currentOK := version(installed)
	if !nextOK || !currentOK || newer(releaseOrder{1,3,1,0}, current) || !newer(next, current) {
		return Accepted{}, errors.New("invalid, old or replayed WebView2 update version")
	}
	return verifyExact(tag, raw, rawSignature, pinned)
}

// verifyExact authenticates a previously authorized local slot; callers must
// enforce delivery ordering or use the explicit recovery path before launch.
func verifyExact(tag string, raw, rawSignature []byte, pinned ed25519.PublicKey) (Accepted, error) {
	if v, ok := version(tag); !ok || newer(releaseOrder{1,3,1,0}, v) {
		return Accepted{}, errors.New("invalid exact WebView2 tag")
	}
	if len(raw) == 0 || len(raw) > manifestMax || len(rawSignature) != base64.StdEncoding.EncodedLen(ed25519.SignatureSize) || len(pinned) != ed25519.PublicKeySize {
		return Accepted{}, errors.New("invalid signed manifest size or trusted key")
	}
	signature, err := base64.StdEncoding.Strict().DecodeString(string(rawSignature))
	if err != nil || base64.StdEncoding.EncodeToString(signature) != string(rawSignature) || !ed25519.Verify(pinned, append([]byte(domain), raw...), signature) {
		return Accepted{}, errors.New("WebView2 manifest signature invalid")
	}
	var m manifest
	if err := json.Unmarshal(raw, &m); err != nil {
		return Accepted{}, errors.New("invalid manifest JSON")
	}
	canonical, err := json.Marshal(m)
	if err != nil || !bytes.Equal(canonical, raw) {
		return Accepted{}, errors.New("noncanonical manifest JSON")
	}
	digest, err := hex.DecodeString(m.SHA256)
	if m.Channel != channel || m.Version != tag || m.Archive != archiveName(tag) || m.Size <= 0 || m.Size > artifactMax || err != nil || len(digest) != sha256.Size || strings.ToLower(m.SHA256) != m.SHA256 {
		return Accepted{}, errors.New("manifest channel, tag, archive, size or hash mismatch")
	}
	return Accepted{true, m}, nil
}

// ReadExecutable verifies the entire ZIP and returns only the bounded, regular
// browser executable. It never extracts paths or writes/launches anything.
func (a Accepted) ReadExecutable(r io.Reader) ([]byte, error) {
	if !a.verified || r == nil {
		return nil, errors.New("missing verified manifest or artifact")
	}
	data, err := io.ReadAll(io.LimitReader(r, a.info.Size+1))
	if err != nil {
		return nil, fmt.Errorf("read archive: %w", err)
	}
	if int64(len(data)) != a.info.Size {
		return nil, errors.New("archive size mismatch")
	}
	hash := sha256.Sum256(data)
	if hex.EncodeToString(hash[:]) != a.info.SHA256 {
		return nil, errors.New("archive hash mismatch")
	}
	z, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil || len(z.File) != 1 {
		return nil, errors.New("expected exactly one ZIP entry")
	}
	f := z.File[0]
	if f.Name != executable || !f.Mode().IsRegular() || f.UncompressedSize64 < 2 || f.UncompressedSize64 > artifactMax {
		return nil, errors.New("invalid browser executable ZIP entry")
	}
	stream, err := f.Open()
	if err != nil {
		return nil, err
	}
	defer stream.Close()
	payload, err := io.ReadAll(io.LimitReader(stream, int64(f.UncompressedSize64)+1))
	if err != nil || uint64(len(payload)) != f.UncompressedSize64 || !bytes.HasPrefix(payload, []byte("MZ")) {
		return nil, errors.New("invalid browser executable bytes")
	}
	return payload, nil
}

// ReleaseOffer selects the same formal candidate format used by Verify. It is
// metadata only; it cannot authorize download or installation by itself.
type ReleaseOffer struct {
	Tag string
	Archive string
	Manifest string
	Signature string
}

// SelectRelease reads bounded GitHub REST metadata and returns the newest formal
// release above installed that contains a complete, uploaded asset set.
func SelectRelease(raw []byte, installed string) (ReleaseOffer, bool, error) {
	type asset struct {
		Name string `json:"name"`
		State string `json:"state"`
		Size int64 `json:"size"`
	}
	type release struct {
		Tag string `json:"tag_name"`
		Draft *bool `json:"draft"`
		Prerelease *bool `json:"prerelease"`
		Assets []asset `json:"assets"`
	}
	cur, ok := version(installed)
	if !ok || newer(releaseOrder{1,3,1,0}, cur) || len(raw) == 0 || len(raw) > (2<<20) {
		return ReleaseOffer{}, false, errors.New("invalid Next version or release list")
	}
	var releases []release
	if err := json.Unmarshal(raw, &releases); err != nil || releases == nil || len(releases) > 30 {
		return ReleaseOffer{}, false, errors.New("invalid Next release list")
	}
	var best ReleaseOffer
	for _, r := range releases {
		v, ok := version(r.Tag)
		if !ok || !newer(v, cur) || r.Draft == nil || *r.Draft || r.Prerelease == nil || *r.Prerelease {
			continue
		}
		names := map[string]int64{archiveName(r.Tag): artifactMax, manifestFile: manifestMax, signatureFile: int64(base64.StdEncoding.EncodedLen(ed25519.SignatureSize))}
		seen := make(map[string]bool, len(names))
		valid := true
		for _, a := range r.Assets {
			max, needed := names[a.Name]
			if !needed {
				continue
			}
			if seen[a.Name] || a.State != "uploaded" || a.Size <= 0 || a.Size > max || (a.Name == signatureFile && a.Size != max) {
				valid = false
				break
			}
			seen[a.Name] = true
		}
		if !valid || len(seen) != len(names) {
			continue
		}
		cur = v
		best = ReleaseOffer{r.Tag, archiveName(r.Tag), manifestFile, signatureFile}
	}
	return best, best.Tag != "", nil
}
