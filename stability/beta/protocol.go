// Independent beta trust domain. No stable fallback, version rewriting,
// file paths from manifests, command-line overrides or arbitrary endpoints.
package main

import (
	"archive/zip"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
)

const (
	old           = "1.3.0b_pb"
	channel       = "hwigoat-next/windows-x64/public-beta/v1"
	metadata      = "next-beta.json"
	signature     = "next-beta.sig"
	legacyProfile = "HwigoatRust-Cef-1.3.0-PublicBeta"
	appName       = "HwigoatRustCef.exe"
	limit         = 384 << 20
)

var publicKey string // embedded from the stable updater's production key
var version = regexp.MustCompile("^1[.]3[.]([1-9][0-9]{0,3})([a-z]?)_pb$")
var hash = regexp.MustCompile("^[0-9a-f]{64}$")
var join = filepath.Join

func order(s string) int {
	if s == old {
		return 0
	}
	v := version.FindStringSubmatch(s)
	if v == nil {
		return -1
	}
	n, _ := strconv.Atoi(v[1])
	if v[2] != "" {
		return n*27 + int(v[2][0]-'a') + 1
	}
	return n * 27
}
func stem(tag string) string {
	return "Hwigoat-The-Next-" + strings.TrimSuffix(tag, "_pb") + "-pb-Windows-x64"
}

type manifest struct {
	Channel, Tag, Source, SHA256, Bootstrap string
	Size                                    int64
}

func authenticate(raw, sig []byte) (manifest, error) {
	var m manifest
	key, e := base64.StdEncoding.Strict().DecodeString(publicKey)
	if e != nil || len(key) != ed25519.PublicKeySize || !ed25519.Verify(key, raw, sig) {
		return m, errors.New("signature")
	}
	if json.Unmarshal(raw, &m) != nil || m.Channel != channel || order(m.Tag) <= 0 || m.Size <= 0 || m.Size > limit || !hash.MatchString(m.SHA256) || !hash.MatchString(m.Bootstrap) || !regexp.MustCompile("^[0-9a-f]{40}$").MatchString(m.Source) {
		return m, errors.New("metadata")
	}
	canonical, _ := json.Marshal(m)
	if string(canonical) != string(raw) {
		return m, errors.New("noncanonical metadata")
	}
	return m, nil
}

type release struct {
	Tag        string "json:\"tag_name\""
	Draft      *bool
	Prerelease *bool
	Assets     []struct {
		Name, State string
		Size        int64
	}
}

func discover(b []byte, current string) (string, error) {
	var releases []release
	if order(current) < 0 || json.Unmarshal(b, &releases) != nil || releases == nil {
		return "", errors.New("release index")
	}
	best := current
	for _, r := range releases {
		if r.Draft == nil || *r.Draft || r.Prerelease == nil || !*r.Prerelease || order(r.Tag) <= order(best) {
			continue
		}
		needed := map[string]int{metadata: 0, signature: 0, stem(r.Tag) + ".zip": 0}
		for _, a := range r.Assets {
			if _, ok := needed[a.Name]; ok && a.State == "uploaded" && a.Size > 0 {
				needed[a.Name]++
			}
		}
		valid := true
		for _, n := range needed {
			valid = valid && n == 1
		}
		if valid {
			best = r.Tag
		}
	}
	if best == current {
		return "", nil
	}
	return best, nil
}
func request(tag, name string) (io.ReadCloser, error) {
	const repo = "hwigoat/Hwigoat-Rust"
	target := "https://api.github.com/repos/" + repo + "/releases?per_page=30"
	if tag != "" {
		if order(tag) < 1 || (name != metadata && name != signature && name != stem(tag)+".zip") {
			return nil, errors.New("target")
		}
		target = "https://github.com/" + repo + "/releases/download/" + tag + "/" + name
	}
	c := http.Client{Timeout: 8 * time.Minute, CheckRedirect: func(r *http.Request, prev []*http.Request) error {
		if len(prev) != 1 || prev[0].URL.Host != "github.com" || r.URL.Scheme != "https" || r.URL.Host != "release-assets.githubusercontent.com" || r.URL.User != nil {
			return errors.New("redirect")
		}
		r.Header.Del("Referer")
		return nil
	}}
	res, e := c.Get(target)
	if e != nil {
		return nil, errors.New("unavailable")
	}
	if res.StatusCode != 200 {
		res.Body.Close()
		return nil, errors.New("status")
	}
	return res.Body, nil
}
func readLimited(r io.ReadCloser, n int64) ([]byte, error) {
	defer r.Close()
	b, e := io.ReadAll(io.LimitReader(r, n+1))
	if e != nil || int64(len(b)) > n {
		return nil, errors.New("size")
	}
	return b, nil
}
func digest(path string) (string, error) {
	f, e := os.Open(path)
	if e != nil {
		return "", e
	}
	defer f.Close()
	h := sha256.New()
	_, e = io.Copy(h, f)
	return fmt.Sprintf("%x", h.Sum(nil)), e
}
func member(name, prefix string) bool {
	if !strings.HasPrefix(name, prefix+"/") {
		return false
	}
	rest := strings.TrimSuffix(strings.TrimPrefix(name, prefix+"/"), "/")
	return rest != "" && filepath.IsLocal(rest) && !strings.ContainsAny(rest, "\\:") &&
		filepath.ToSlash(filepath.Clean(rest)) == rest && !strings.HasPrefix(rest, "../")
}

// Both install and restart use the exact retained ZIP as the file list.
// Fail closed on extra DLLs, reparse points, missing files or changed content.
func payload(dir string, m manifest, install bool) error {
	path := join(dir, stem(m.Tag)+".zip")
	st, e := os.Lstat(path)
	if e != nil || !regular(st, false) || st.Size() != m.Size {
		return errors.New("archive size")
	}
	z, e := zip.OpenReader(path)
	if e != nil {
		return e
	}
	defer z.Close()
	if h, e := digest(path); e != nil || h != m.SHA256 {
		return errors.New("archive hash")
	}
	top := stem(m.Tag)
	root := join(dir, top)
	if install {
		if e = os.Mkdir(root, 0700); e != nil {
			return e
		}
	}
	if !plain(root, true) {
		return errors.New("root")
	}
	files := map[string]bool{}
	var total uint64
	for _, f := range z.File {
		if f.Name == top+"/" && f.FileInfo().IsDir() {
			continue
		}
		if !member(f.Name, top) || f.UncompressedSize64 > 1<<30 {
			return errors.New("entry")
		}
		total += f.UncompressedSize64
		if total > 2<<30 {
			return errors.New("expanded size")
		}
		dst := join(dir, filepath.FromSlash(f.Name))
		if f.FileInfo().IsDir() {
			continue
		}
		if !f.Mode().IsRegular() || files[strings.ToLower(dst)] {
			return errors.New("type or duplicate")
		}
		files[strings.ToLower(dst)] = true
		if install {
			if e = os.MkdirAll(filepath.Dir(dst), 0700); e != nil {
				return e
			}
		}
		if !plain(filepath.Dir(dst), true) {
			return errors.New("parent")
		}
		r, e := f.Open()
		if e != nil {
			return e
		}
		h := sha256.New()
		var out io.Writer = h
		var w *os.File
		if install {
			w, e = os.OpenFile(dst, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
			if e != nil {
				r.Close()
				return e
			}
			out = io.MultiWriter(w, h)
		}
		n, e := io.Copy(out, r)
		r.Close()
		if w != nil {
			if closeErr := w.Close(); closeErr != nil {
				return closeErr
			}
		}
		if e != nil || uint64(n) != f.UncompressedSize64 || !plain(dst, false) {
			return errors.New("extraction")
		}
		if got, e := digest(dst); e != nil || got != fmt.Sprintf("%x", h.Sum(nil)) {
			return errors.New("file hash")
		}
	}
	e = filepath.Walk(root, func(path string, info os.FileInfo, e error) error {
		if e != nil || !regular(info, info.IsDir()) || (!info.IsDir() && !files[strings.ToLower(path)]) {
			return errors.New("unexpected entry")
		}
		return nil
	})
	if e != nil {
		return e
	}
	src, e := os.ReadFile(join(root, "SOURCE.txt"))
	if e != nil || strings.TrimSpace(string(src)) != m.Source || !plain(join(root, appName), false) {
		return errors.New("provenance")
	}
	return nil
}
