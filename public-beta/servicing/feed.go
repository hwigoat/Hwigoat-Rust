package servicing

import (
	"context"
	"crypto/ed25519"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

const (
	releasesAPI        = "https://api.github.com/repos/hwigoat/Hwigoat-Rust/releases"
	assetsURL          = "https://github.com/hwigoat/Hwigoat-Rust/releases/download/"
	installedManifest  = "cef-installed-update.json"
	installedSignature = "cef-installed-update.sig"
	releaseLimit       = 2 << 20
)

type publicRelease struct {
	Tag    string `json:"tag_name"`
	Draft  *bool  `json:"draft"`
	Assets []struct {
		Name  string `json:"name"`
		State string `json:"state"`
		Size  int64  `json:"size"`
	} `json:"assets"`
}

func initialFeedURL(raw string) (kind string, err error) {
	u, err := url.Parse(raw)
	if err != nil || u.Scheme != "https" || u.User != nil || u.Fragment != "" {
		return "", errors.New("invalid fixed feed URL")
	}
	switch u.Host {
	case "api.github.com":
		return "api", nil
	case "github.com":
		return "asset", nil
	default:
		return "", errors.New("untrusted feed host")
	}
}

func allowedFeedRedirect(req *http.Request, history []*http.Request) error {
	if len(history) == 0 || len(history) > 3 || req.URL.Scheme != "https" || req.URL.User != nil ||
		req.URL.Host != "release-assets.githubusercontent.com" || req.URL.Fragment != "" {
		return errors.New("untrusted release asset redirect")
	}
	// The public API is pinned. Only public binary asset requests can
	// redirect to the GitHub asset host; never send a referrer or credentials.
	if history[0].URL.Host != "github.com" {
		return errors.New("unexpected release API redirect")
	}
	req.Header.Del("Referer")
	req.Header.Del("Authorization")
	req.Header.Del("Cookie")
	return nil
}

type Feed struct {
	// Deliberately private: only tests replace the transport.
	client *http.Client
}

func NewFeed() *Feed {
	return &Feed{client: &http.Client{Timeout: 10 * time.Minute, CheckRedirect: allowedFeedRedirect}}
}

func (f *Feed) request(ctx context.Context, raw string) (*http.Response, error) {
	kind, err := initialFeedURL(raw)
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, raw, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Cache-Control", "no-cache")
	req.Header.Set("Pragma", "no-cache")
	if kind == "api" {
		req.Header.Set("Accept", "application/vnd.github+json")
		req.Header.Set("X-GitHub-Api-Version", "2022-11-28")
	} else {
		req.Header.Set("Accept-Encoding", "identity")
	}
	res, err := f.client.Do(req)
	if err != nil {
		return nil, errors.New("release request unavailable")
	}
	return res, nil
}

func (f *Feed) small(ctx context.Context, raw string, limit int64) ([]byte, bool, error) {
	ctx, cancel := context.WithTimeout(ctx, 20*time.Second)
	defer cancel()
	res, err := f.request(ctx, raw)
	if err != nil {
		return nil, false, err
	}
	defer res.Body.Close()
	if res.StatusCode == http.StatusNotFound || res.StatusCode == http.StatusGone {
		return nil, false, nil
	}
	if res.StatusCode != http.StatusOK || res.ContentLength > limit {
		return nil, false, fmt.Errorf("invalid release metadata response (%d)", res.StatusCode)
	}
	data, err := io.ReadAll(io.LimitReader(res.Body, limit+1))
	if err != nil || int64(len(data)) > limit {
		return nil, false, errors.New("release metadata read failed")
	}
	return data, true, nil
}

// Dated tags are literal deployment IDs. Numeric tags keep the existing
// v prefix. Require one canonical tag for discovery, download and withdrawal.
func successorTag(v string) string {
	if strings.Contains(v, "_") {
		return v
	}
	return "v" + v
}

func successorArchive(v string) string { return "Hwigoat_Rust_CEF_Installed_v" + v + "_x64.zip" }

func (rel publicRelease) assetSize(name string, max int64) (int64, bool) {
	var size int64
	for _, a := range rel.Assets {
		if a.Name != name {
			continue
		}
		if size != 0 || a.State != "uploaded" || a.Size <= 0 || a.Size > max {
			return 0, false
		}
		size = a.Size
	}
	return size, size != 0
}

func (rel publicRelease) offer(v string) bool {
	if rel.Tag != successorTag(v) || rel.Draft == nil || *rel.Draft {
		return false
	}
	_, zip := rel.assetSize(successorArchive(v), archiveLimit)
	_, manifest := rel.assetSize(installedManifest, manifestLimit)
	sig, ok := rel.assetSize(installedSignature, int64(base64.StdEncoding.EncodedLen(ed25519.SignatureSize)))
	return zip && manifest && ok && sig == int64(base64.StdEncoding.EncodedLen(ed25519.SignatureSize))
}

// Lookup implements FreshLookup using only a public, exact-version tag from
// the official repository. A rate limit or transport failure is not absence.
func (f *Feed) Lookup(ctx context.Context, v string) ([]byte, []byte, bool, error) {
	raw, sig, size, ok, err := f.lookup(ctx, v)
	if err != nil || !ok {
		return raw, sig, ok, err
	}
	var m Manifest
	if json.Unmarshal(raw, &m) != nil || m.Version != v || m.Size != size {
		return nil, nil, false, errors.New("release listing does not match staged update")
	}
	return raw, sig, true, nil
}

func (f *Feed) lookup(ctx context.Context, v string) ([]byte, []byte, int64, bool, error) {
	if _, err := version(v); err != nil {
		return nil, nil, 0, false, err
	}
	raw, ok, err := f.small(ctx, releasesAPI+"/tags/"+successorTag(v), releaseLimit)
	if err != nil || !ok {
		return nil, nil, 0, ok, err
	}
	var rel publicRelease
	if err = json.Unmarshal(raw, &rel); err != nil || rel.Draft == nil || rel.Tag != successorTag(v) {
		return nil, nil, 0, false, errors.New("invalid exact release listing")
	}
	if !rel.offer(v) {
		return nil, nil, 0, false, nil
	}
	base := assetsURL + successorTag(v) + "/"
	m, same, err := f.small(ctx, base+installedManifest, manifestLimit)
	if err != nil || !same {
		return nil, nil, 0, same, err
	}
	s, same, err := f.small(ctx, base+installedSignature, int64(base64.StdEncoding.EncodedLen(ed25519.SignatureSize)))
	if err != nil || !same {
		return nil, nil, 0, same, err
	}
	wantM, _ := rel.assetSize(installedManifest, manifestLimit)
	wantS, _ := rel.assetSize(installedSignature, int64(base64.StdEncoding.EncodedLen(ed25519.SignatureSize)))
	if int64(len(m)) != wantM || int64(len(s)) != wantS {
		return nil, nil, 0, false, errors.New("release metadata changed during lookup")
	}
	size, _ := rel.assetSize(successorArchive(v), archiveLimit)
	return m, s, size, true, nil
}

// Discover selects the newest recent public offer for the installed channel,
// then rechecks its exact tagged release and verifies the signed manifest.
// A damaged newest offer is not silently replaced with an older offer.
func (f *Feed) Discover(ctx context.Context, key ed25519.PublicKey, current string) (Accepted, bool, error) {
	floor, err := version(current)
	if err != nil || orderedAfter(minimumCEF, floor) {
		return Accepted{}, false, errors.New("unsupported installed version")
	}
	data, ok, err := f.small(ctx, releasesAPI+"?per_page=30", releaseLimit)
	if err != nil {
		return Accepted{}, false, err
	}
	if !ok {
		return Accepted{}, false, ErrFeedUnavailable
	}
	var releases []publicRelease
	if err = json.Unmarshal(data, &releases); err != nil || releases == nil || len(releases) > 30 {
		return Accepted{}, false, errors.New("invalid release list")
	}
	highest := floor
	var selected string
	for _, r := range releases {
		v := strings.TrimPrefix(r.Tag, "v")
		if r.Tag != successorTag(v) {
			continue
		}
		n, err := version(v)
		if err != nil || !orderedAfter(n, highest) || !r.offer(v) {
			continue
		}
		highest, selected = n, v
	}
	if selected == "" {
		return Accepted{}, false, nil
	}
	m, s, size, ok, err := f.lookup(ctx, selected)
	if err != nil || !ok {
		return Accepted{}, false, err
	}
	a, err := Verify(m, s, key, current)
	if err != nil {
		return Accepted{}, false, err
	}
	if a.manifest.Version != selected || a.manifest.Size != size {
		return Accepted{}, false, errors.New("release listing does not match signed update")
	}
	return a, true, nil
}

// Download only stages bytes; it cannot change the active engine. A product
// launcher must call WithFreshArchive/WithRuntimeTree before activation.
func (f *Feed) Download(ctx context.Context, a Accepted, cacheDir string) (*Staged, error) {
	m := a.manifest
	if _, err := version(m.Version); err != nil || m.Archive != successorArchive(m.Version) || m.Size <= 0 || m.Size > archiveLimit {
		return nil, errors.New("no authenticated download")
	}
	res, err := f.request(ctx, assetsURL+successorTag(m.Version)+"/"+m.Archive)
	if err != nil {
		return nil, err
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK || (res.ContentLength >= 0 && res.ContentLength != m.Size) || res.Header.Get("Content-Encoding") != "" {
		return nil, fmt.Errorf("invalid release asset response (%d)", res.StatusCode)
	}
	return Stage(cacheDir, a, res.Body)
}
