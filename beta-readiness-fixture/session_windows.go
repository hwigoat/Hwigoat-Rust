//go:build hwigoat_beta_fixture && windows && amd64

package main

import (
	"./consent"
	"archive/zip"
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"time"
)

const (
	sessionDomain = "Hwigoat 1.3.2 beta session fixture only v1\x00"
	sessionLane = "isolated-next-webview2-beta-fixture"
	betaProfile = "HwigoatTheNext132PublicBeta"
	stableProfile = "HwigoatTheNext131WebView2"
)

// Set only by the verification job. Public fixture key and exact independent
// stable build digest; neither is a production signing credential.
var fixtureSessionKey, fixtureStableDigest string

type sessionReceipt struct {
	Lane string `json:"lane"`
	Tag string `json:"tag"`
	Size int `json:"size"`
	ArchiveSHA256 string `json:"archive_sha256"`
	ExecutableSHA256 string `json:"executable_sha256"`
}

func readBounded(path string, max int64) ([]byte, error) {
	in, err := os.Open(path)
	if err != nil { return nil, err }
	defer in.Close()
	fi, err := in.Stat()
	if err != nil || !fi.Mode().IsRegular() || fi.Size() <= 0 || fi.Size() > max {
		return nil, errors.New("fixture file is not a bounded regular file")
	}
	b, err := io.ReadAll(io.LimitReader(in, max+1))
	if err != nil || int64(len(b)) != fi.Size() {
		return nil, errors.New("fixture file length changed")
	}
	return b, nil
}

func digestBytes(b []byte) string {
	sum := sha256.Sum256(b)
	return hex.EncodeToString(sum[:])
}

func openSignedBeta(bundle, manifest, signature string) ([]byte, error) {
	raw, err := readBounded(manifest, 4096)
	if err != nil { return nil, err }
	sig, err := readBounded(signature, ed25519.SignatureSize)
	if err != nil { return nil, err }
	key, err := base64.StdEncoding.Strict().DecodeString(fixtureSessionKey)
	if err != nil || len(key) != ed25519.PublicKeySize || base64.StdEncoding.EncodeToString(key) != fixtureSessionKey ||
		len(sig) != ed25519.SignatureSize || !ed25519.Verify(key, append([]byte(sessionDomain), raw...), sig) {
		return nil, errors.New("signed beta fixture receipt rejected")
	}
	var receipt sessionReceipt
	if err := json.Unmarshal(raw, &receipt); err != nil {
		return nil, err
	}
	canonical, err := json.Marshal(receipt)
	if err != nil || !bytes.Equal(canonical, raw) || receipt.Lane != sessionLane || receipt.Tag != tag ||
		receipt.Size <= 0 || receipt.Size > maxPayload || receipt.ExecutableSHA256 != fixtureDigest {
		return nil, errors.New("beta fixture receipt did not bind the exact lane, tag and executable")
	}
	data, err := readBounded(bundle, int64(receipt.Size))
	if err != nil || len(data) != receipt.Size || digestBytes(data) != receipt.ArchiveSHA256 {
		return nil, errors.New("signed beta fixture bundle digest rejected")
	}
	z, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil || len(z.File) != 1 {
		return nil, errors.New("beta update requires exactly one archive entry")
	}
	f := z.File[0]
	if f.Name != exeName || !f.Mode().IsRegular() || f.UncompressedSize64 < 4096 || f.UncompressedSize64 > maxPayload {
		return nil, errors.New("invalid beta executable archive entry")
	}
	body, err := f.Open()
	if err != nil { return nil, err }
	defer body.Close()
	payload, err := io.ReadAll(io.LimitReader(body, int64(f.UncompressedSize64)+1))
	if err != nil || uint64(len(payload)) != f.UncompressedSize64 || digestBytes(payload) != fixtureDigest {
		return nil, errors.New("beta executable was not the exact admitted fixture")
	}
	return payload, nil
}

func runSessionFixture(bundle, manifest, signature, stableSource string, store *consent.Store) error {
	root, err := os.MkdirTemp("", "hwigoat-beta132-session-")
	if err != nil { return err }
	defer os.RemoveAll(root)
	dir := filepath.Join(root, "stable-bytes")
	if err := os.Mkdir(dir, 0700); err != nil { return err }
	stable, stableHandle, err := stagePinnedAs(dir, stableSource, fixtureStableDigest)
	if err != nil { return fmt.Errorf("verified recovery target unavailable before beta launch: %w", err) }
	defer stableHandle.Close()

	// No real install or profile is selected; recovery uses exactly this
	// independent, preverified stable executable and its isolated fixture.
	stableData := filepath.Join(root, "stable-local")
	betaData := filepath.Join(root, "beta-local")
	stableLedger := filepath.Join(stableData, "next-active-v1.json")
	stableSettings := filepath.Join(stableData, "automatic-choice.json")
	if err := os.Mkdir(stableData, 0700); err != nil { return err }
	ledger := []byte(`{"active":"1.3.1d","canary":"fixture-never-modified"}`)
	settings := []byte(`{"automatic_updates":false,"beta_opt_in":false}`)
	if err := os.WriteFile(stableLedger, ledger, 0600); err != nil { return err }
	if err := os.WriteFile(stableSettings, settings, 0600); err != nil { return err }
	unchanged := func() error {
		for path, want := range map[string][]byte{stableLedger: ledger, stableSettings: settings} {
			got, err := os.ReadFile(path)
			if err != nil || !bytes.Equal(got, want) { return errors.New("stable ledger or preference canary changed") }
		}
		return nil
	}

	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil { return err }
	visited := map[string]chan struct{}{"/beta": make(chan struct{}, 1), "/stable": make(chan struct{}, 1)}
	server := &http.Server{
		ReadHeaderTimeout: 3*time.Second, WriteTimeout: 3*time.Second,
		Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			c, ok := visited[r.URL.Path]
			if !ok || r.Method != http.MethodGet || r.Host != listener.Addr().String() { http.NotFound(w, r); return }
			w.Header().Set("Content-Security-Policy", "default-src 'none'")
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			fmt.Fprint(w, "<!doctype html><title>Hwigoat fixture</title><p>Local readiness content</p>")
			select { case c <- struct{}{}: default: }
		}),
	}
	go server.Serve(listener)
	defer server.Close()

	startBeta := func() error {
		var start func(func()error)error
		if store!=nil{
			grant,err:=store.Snapshot()
			if err!=nil{return err}
			start=func(launch func()error)error{return store.Start(grant,launch)}
		}
		data, err := openSignedBeta(bundle, manifest, signature)
		if err != nil { return err }
		inDir := filepath.Join(root, "beta-input")
		dstDir := filepath.Join(root, "beta-bytes")
		if err := os.Mkdir(inDir, 0700); err != nil { return err }
		if err := os.Mkdir(dstDir, 0700); err != nil { return err }
		src := filepath.Join(inDir, exeName)
		if err := os.WriteFile(src, data, 0600); err != nil { return err }
		beta, handle, err := stagePinned(dstDir, src)
		if err != nil { return err }
		defer handle.Close()
		if err := verifyProbe(beta); err != nil { return err }
		return normalFixture(beta, betaData, betaProfile, "BETA", "http://"+listener.Addr().String()+"/beta", visited["/beta"], start)
	}
	if err := startBeta(); err != nil {
		fmt.Printf("BETA_REFUSED %v\n", err)
	} else {
		fmt.Println("BETA_CLOSED")
	}
	if err := unchanged(); err != nil { return err }
	if err := normalFixture(stable, stableData, stableProfile, "STABLE", "http://"+listener.Addr().String()+"/stable", visited["/stable"], nil); err != nil { return err }
	if err := unchanged(); err != nil { return err }
	fmt.Println("RETURN_OK stable settings and ledger unchanged")
	return nil
}

func normalFixture(exe, data, profile, label, localPage string, visited <-chan struct{}, start func(func()error)error) error {
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	p := filepath.Join(data, profile)
	if err := os.MkdirAll(p, 0700); err != nil { return err }
	session := filepath.Join(p, "session.json")
	raw, err := json.Marshal(map[string]any{
		"windows": []any{map[string]any{"active": 0, "tabs": []map[string]string{{"url":localPage,"title":"Local fixture tab"}}}},
		"bookmarks": []map[string]string{{"url":localPage,"title":label+" fixture retained"}},
		"auto_update": false,
	})
	if err != nil { return err }
	if err := os.WriteFile(session, raw, 0600); err != nil { return err }
	ready := filepath.Join(data, "app.ready")
	c := exec.CommandContext(ctx, exe)
	c.Dir, c.Env = filepath.Dir(exe), append(cleanEnv(data), "HWIGOAT_LAUNCH_MARK="+ready)
	var begin error
	if start!=nil{begin=start(c.Start)}else{begin=c.Start()}
	if begin!=nil{return begin}
	exit := make(chan error, 1)
	go func(){ exit <- c.Wait() }()
	waited := false
	defer func(){
		if !waited {
			_ = c.Process.Kill()
			select { case <-exit: case <-time.After(3*time.Second): }
		}
	}()
	ticker := time.NewTicker(50*time.Millisecond)
	defer ticker.Stop()
	var page bool
	version := "1.3.2-beta"
	if label == "STABLE" { version = "1.3.1-d" }
	expect := "version="+version+"\nnormal profile UI IPC and content controller ready\n"
	for {
		select {
		case <-visited: page = true
		case e := <-exit: waited = true; return fmt.Errorf("%s browser quit before the normal launch proof: %v", label, e)
		case <-ctx.Done(): return ctx.Err()
		case <-ticker.C:
		}
		b, err := os.ReadFile(ready)
		if page && err == nil && string(b) == expect { break }
	}
	fmt.Printf("%s_READY %d\n", label, c.Process.Pid)
	select {
	case e := <-exit:
		waited = true
		if e != nil { return fmt.Errorf("%s browser close failed: %w", label, e) }
	case <-ctx.Done(): return ctx.Err()
	}
	// The browser may rewrite its own session on graceful close. It may not
	// discard the preexisting bookmark while switching between isolated lanes.
	b, err := os.ReadFile(session)
	var saved struct { Bookmarks []struct { Title string `json:"title"` } `json:"bookmarks"` }
	if err != nil || json.Unmarshal(b, &saved) != nil || len(saved.Bookmarks) != 1 || saved.Bookmarks[0].Title != label+" fixture retained" {
		return fmt.Errorf("%s isolated bookmark was not preserved", label)
	}
	return nil
}
