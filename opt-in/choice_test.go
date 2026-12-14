package main

import (
	"crypto/ed25519"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"strings"
	"testing"
)

func TestNextDefaultAndReplay(t *testing.T) {
	root := t.TempDir()
	if _, ok := releaseTagVersion(tagNext); ok {
		t.Fatal("manual tag crossed stable parser")
	}
	id, ok := releaseTagVersion("v" + deploymentID)
	if !ok || !newer(id, stockID) || newer(stockID, id) {
		t.Fatal("bridge delivery order")
	}
	pub, priv, _ := ed25519.GenerateKey(nil)
	got := 0
	_, e := prepareUpgrade(root, pub, func(u string, _ int64) ([]byte, error) {
		got++
		if u != releaseAPI {
			t.Fatal("unexpected beta download")
		}
		return []byte(`[{"tag_name":"1.3.0_pb"},{"tag_name":"v1.3.0","prerelease":true,"assets":[{"name":"update.json"},{"name":"update.sig"},{"name":"Hwigoat_Rust_Setup_v1.3.0_x64.exe"}]}]`), nil
	}, func(string, string, string) {})
	if e != nil || got != 1 {
		t.Fatal(e, got)
	}
	sig := base64.StdEncoding.EncodeToString(ed25519.Sign(priv, []byte(descriptor())))
	if authentic(pub, sig) != nil || authentic(pub, sig+"A") == nil {
		t.Fatal("bad signature gate")
	}
	bad, _, _ := ed25519.GenerateKey(nil)
	if authentic(bad, sig) == nil {
		t.Fatal("foreign key")
	}
	for _, v := range []string{stockID, deploymentID, nextID, "1.3.1"} {
		if writeInstalledVersion(root, v) != nil || (eligible(root) == nil) != (v == deploymentID) {
			t.Fatal("replay", v)
		}
	}
}
func TestNextMetadata(t *testing.T) {
	b, e := migrate([]byte(`{"windows":[{"tabs":[{"url":"https://example.org/","title":"A"},{"url":"https://example.org/oauth?code=x","title":"secret"}],"active":1}],"light":true,"cookies":["secret"],"saved_passwords":["secret"],"auto_update":true}`))
	var s session
	if e != nil || json.Unmarshal(b, &s) != nil || !s.Restore || !s.Light || s.AutoUpdate || len(s.Tabs) != 1 || s.Active != 0 || strings.Contains(string(b), "secret") {
		t.Fatal("unsafe migration", e)
	}
	for _, v := range []string{"..", "../x", "/x", "file:stream", "A\\B", "locales/../test", "CON", "a."} {
		if _, e := member(strings.TrimSuffix(archiveName, ".zip") + "/" + v); e == nil && v != "CON" {
			t.Fatal(fmt.Sprint("unsafe member ", v))
		}
	}
}

// The generated update.go and upgrade_123.go are unchanged from the public
// selector. Exercise that parser with its actual installed-version floor.
func TestPublishedSelectorDiscovery(t *testing.T) {
	const current = "261214_1.2.6"
	for _, tc := range []struct {
		tag                      string
		parsed, newerThanCurrent bool
	}{
		{"1.2.6a", false, false}, {"1.2.6b", false, false}, {"1.2.7", false, false},
		{"1.2.6.1", false, false}, {"1.3.0b_pb", false, false}, {"1.3.0", false, false},
		{"v1.2.6a", false, false}, {"v1.2.6.1", true, false}, {"v1.2.7", true, true},
		{current, true, false},
	} {
		id, ok := releaseTagVersion(tc.tag)
		higher := ok && newer(id, current)
		if ok != tc.parsed || higher != tc.newerThanCurrent {
			t.Fatalf("unexpected discovery %s %s %v", tc.tag, id, higher)
		}
		t.Logf("installed=%s tag=%s parsed=%t higher=%t", current, tc.tag, ok, higher)
	}
}
