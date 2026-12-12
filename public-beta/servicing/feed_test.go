package servicing

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"testing"
)

type feedRoundTrip func(*http.Request) (*http.Response, error)

func (fn feedRoundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return fn(r) }

func TestFeedPublicDiscoveryAndFreshActivation(t *testing.T) {
	for _, pair := range [][2]string{{"1.3.0", "1.3.0b"}, {"1.3.0b", "1.3.1"}, {"1.3.0", "1.3.1"}, {"261208_1.3.0", "261208_1.3.0b"}} {
		t.Run(pair[1], func(t *testing.T) { testFeedPublicDiscoveryAndFreshActivation(t, pair[0], pair[1]) })
	}
}

func testFeedPublicDiscoveryAndFreshActivation(t *testing.T, current, next string) {
	ctx := context.Background()
	m, key, priv, payload := testEnvelope(t)
	m.Version, m.Archive = next, successorArchive(next)
	raw := wire(m)
	sig := sign(priv, raw, domain)
	asset := func(n string, size int64) map[string]any {
		return map[string]any{"name": n, "state": "uploaded", "size": size, "browser_download_url": "https://not-trusted.invalid/"}
	}
	release := func(v string, draft bool) map[string]any {
		return map[string]any{"tag_name": successorTag(v), "draft": draft, "prerelease": false, "assets": []any{asset(successorArchive(v), m.Size), asset(installedManifest, int64(len(raw))), asset(installedSignature, int64(len(sig)))}}
	}
	encode := func(v any) []byte {
		out, err := json.Marshal(v)
		if err != nil {
			t.Fatal(err)
		}
		return out
	}
	quoted := release(m.Version, false)
	prerelease := release("1.95.0", false)
	prerelease["prerelease"] = true
	list := encode([]any{release("1.99.0", true), release("1.3.0", false), quoted,
		release("1.2.5", false), prerelease, release("1.96.0_pb", false),
		release("1.97.0_dev", false), release("v1.98.0", false)})
	mode := ""
	exactChecks := 0
	f := NewFeed()
	f.client.Transport = feedRoundTrip(func(r *http.Request) (*http.Response, error) {
		if r.Header.Get("Cache-Control") != "no-cache" || r.Header.Get("Authorization") != "" || r.Header.Get("Cookie") != "" {
			t.Fatal("unexpected feed request headers")
		}
		response := func(status int, b []byte) *http.Response {
			return &http.Response{StatusCode: status, Body: io.NopCloser(bytes.NewReader(b)), ContentLength: int64(len(b)), Header: make(http.Header), Request: r}
		}
		var b []byte
		switch r.URL.String() {
		case releasesAPI + "?per_page=30":
			b = list
		case releasesAPI + "/tags/" + successorTag(m.Version):
			exactChecks++
			switch mode {
			case "withdraw":
				return response(404, nil), nil
			case "offline":
				return response(429, nil), nil
			case "draft":
				b = encode(release(m.Version, true))
			case "prerelease":
				changed := release(m.Version, false)
				changed["prerelease"] = true
				b = encode(changed)
			default:
				b = encode(quoted)
			}
		case assetsURL + successorTag(m.Version) + "/" + installedManifest:
			b = raw
			if mode == "missing" {
				return response(404, nil), nil
			}
		case assetsURL + successorTag(m.Version) + "/" + installedSignature:
			b = sig
			if mode == "tamper-signature" {
				b = bytes.Clone(sig)
				b[0] ^= 1
			}
		case assetsURL + successorTag(m.Version) + "/" + m.Archive:
			res := response(302, nil)
			res.Header.Set("Location", "https://release-assets.githubusercontent.com/test")
			return res, nil
		case "https://release-assets.githubusercontent.com/test":
			b = payload
			if mode == "tamper-archive" {
				b = bytes.Clone(payload)
				b[0] ^= 1
			}
		default:
			t.Fatalf("untrusted or unexpected URL %s", r.URL)
		}
		return response(200, b), nil
	})
	mode = "tamper-signature"
	if _, found, err := f.Discover(ctx, key, current); found || err == nil {
		t.Fatal("accepted damaged signature")
	}
	mode = ""
	a, found, err := f.Discover(ctx, key, current)
	if !found || err != nil || a.Manifest() != m {
		t.Fatalf("candidate: %v, %v, %v", a, found, err)
	}
	mode = "tamper-archive"
	if staged, err := f.Download(ctx, a, t.TempDir()); staged != nil || err == nil {
		t.Fatal("accepted altered archive")
	}
	mode = ""
	s, err := f.Download(ctx, a, t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = s.Discard() })
	for _, tt := range []struct {
		mode string
		want error
	}{{"withdraw", ErrOfferChanged}, {"offline", ErrFeedUnavailable}, {"draft", ErrOfferChanged}, {"prerelease", ErrOfferChanged}, {"missing", ErrOfferChanged}, {"", nil}} {
		mode = tt.mode
		var ran bool
		err = s.WithFreshArchive(ctx, f.Lookup, key, current, func(Accepted, io.ReaderAt) error { ran = true; return nil })
		if !errors.Is(err, tt.want) || ran != (tt.want == nil) {
			t.Fatalf("%s: got %v ran=%v want %v", mode, err, ran, tt.want)
		}
	}
	if exactChecks != 8 {
		t.Fatalf("each discovery and activation must check the exact public tag: %d", exactChecks)
	}
}

func TestFeedRedirectNeverLeavesOfficialAssetHost(t *testing.T) {
	origin, _ := http.NewRequest("GET", assetsURL+"1.3.1/archive", nil)
	for _, tt := range []struct {
		location string
		ok       bool
	}{
		{"https://release-assets.githubusercontent.com/abc", true},
		{"http://release-assets.githubusercontent.com/abc", false},
		{"https://release-assets.githubusercontent.com:443/abc", false},
		{"https://release-assets.githubusercontent.com.invalid/abc", false},
		{"https://login@release-assets.githubusercontent.com/abc", false},
		{"https://api.github.com/repos/hwigoat/Hwigoat-Rust/releases", false},
	} {
		req, _ := http.NewRequest("GET", tt.location, nil)
		for _, h := range []string{"Cookie", "Authorization", "Referer"} {
			req.Header.Set(h, "test")
		}
		got := allowedFeedRedirect(req, []*http.Request{origin})
		if (got == nil) != tt.ok {
			t.Fatalf("%s: %v", tt.location, got)
		}
		if got == nil && len(req.Header) != 0 {
			t.Fatal("redirect retained sensitive headers")
		}
	}
}

func TestStableTagIdentity(t *testing.T) {
	for _, id := range []string{"1.3.0", "1.3.0b", "1.3.1", "261208_1.3.0"} {
		if successorTag(id) != id {
			t.Errorf("non-canonical stable tag for %q", id)
		}
	}
}
