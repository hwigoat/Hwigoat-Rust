//go:build hwigoat_beta_fixture && windows && amd64

package main

import (
	"strings"
	"testing"
)

func TestDecodeExactBetaReadiness(t *testing.T) {
	nonce := strings.Repeat("3", 32)
	good := "HWIGOAT-NEXT-BETA-READY/1 " + nonce + " " + tag + " " + appID + " 4352\n"
	if hwnd, err := decode(good, nonce); err != nil || hwnd != 4352 {
		t.Fatalf("valid readiness refused: %d %v", hwnd, err)
	}
	for _, line := range []string{
		strings.Replace(good, nonce, strings.Repeat("4", 32), 1),
		strings.Replace(good, tag, "1.3.2", 1),
		strings.Replace(good, appID, "Hwigoat.TheNext.131WebView2", 1),
		strings.Replace(good, "4352", "04352", 1),
		strings.Replace(good, "4352", "0", 1),
		strings.Replace(good, "4352", "4352 extras", 1),
		strings.TrimSuffix(good, "\n"),
	} {
		if _, err := decode(line, nonce); err == nil {
			t.Fatal("accepted malformed or foreign readiness")
		}
	}
}
