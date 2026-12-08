// Package servicing defines the signed envelope for a future installed CEF
// update. It neither fetches nor activates a package.
package servicing

import (
	"bytes"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"strconv"
	"strings"
	"time"
)

const (
	channel       = "cef-installed-win64-v1"
	domain        = "HwigoatRust installed CEF update v1\x00"
	manifestLimit = 8 << 10
	archiveLimit  = 384 << 20
)

type Manifest struct {
	Channel string `json:"channel"`
	Version string `json:"version"`
	Archive string `json:"archive"`
	Size    int64  `json:"size"`
	SHA256  string `json:"sha256"`
}

// Accepted values must be returned by Verify, not read from the updater's
// UI status, a URL supplied by a page, or the version name on an asset.
type Accepted struct{ manifest Manifest }

func (a Accepted) Manifest() Manifest { return a.manifest }

// Compare the explicit core version first; dates and same-day patch
// suffixes never let an older core replace a newer browser.
type releaseOrder [6]int

var minimumCEF = releaseOrder{1, 3, 0}

func version(raw string) (releaseOrder, error) {
	var out releaseOrder
	bad := errors.New("invalid installed CEF version")
	if date, tail, dated := strings.Cut(raw, "_"); dated {
		if len(date) != 6 {
			return out, bad
		}
		for _, c := range date {
			if c < '0' || c > '9' {
				return out, bad
			}
		}
		if _, err := time.Parse("20060102", "20"+date); err != nil {
			return out, bad
		}
		out[3], _ = strconv.Atoi(date)
		raw = tail
		if strings.HasSuffix(raw, "b") {
			out[5] = 1
			raw = strings.TrimSuffix(raw, "b")
		}
	}
	parts := strings.Split(raw, ".")
	if (len(parts) != 3 && len(parts) != 4) || (len(parts) != 3 && out[5] != 0) {
		return out, bad
	}
	for i, part := range parts {
		if len(part) == 0 || len(part) > 6 || (len(part) > 1 && part[0] == '0') {
			return out, bad
		}
		for _, c := range part {
			if c < '0' || c > '9' {
				return out, bad
			}
		}
		n, err := strconv.Atoi(part)
		if err != nil {
			return out, bad
		}
		if i < 3 {
			out[i] = n
		} else {
			if n == 0 {
				return out, bad
			}
			out[4] = n
		}
	}
	return out, nil
}

func orderedAfter(next, current releaseOrder) bool {
	for i := range next {
		if next[i] != current[i] {
			return next[i] > current[i]
		}
	}
	return false
}

// Verify authenticates the exact bytes with the application's pinned key.
// A full installed CEF package has a separate signature domain and file
// name from the 1.2.x installer and the side-by-side preview.
func Verify(data, signature []byte, key ed25519.PublicKey, current string) (Accepted, error) {
	if len(data) == 0 || len(data) > manifestLimit ||
		len(signature) != base64.StdEncoding.EncodedLen(ed25519.SignatureSize) ||
		len(key) != ed25519.PublicKeySize {
		return Accepted{}, errors.New("invalid installed CEF envelope size")
	}
	sig, err := base64.StdEncoding.Strict().DecodeString(string(signature))
	if err != nil || base64.StdEncoding.EncodeToString(sig) != string(signature) ||
		!ed25519.Verify(key, append([]byte(domain), data...), sig) {
		return Accepted{}, errors.New("invalid installed CEF signature")
	}
	var m Manifest
	if err := json.Unmarshal(data, &m); err != nil {
		return Accepted{}, errors.New("invalid installed CEF manifest")
	}
	// A single wire representation rejects ambiguities including duplicate
	// or unknown fields. The production packer must emit this representation.
	canonical, err := json.Marshal(m)
	if err != nil || !bytes.Equal(canonical, data) {
		return Accepted{}, errors.New("noncanonical installed CEF manifest")
	}
	next, nextErr := version(m.Version)
	floor, floorErr := version(current)
	digest, digestErr := hex.DecodeString(m.SHA256)
	if nextErr != nil || floorErr != nil || orderedAfter(minimumCEF, floor) || !orderedAfter(next, floor) ||
		m.Channel != channel || m.Archive != successorArchive(m.Version) ||
		m.Size <= 0 || m.Size > archiveLimit || digestErr != nil ||
		len(digest) != sha256.Size || hex.EncodeToString(digest) != m.SHA256 {
		return Accepted{}, errors.New("invalid or stale installed CEF manifest fields")
	}
	return Accepted{manifest: m}, nil
}

// VerifyArchive consumes at most one byte beyond the signed size and rejects
// truncation, trailing data and corruption. The install transaction must
// still verify the ZIP allowlist and the staged files before any activation.
func (a Accepted) VerifyArchive(r io.Reader) error {
	if r == nil || a.manifest.Size <= 0 || a.manifest.Size > archiveLimit {
		return errors.New("no verified installed CEF envelope")
	}
	hash := sha256.New()
	n, err := io.Copy(hash, io.LimitReader(r, a.manifest.Size+1))
	if err != nil || n != a.manifest.Size ||
		hex.EncodeToString(hash.Sum(nil)) != a.manifest.SHA256 {
		return errors.New("installed CEF archive differs from signed metadata")
	}
	return nil
}
