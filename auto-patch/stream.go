// This file is copied into the generated installer by prepare.py.
package main

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"time"
)

type assetDownload func(string, string, manifest, func(int64, int64), func()) error

// Stream the signed payload to an exclusive temporary file. Do not allocate
// the entire installer in memory and do not admit an unverified stage.
func downloadAsset(rawURL, path string, m manifest, progress func(int64, int64), verifying func()) error {
	req, e := http.NewRequest(http.MethodGet, rawURL, nil)
	if e != nil {
		return e
	}
	if !trustedUpdateURL(req.URL) || m.Size <= 0 || m.Size > maxUpdate {
		return errors.New("untrusted update URL or size")
	}
	req.Header.Set("User-Agent", "Hwigoat-Rust-Update/"+version)
	req.Header.Set("Accept-Encoding", "identity")
	c := *updateClient
	c.Timeout = 25 * time.Minute // independent of metadata's short timeout
	r, e := c.Do(req)
	if e != nil {
		return e
	}
	defer r.Body.Close()
	if r.StatusCode != http.StatusOK {
		return fmt.Errorf("update server HTTP %d", r.StatusCode)
	}
	return storeAsset(r.Body, r.ContentLength, path, m, progress, verifying)
}

type assetCounter struct {
	writer          io.Writer
	total, received int64
	last            time.Time
	progress        func(int64, int64)
}

func (c *assetCounter) Write(b []byte) (int, error) {
	n, e := c.writer.Write(b)
	c.received += int64(n)
	now := time.Now()
	if c.received <= c.total && (c.last.IsZero() || now.Sub(c.last) >= 500*time.Millisecond) {
		c.progress(c.received, c.total)
		c.last = now
	}
	return n, e
}
func storeAsset(body io.Reader, length int64, path string, m manifest, progress func(int64, int64), verifying func()) (err error) {
	if m.Size <= 0 || m.Size > maxUpdate || (length >= 0 && length != m.Size) {
		return errors.New("update size header mismatch")
	}
	f, e := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0700)
	if e != nil {
		return e
	}
	defer func() {
		_ = f.Close()
		if err != nil {
			_ = os.Remove(path)
		}
	}()
	sum := sha256.New()
	c := &assetCounter{writer: io.MultiWriter(f, sum), total: m.Size, progress: progress}
	progress(0, m.Size)
	if _, e = io.CopyBuffer(c, io.LimitReader(body, m.Size+1), make([]byte, 128*1024)); e != nil {
		return e
	}
	if c.received != m.Size {
		return errors.New("incomplete or oversized update")
	}
	progress(m.Size, m.Size)
	verifying()
	if hex.EncodeToString(sum.Sum(nil)) != m.SHA256 {
		return errors.New("update SHA-256 mismatch")
	}
	if e = f.Sync(); e != nil {
		return e
	}
	return f.Close()
}
