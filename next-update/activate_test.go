package nextupdate

import (
	"archive/zip"
	"bytes"
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"
)

type updateFixture struct {
	s Staged
	data, raw, sig []byte
}

func makeUpdate(t *testing.T, tag string) updateFixture {
	t.Helper()
	var buf bytes.Buffer
	z := zip.NewWriter(&buf)
	w, err := z.Create(executable)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := w.Write([]byte("MZ-fixture-"+tag)); err != nil {
		t.Fatal(err)
	}
	if err := z.Close(); err != nil {
		t.Fatal(err)
	}
	data := buf.Bytes()
	raw, sig := sign(fixture(data, tag), domain)
	a, err := Verify(tag, "1.3.1", raw, sig, pinned)
	if err != nil {
		t.Fatal(err)
	}
	s, err := a.stageIn(t.TempDir(), bytes.NewReader(data))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func(){ _ = s.Discard() })
	return updateFixture{s, data, raw, sig}
}

func (u updateFixture) lookup(_ context.Context, tag string) ([]byte, []byte, error) {
	if tag != u.s.Version() {
		return nil, nil, errors.New("unexpected lookup")
	}
	return u.raw, u.sig, nil
}

func fixtureProbe(_ context.Context, tag, path string) error {
	b, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	if string(b) != "MZ-fixture-"+tag {
		return errors.New("candidate did not provide exact fixture bytes")
	}
	return nil
}

func bootstrap(t *testing.T) (*Installer, updateFixture) {
	t.Helper()
	i, err := NewInstaller(t.TempDir(), pinned)
	if err != nil {
		t.Fatal(err)
	}
	c := makeUpdate(t, "1.3.1c")
	if err := i.InstallFirst(context.Background(), c.s, bytes.NewReader(c.data), c.lookup, fixtureProbe); err != nil {
		t.Fatal(err)
	}
	return i, c
}

func mustActive(t *testing.T, i *Installer, want string) *LaunchLease {
	t.Helper()
	l, err := i.OpenActive()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func(){ _ = l.Close() })
	if got := l.Version(); got != want {
		t.Fatalf("active version %s, wanted %s", got, want)
	}
	return l
}

func TestActivateAfterLastCloseAndExplicitRecovery(t *testing.T) {
	ctx := context.Background()
	i, c := bootstrap(t)
	d := makeUpdate(t, "1.3.1d")
	old := mustActive(t, i, "1.3.1c")
	alsoOld := mustActive(t, i, "1.3.1c")
	profile := filepath.Join(t.TempDir(), "session.json")
	before := []byte("{\"bookmarks\":[\"preserved\"]}")
	if err := os.WriteFile(profile, before, 0600); err != nil {
		t.Fatal(err)
	}
	probeCalls := 0
	probe := func(ctx context.Context, version, path string) error {
		probeCalls++
		return fixtureProbe(ctx, version, path)
	}
	if err := i.ApplyAfterClose(ctx, d.s, bytes.NewReader(d.data), d.lookup, probe); err == nil {
		t.Fatal("activation while both browser leases were live")
	}
	if err := old.Close(); err != nil {
		t.Fatal(err)
	}
	if err := i.ApplyAfterClose(ctx, d.s, bytes.NewReader(d.data), d.lookup, probe); err == nil {
		t.Fatal("activation while one browser lease remained")
	}
	if probeCalls != 0 {
		t.Fatal("readiness attempted while windows were open")
	}
	if err := alsoOld.Close(); err != nil {
		t.Fatal(err)
	}
	if err := i.ApplyAfterClose(ctx, d.s, bytes.NewReader(d.data), d.lookup, probe); err != nil {
		t.Fatal(err)
	}
	i, err := NewInstaller(i.root, pinned) // fresh launcher process state
	if err != nil {
		t.Fatal(err)
	}
	current := mustActive(t, i, "1.3.1d")
	if current.Path() == old.Path() {
		t.Fatal("in-place overwrite")
	}
	if err := fixtureProbe(ctx, "1.3.1c", old.Path()); err != nil {
		t.Fatal("old executable changed:", err)
	}
	if err := i.RecoverPrevious(ctx, "1.3.1c", probe); err == nil {
		t.Fatal("recovery skipped the last-close gate")
	}
	_ = current.Close()
	if err := i.RecoverPrevious(ctx, "1.2.7", probe); err == nil {
		t.Fatal("recovery used a different version than the retained slot")
	}
	if err := i.RecoverPrevious(ctx, "1.3.1c", probe); err != nil {
		t.Fatal(err)
	}
	_ = mustActive(t, i, "1.3.1c").Close()
	s, err := i.state()
	if err != nil || s.Floor != "1.3.1d" {
		t.Fatalf("rollback lowered signed update floor: %+v %v", s, err)
	}
	if err := i.ApplyAfterClose(ctx, d.s, bytes.NewReader(d.data), d.lookup, probe); err == nil {
		t.Fatal("automatic replay after explicit recovery")
	}
	if err := i.InstallFirst(ctx, c.s, bytes.NewReader(c.data), c.lookup, probe); err == nil {
		t.Fatal("bootstrap reset an initialized install")
	}
	if got, err := os.ReadFile(profile); err != nil || !bytes.Equal(got, before) {
		t.Fatalf("transaction changed profile data: %q %v", got, err)
	}
}

func TestFailedReadinessWithdrawnOfferAndModifiedStageLeaveOldPointer(t *testing.T) {
	ctx := context.Background()
	i, _ := bootstrap(t)
	d := makeUpdate(t, "1.3.1d")
	noReady := func(context.Context, string, string) error { return errors.New("fixture did not produce readiness") }
	if err := i.ApplyAfterClose(ctx, d.s, bytes.NewReader(d.data), d.lookup, noReady); err == nil {
		t.Fatal("failure switched versions")
	}
	failProbe := func(ctx context.Context, tag, path string) error {
		return os.WriteFile(path, []byte("MZ-modified-during-probe"), 0600)
	}
	if err := i.ApplyAfterClose(ctx, d.s, bytes.NewReader(d.data), d.lookup, failProbe); err == nil {
		t.Fatal("modified slot switched versions")
	}
	calls := 0
	withdraw := func(ctx context.Context, tag string) ([]byte, []byte, error) {
		calls++
		if calls > 1 {
			return nil, nil, errors.New("withdrawn")
		}
		return d.lookup(ctx, tag)
	}
	if err := i.ApplyAfterClose(ctx, d.s, bytes.NewReader(d.data), withdraw, fixtureProbe); err == nil || calls != 2 {
		t.Fatalf("withdrawn offer was activated or not rechecked: %v %d", err, calls)
	}
	if err := os.WriteFile(d.s.Path(), []byte("MZ-tampered"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := i.ApplyAfterClose(ctx, d.s, bytes.NewReader(d.data), d.lookup, fixtureProbe); err == nil {
		t.Fatal("modified staging activated")
	}
	_ = mustActive(t, i, "1.3.1c").Close()
	entries, err := os.ReadDir(i.root)
	if err != nil || len(entries) != 3 { // original slot, ledger, lock
		t.Fatalf("failed transaction left new files: %v %v", entries, err)
	}
}

func TestRecoveryRefusesUnsignedReplacementOfPreviousSlot(t *testing.T) {
	ctx := context.Background()
	i, _ := bootstrap(t)
	d := makeUpdate(t, "1.3.1d")
	if err := i.ApplyAfterClose(ctx, d.s, bytes.NewReader(d.data), d.lookup, fixtureProbe); err != nil {
		t.Fatal(err)
	}
	before, err := i.state()
	if err != nil || before.Previous == nil {
		t.Fatalf("missing retained slot: %v", err)
	}
	sig := filepath.Join(i.root, before.Previous.Dir, signatureFile)
	if err := os.WriteFile(sig, []byte("tampered"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := i.RecoverPrevious(ctx, "1.3.1c", fixtureProbe); err == nil {
		t.Fatal("recovery started an unauthenticated previous slot")
	}
	_ = mustActive(t, i, "1.3.1d").Close()
}

func TestMissingLedgerCannotResetExistingSlots(t *testing.T) {
	ctx := context.Background()
	i, c := bootstrap(t)
	if err := os.Remove(filepath.Join(i.root, activeLedger)); err != nil {
		t.Fatal(err)
	}
	if err := i.InstallFirst(ctx, c.s, bytes.NewReader(c.data), c.lookup, fixtureProbe); err == nil {
		t.Fatal("bootstrap silently reset an installation with a missing pointer")
	}
	if _, err := i.OpenActive(); err == nil {
		t.Fatal("missing active pointer silently fell back to an old slot")
	}
}
