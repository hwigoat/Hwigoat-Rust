package nextupdate

import (
	"context"
	"errors"
	"net/http"
	"os"
	"path/filepath"
	"sync/atomic"
	"testing"
	"time"
)

// Drive the same RunManaged flow as the installed launcher, with only the
// transport and process callbacks replaced by disposable fixtures.
func TestManagedAttemptRetryAndPersistentPolicy(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()

	i, _ := bootstrap(t)
	if err := i.SetAutomaticPolicy(AutomaticRequiredAfterClose); err != nil {
		t.Fatal(err)
	}
	policyPath := filepath.Join(i.root, policyRecord)
	originalPolicy, err := os.ReadFile(policyPath)
	if err != nil {
		t.Fatal(err)
	}

	type result struct {
		out ManagedOutcome
		err error
	}
	run := func(inst *Installer, network transportFunc, want string, ready Probe) result {
		checked := make(chan struct{})
		f := newOfficialFeed(network, pinned)
		start := func(path string) (func() error, error) {
			wantBytes := "MZ-fixture-" + want
			if want == "1.3.1d" {
				wantBytes = "MZ-test-only"
			}
			got, err := os.ReadFile(path)
			if err != nil || string(got) != wantBytes {
				return nil, errors.New("normal launcher did not start exact expected slot")
			}
			return func() error {
				select {
				case <-checked:
					return nil
				case <-ctx.Done():
					return ctx.Err()
				}
			}, nil
		}
		out, err := inst.runManaged(ctx, start, ready, func() (*OfficialFeed, error) { return f, nil }, t.TempDir(), func() { close(checked) })
		return result{out, err}
	}

	for n, mode := range []string{"busy", "interrupted", "retry", "next-launch"} {
		t.Logf("attempt %d: %s", n, mode)
		m := mockFeed(t)
		var downloads atomic.Int32
		var probes atomic.Int32
		want := "1.3.1c"
		if mode == "next-launch" {
			want = "1.3.1d"
		}
		inst, err := NewInstaller(i.root, pinned)
		if err != nil {
			t.Fatal(err)
		}
		network := func(req *http.Request) (*http.Response, error) {
			if req.URL.String() == assetRoot+m.tag+"/"+archiveName(m.tag) {
				downloads.Add(1)
				if mode == "interrupted" {
					return nil, errors.New("simulated interrupted download")
				}
			}
			return m.fetch(req)
		}
		ready := func(ctx context.Context, tag, path string) error {
			probes.Add(1)
			got, err := os.ReadFile(path)
			if err != nil || tag != "1.3.1d" || string(got) != "MZ-test-only" {
				return errors.New("unexpected bytes in isolated readiness probe")
			}
			return nil
		}
		var got result
		if mode == "busy" {
			attempt, err := takeLock(filepath.Join(i.root, managedAttemptLock), true)
			if err != nil {
				t.Fatal(err)
			}
			got = run(inst, network, want, ready)
			if err := attempt.Close(); err != nil {
				t.Fatal(err)
			}
		} else {
			got = run(inst, network, want, ready)
		}
		wantDownload := map[string]int32{"interrupted": 1, "retry": 1}[mode]
		wantProbe := map[string]int32{"retry": 1}[mode]
		if got.err != nil || got.out.Applied != (mode == "retry") || (got.out.UpdateError != nil) != (mode == "interrupted") || downloads.Load() != wantDownload || probes.Load() != wantProbe {
			t.Fatalf("%s: outcome %+v launcher error %v, downloads %d probes %d", mode, got.out, got.err, downloads.Load(), probes.Load())
		}
		if mode == "retry" {
			want = "1.3.1d"
		}
		_ = mustActive(t, inst, want).Close()
		policy, err := os.ReadFile(policyPath)
		if err != nil || string(policy) != string(originalPolicy) {
			t.Fatalf("%s: application change altered user updater choice: %q %v", mode, policy, err)
		}
	}
}
