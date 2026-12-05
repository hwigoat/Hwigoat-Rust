package main

import (
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestStreamIntegrity(t *testing.T) {
	good := strings.Repeat("engine-test", 25000)
	m := manifest{Size: int64(len(good)), SHA256: fmt.Sprintf("%x", sha256.Sum256([]byte(good)))}
	for _, tt := range []struct {
		name, body   string
		length       int64
		ok, verified bool
	}{
		{"valid", good, m.Size, true, true}, {"chunked", good, -1, true, true},
		{"wrong-header", good, m.Size - 1, false, false}, {"short", good[:len(good)-1], -1, false, false},
		{"long", good + "x", -1, false, false}, {"wrong-hash", "x" + good[1:], m.Size, false, true},
	} {
		t.Run(tt.name, func(t *testing.T) {
			stage := filepath.Join(t.TempDir(), "new.exe")
			last := int64(-1)
			verified := false
			err := storeAsset(strings.NewReader(tt.body), tt.length, stage, m, func(n, total int64) {
				if total != m.Size || n < last || n > total {
					t.Fatalf("bad progress: %d of %d", n, total)
				}
				last = n
			}, func() {
				if last != m.Size {
					t.Fatalf("verification before completion: %d", last)
				}
				verified = true
			})
			if (err == nil) != tt.ok || verified != tt.verified {
				t.Fatalf("wrong result: %v, verified %v", err, verified)
			}
			got, e := os.ReadFile(stage)
			if tt.ok && (e != nil || string(got) != good) {
				t.Fatal("expected verified payload")
			}
			if !tt.ok && !os.IsNotExist(e) {
				t.Fatalf("rejected stage leaked: %v", e)
			}
		})
	}
}
