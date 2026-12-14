package main

// Test-only transport. Run the original generated prepareUpgrade against
// the actual release listing plus the proposed entry, from a nonexistent queue.
// No changes to the installed updater, system proxy, TLS roots, or host names.
import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestEmptyQueue(t *testing.T) {
	root := os.Getenv("LAB_ROOT")
	dir := os.Getenv("LAB_OFFER")
	if root == "" || dir == "" {
		t.Skip("Windows protocol fixture")
	}
	updatePublicKey = os.Getenv("UPDATE_PUBLIC_KEY")
	key, e := trustedKey()
	if e != nil {
		t.Fatal(e)
	}
	id := "261214_1.2.6"
	if _, e = os.Lstat(filepath.Join(root, "pending-update")); !os.IsNotExist(e) {
		t.Fatal("not an empty queue")
	}
	live, e := os.ReadFile(filepath.Join(dir, "listing.json"))
	if e != nil {
		t.Fatal(e)
	}
	var rows []json.RawMessage
	if e = json.Unmarshal(live, &rows); e != nil {
		t.Fatal(e)
	}
	files := map[string]bool{"update.json": true, "update.sig": true, installerName(id): true}
	record := json.RawMessage(fmt.Sprintf(`{"tag_name":"%s","draft":false,"prerelease":false,"assets":[{"name":"update.json"},{"name":"update.sig"},{"name":"%s"}]}`, id, installerName(id)))
	rows = append([]json.RawMessage{record}, rows...)
	if len(rows) > 30 {
		rows = rows[:30]
	}
	endpoint := releaseBase + id + "/"
	ts := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/listing" {
			json.NewEncoder(w).Encode(rows)
			return
		}
		name := strings.TrimPrefix(r.URL.Path, "/")
		if files[name] {
			http.ServeFile(w, r, filepath.Join(dir, name))
			return
		}
		http.NotFound(w, r)
	}))
	defer ts.Close()
	requests := 0
	fetch := func(u string, n int64) ([]byte, error) {
		parsed, err := url.Parse(u)
		if err != nil || !trustedUpdateURL(parsed) {
			t.Fatal("untrusted URI")
		}
		var resource string
		if u == releaseAPI {
			resource = "listing"
		} else if strings.HasPrefix(u, endpoint) && files[strings.TrimPrefix(u, endpoint)] {
			resource = strings.TrimPrefix(u, endpoint)
		} else if os.Getenv("LAB_PREVIOUS") == "124" {
			return nil, fmt.Errorf("old tag selected: %s", u)
		} else {
			t.Fatalf("unexpected fetch %s", u)
		}
		requests++
		rsp, err := ts.Client().Get(ts.URL + "/" + resource)
		if err != nil {
			return nil, err
		}
		defer rsp.Body.Close()
		b, err := io.ReadAll(io.LimitReader(rsp.Body, n+1))
		if rsp.StatusCode != 200 || int64(len(b)) > n {
			t.Fatal("invalid fixture response")
		}
		return b, err
	}
	m, e := prepareUpgrade(root, key, fetch, func(string, string, string) {})
	if os.Getenv("LAB_PREVIOUS") == "124" {
		if requests != 1 || m.Version == id || (e != nil && !strings.Contains(e.Error(), "old tag selected")) {
			t.Fatal("unexpected legacy path", m, e)
		}
		t.Log("1.2.4 does not fetch candidate", e)
		return
	}
	if e != nil || m.Version != id || requests != 4 {
		t.Fatal(m, e, requests)
	}
	got, p, e := pending(root, key, installedVersion(root))
	if e != nil || got != m || verifyHash(p, m.SHA256) != nil {
		t.Fatal("unsigned queue")
	}
	t.Log("PASS fresh protocol discovery, signature, bounded TLS transfer, digest and queue", m.Version, m.SHA256)
}
