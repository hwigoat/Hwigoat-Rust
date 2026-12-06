package main

import (
    "archive/zip"
    "bytes"
    "errors"
    "encoding/json"
    "os"
    "os/exec"
    "path/filepath"
    "testing"
)

// Uses the exact pinned 1.2.4 installation created by the Windows benchmark
// job and the actual tested CEF distribution. Publisher signature tests are
// separate: only this test harness admits unsigned disposable CI artifacts.
func TestPublicBetaRealUpgrade(t *testing.T){
    local:=os.Getenv("HWIGOAT_BETA_TEST_LOCAL")
    archive:=os.Getenv("HWIGOAT_BETA_TEST_ZIP")
    launcher:=os.Getenv("HWIGOAT_BETA_TEST_LAUNCHER")
    if local==""||archive==""||launcher==""{t.Fatal("Real upgrade fixture is required")}
    t.Setenv("LOCALAPPDATA",local)
    t.Setenv("HWIGOAT_AUTOMATIC","1")
    root:=filepath.Join(local,"HwigoatRustSetup")
    if recordedVersion(root)!="1.2.4"{t.Fatal("Pinned 1.2.4 not installed")}
    base:=filepath.Join(local,"Programs","Hwigoat Rust")
    old:=filepath.Join(installDir(base),"Hwigoat Rust.exe")
    oldHash,e:=fileHash(old);if e!=nil{t.Fatal(e)}
    session:=filepath.Join(local,"HwigoatRust","session.json")
    legacy:=[]byte(`{"bookmarks":[{"title":"Keep","url":"https://example.org/"}],"history":[{"title":"History","url":"https://example.org/history"}],"light":true,"auto_update":false}`)
    if e=os.WriteFile(session,legacy,0600);e!=nil{t.Fatal(e)}
    // A standalone Beta 3 run on the same account must not suppress the
    // migration, or have its own preferences overwritten by the installer.
    previewDir:=filepath.Join(local,"HwigoatRust-Cef-Beta3")
    if e=os.MkdirAll(previewDir,0700);e!=nil{t.Fatal(e)}
    previewFile:=filepath.Join(previewDir,"browser.json")
    preview:=[]byte(`{"bookmarks":[{"title":"Preview","url":"https://example.org/preview"}]}`)
    if e=os.WriteFile(previewFile,preview,0600);e!=nil{t.Fatal(e)}
    installedFile:=filepath.Join(local,"HwigoatRust-Cef","browser.json")
    z,e:=zip.OpenReader(archive);if e!=nil{t.Fatal(e)};defer z.Close()
    checks:=betaChecks{
        publisher:func(string)error{return nil}, // unsigned test fixture only
        shell:func(exe string)error{if e:=smokeCEF(exe);e!=nil{return e};return checkIsolatedShell(exe)},
        installed:func(string)error{return errors.New("intentional installed-launcher failure")},
    }
    if e=installVerifiedBeta(local,root,&z.Reader,launcher,checks);e==nil{t.Fatal("failure was not rejected")}
    if recordedVersion(root)!="1.2.4"||verifyHash(old,oldHash)!=nil{t.Fatal("Failed upgrade did not restore the original executable/ledger")}
    if _,e=os.Stat(installedFile);!os.IsNotExist(e){t.Fatal("Rollback unexpectedly created installed browser preferences",e)}
    checks.installed=func(exe string)error{return exec.Command(exe,"--verify-launch").Run()}
    if e=installVerifiedBeta(local,root,&z.Reader,launcher,checks);e!=nil{t.Fatal(e)}
    if recordedVersion(root)!="1.3.0"||verifyHash(old+".previous",oldHash)!=nil{t.Fatal("Missing successful ledger or legacy recovery binary")}
    newHash,e:=fileHash(launcher);if e!=nil||verifyHash(old,newHash)!=nil{t.Fatal("Existing shortcut path was not updated")}
    if e=checkShell(filepath.Join(base,"cef-engines",betaVersion,"HwigoatRustCef.exe"),local);e!=nil{t.Fatal(e)}
    original,e:=os.ReadFile(session);if e!=nil||string(original)!=string(legacy){t.Fatal("Legacy profile changed")}
    data,e:=os.ReadFile(installedFile)
    if e!=nil||!containsImportedMetadata(data){t.Fatal("Installed profile missing legacy bookmark, history or theme",e)}
    untouched,e:=os.ReadFile(previewFile)
    if e!=nil||!bytes.Equal(untouched,preview){t.Fatal("Standalone preview preferences changed",e)}
}

func containsImportedMetadata(data []byte) bool {
    type entry struct{ Title, URL string }
    var s struct{ Bookmarks, History []entry; Light bool }
    if json.Unmarshal(data,&s)!=nil||!s.Light{return false}
    found:=func(items []entry, title, url string) bool {
        for _,item:=range items{if item.URL==url&&item.Title==title{return true}}
        return false
    }
    return found(s.Bookmarks,"Keep","https://example.org/") &&
        found(s.History,"History","https://example.org/history")
}
