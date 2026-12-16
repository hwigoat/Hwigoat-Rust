package nextupdate

import (
	"bytes"
	"context"
	"os"
	"path/filepath"
	"testing"
)

func TestFirstRunPolicyPendingOnlyOnAuthenticatedInstalledLane(t *testing.T) {
	fresh, err := NewInstaller(t.TempDir(), pinned)
	if err != nil {
		t.Fatal(err)
	}
	if pending, err := fresh.FirstRunPolicyPending(); err == nil || pending {
		t.Fatal("offered setup consent for uninitialized install")
	}
	i, _ := bootstrap(t)
	if pending, err := i.FirstRunPolicyPending(); err != nil || !pending {
		t.Fatalf("first authenticated install did not need a choice: %t %v", pending, err)
	}
	if err := i.SetAutomaticPolicy(AutomaticOff); err != nil {
		t.Fatal(err)
	}
	if pending, err := i.FirstRunPolicyPending(); err != nil || pending {
		t.Fatalf("explicit no was not retained: %t %v", pending, err)
	}
	if err := os.WriteFile(filepath.Join(i.root, policyRecord), []byte("unknown"), 0600); err != nil {
		t.Fatal(err)
	}
	if pending, err := i.FirstRunPolicyPending(); err == nil || pending {
		t.Fatal("malformed choice triggered auto opt-in")
	}
}

func TestRecoveryDialogUsesOnlyVerifiedRetainedSlot(t *testing.T) {
	i, _ := bootstrap(t)
	if _, ok, err := i.VerifiedRecoveryTarget(); err != nil || ok {
		t.Fatalf("new install offered a phantom recovery: %t %v", ok, err)
	}
	d := makeUpdate(t, "1.3.1d")
	if err := i.ApplyAfterClose(context.Background(), d.s, bytes.NewReader(d.data), d.lookup, fixtureProbe); err != nil {
		t.Fatal(err)
	}
	if tag, ok, err := i.VerifiedRecoveryTarget(); err != nil || !ok || tag != "1.3.1c" {
		t.Fatalf("wrong retained recovery target: %q %t %v", tag, ok, err)
	}
	s, err := i.state()
	if err != nil {
		t.Fatal(err)
	}
	path, err := i.verifiedPath(*s.Previous)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte("MZ-unauthenticated"), 0600); err != nil {
		t.Fatal(err)
	}
	if tag, ok, err := i.VerifiedRecoveryTarget(); err == nil || ok || tag != "" {
		t.Fatalf("unverified recovery was offered: %q %t %v", tag, ok, err)
	}
}
