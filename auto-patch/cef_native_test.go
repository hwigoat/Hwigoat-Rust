//go:build windows && cefota

package main

import (
	"os"
	"testing"
)

func TestWindowsNativePreviewProbe(t *testing.T) {
	p := os.Getenv("CEF_TEST_EXE")
	if p == "" {
		t.Skip("Windows CEF fixture not supplied")
	}
	if e := smokeCEF(p); e != nil {
		t.Fatal(e)
	}
	if e := verifyCefPublisher(os.Getenv("CEF_TEST_DIR")); e == nil {
		t.Fatal("unsigned development build became eligible for preview installation")
	}
}
