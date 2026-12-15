package main

import (
	"strings"
	"testing"
)

func TestChannel(t *testing.T) {
	const rel = `[{"tag_name": "TAG", "prerelease": true, "draft": false, "assets": [{"name": "next-beta.json", "state": "uploaded", "size": 100}, {"name": "next-beta.sig", "state": "uploaded", "size": 100}, {"name": "FILE", "state": "uploaded", "size": 100}]}]`
	for _, tag := range []string{"1.3.1", "v1.3.1_pb", "1.3.01_pb", "261215_1.3.1_pb", "1.3.1_pb", "1.3.1a_pb", "1.3.10_pb"} {
		idx := strings.ReplaceAll(strings.ReplaceAll(rel, "FILE", stem(tag)+".zip"), "TAG", tag)
		got, e := discover([]byte(idx), old)
		if e != nil || (got == tag) != (order(tag) > 0) {
			t.Fatal(tag, e, got)
		}
		none, e := discover([]byte(strings.Replace(idx, "true", "false", 1)), old)
		if e != nil || none != "" {
			t.Fatal("stable")
		}
		if order(tag) > 0 {
			if got, e := discover([]byte(idx), tag); e != nil || got != "" {
				t.Fatal("replay")
			}
		}
	}
	if order("1.3.10_pb") <= order("1.3.2z_pb") {
		t.Fatal("lexical ordering")
	}
	if _, e := authenticate([]byte("{}"), nil); e == nil {
		t.Fatal("missing signature")
	}
	for _, s := range []string{"x/../foo", "x/./foo", "x/a:b", "y/file", "x/..\\file", "x//file"} {
		if member(s, "x") {
			t.Fatal(s)
		}
	}
}
