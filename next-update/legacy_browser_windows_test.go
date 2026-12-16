//go:build windows

package nextupdate

import (
    "bytes"
    "context"
    "crypto/sha256"
    "encoding/json"
    "errors"
    "fmt"
    "net/http"
    "net/http/httptest"
    "os"
    "os/exec"
    "path/filepath"
    "strings"
    "testing"
    "time"
)

func legacyBrowserFixtureEnv() []string {
    var env []string
    for _, entry := range os.Environ() {
        k,_,_ := strings.Cut(entry,"=")
        key := strings.ToUpper(k)
        if key != "LOCALAPPDATA" && !strings.HasPrefix(key,"HWIGOAT_") { env = append(env,entry) }
    }
    return env
}

// Reuses the previously published 1.3.1c executable, not a new release.
// The existing per-user installer becomes the untouched fallback.
func TestLegacyWindowsBootstrapKeepsOriginalInstallation(t *testing.T) {
    fixturePath := os.Getenv("HWIGOAT_LEGACY_BROWSER_FIXTURE")
    if fixturePath == "" { t.Skip("requires a pinned historical 1.3.1c archive") }
    z, err := os.ReadFile(fixturePath)
    if err != nil || fmt.Sprintf("%x",sha256.Sum256(z)) != "91f1d3b6abdccf547ae8ea722d735501d7af92c77b4698b75c3826a4666cf493" {
        t.Fatalf("wrong historical WebView2 artefact: %v",err)
    }
    const tag = "1.3.1c"
    raw,sig := sign(fixture(z,tag),domain)
    a, err := Verify(tag,"1.3.1",raw,sig,pinned)
    if err != nil { t.Fatal(err) }
    s,err := a.stageIn(t.TempDir(),bytes.NewReader(z))
    if err != nil { t.Fatal(err) }
    t.Cleanup(func(){_ = s.Discard()})
    offer := updateFixture{s,z,raw,sig}
    local,i := legacyInstallerFixture(t)
    ctx,cancel := context.WithTimeout(context.Background(),210*time.Second)
    defer cancel()
    probe := func(ctx context.Context,_,exe string) error {
        disposable := t.TempDir()
        mark := filepath.Join(disposable,"ready.txt")
        cmd := exec.CommandContext(ctx,exe)
        cmd.Dir = disposable
        cmd.Env = append(legacyBrowserFixtureEnv(),"LOCALAPPDATA="+disposable,"HWIGOAT_SMOKE_FILE="+mark)
        if output,err := cmd.CombinedOutput();err != nil { return fmt.Errorf("isolated browser smoke: %w %s",err,output) }
        markBytes,err := os.ReadFile(mark)
        if err != nil || string(markBytes) != "UI IPC and content DOM verified\nversion=1.3.1-c\n" {
            return errors.New("exact historical browser smoke did not pass")
        }
        return nil
    }
    selected := make(chan struct{},1)
    forbidden := make(chan struct{},1)
    server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter,r *http.Request){
        switch r.URL.Path {
        case "/selected":
            if err := os.WriteFile(filepath.Join(local,"legacy-migration-selected.ok"),[]byte("test"),0600);err == nil {
                select { case selected <- struct{}{}: default: }
            }
        case "/saved","/forbidden": select { case forbidden <- struct{}{}: default: }
        }
        _,_ = w.Write([]byte("<title>Legacy selected fixture</title>"))
    }))
    defer server.Close()
    src := fixtureMetadata(server.URL)
    orig := writeLegacyFixture(t,local,src)
    old := filepath.Join(local,"Programs","Hwigoat Rust","Hwigoat Rust.exe")
    receipt := filepath.Join(local,"HwigoatRustSetup","installed-version.txt")
    canaries := map[string][]byte{
        old: []byte("old executable fixture; not launched"),
        receipt: []byte("1.2.7\n"),
        filepath.Join(local,legacyProfileName,"Cookies"): []byte("legacy private data fixture: no copy"),
        filepath.Join(local,"Legacy Shortcut.lnk"): []byte("legacy shortcut fixture: no changes"),
    }
    for path,body := range canaries {
        if err := os.MkdirAll(filepath.Dir(path),0700);err != nil { t.Fatal(err) }
        if err := os.WriteFile(path,body,0600);err != nil { t.Fatal(err) }
    }

    if err := i.InstallFirst(ctx,s,bytes.NewReader(z),offer.lookup,probe); err != nil { t.Fatal(err) }
    if err := i.ImportLegacyMetadataOnce(local); err != nil { t.Fatal(err) }
    lease := mustActive(t,i,tag)
    defer lease.Close()
    if strings.EqualFold(lease.Path(),old) { t.Fatal("legacy executable replaced") }
    cmd := exec.CommandContext(ctx,"python","legacy_normal_launch.py",lease.Path(),local)
    if output,err := cmd.CombinedOutput();err != nil { t.Fatalf("normal migrated startup: %v\n%s",err,output) }
    select { case <-selected: default: t.Fatal("normal runtime never loaded the selected imported tab") }
    select { case <-forbidden: t.Fatal("unselected/private tab loaded during bootstrap"); default: }
    imported,err := os.ReadFile(filepath.Join(local,nextProfileName,sessionFileName))
    if err != nil { t.Fatal(err) }
    var got legacyMetadata
    if err = json.Unmarshal(imported,&got);err != nil || len(got.Windows) != 1 ||
        len(got.Windows[0].Tabs) != 2 || got.Windows[0].Active != 1 ||
        len(got.Bookmarks) != 1 || got.Bookmarks[0].Title != "KeepBookmark" ||
        !got.Light || got.MemorySaver || got.ReleaseMinutes != 30 || got.AutoUpdate {
        t.Fatal("new runtime did not preserve selected allowlisted metadata", err,string(imported))
    }
    for path,body := range canaries { bytesUnchanged(t,path,body) }
    bytesUnchanged(t,orig,src)
    if _,err := os.Lstat(filepath.Join(local,nextProfileName,"Cookies")); !errors.Is(err,os.ErrNotExist) {
        t.Fatal("old cookies were copied")
    }
    t.Log("Verified real historical WebView2 in a new signed test slot and legacy metadata-only migration; old app, old profile, updater receipt and shortcut unchanged")
}
