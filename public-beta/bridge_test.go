package main

import (
    "archive/zip"
    "bytes"
    "crypto/ed25519"
    "encoding/base64"
    "errors"
    "fmt"
    "encoding/json"
    "os"
    "os/exec"
    "path/filepath"
    "testing"
)

// Uses an exact pinned legacy installation created by the Windows benchmark
// job and actual CEF distribution. The real bridge verifies Ed25519 metadata
// signed with a disposable test key and bound to the exact runtime bytes.
func TestDatedBootstrapIdentity(t *testing.T){
    for id,tag:=range map[string]string{"1.3.0":"v1.3.0","261208_1.3.0":"261208_1.3.0"}{
        if !IsInitialDeployment(id)||betaDeploymentTag(id)!=tag{t.Fatalf("bad dated bridge tag: %s",id)}
    }
    for _, id:=range []string{"261208_1.3.0b","261208_1.3.1","261208_1.3.0.1","261309_1.3.0","../1.3.0"}{
        if IsInitialDeployment(id){t.Errorf("nonbootstrap version accepted: %s",id)}
    }
}

func TestSupportedPublicBetaLegacyVersions(t *testing.T){
    for _, v:=range []string{"1.2.4","1.2.5","1.2.6","261208_1.2.6b","261209_1.2.6b"} {
        if !supportedLegacyBetaVersion(v){t.Errorf("supported version refused: %s",v)}
    }
    for _, v:=range []string{"","1.2.3","1.2.5b","1.2.6.1","1.2.7","1.3.0","261208_1.2.6","v261208_1.2.6b"} {
        if supportedLegacyBetaVersion(v){t.Errorf("untested install admitted: %s",v)}
    }
}

func TestPublicBetaRealUpgrade(t *testing.T){
    if requested:=os.Getenv("HWIGOAT_BETA_TEST_DEPLOYMENT_ID");requested!=""{
        old:=betaVersion
        betaVersion=requested
        t.Cleanup(func(){betaVersion=old})
        if !IsInitialDeployment(requested){t.Fatal("Invalid fixture bootstrap deployment")}
    }
    local:=os.Getenv("HWIGOAT_BETA_TEST_LOCAL")
    archive:=os.Getenv("HWIGOAT_BETA_TEST_ZIP")
    launcher:=os.Getenv("HWIGOAT_BETA_TEST_LAUNCHER")
    if local==""||archive==""||launcher==""{t.Fatal("Real upgrade fixture is required")}
    t.Setenv("LOCALAPPDATA",local)
    t.Setenv("HWIGOAT_AUTOMATIC","1")
    root:=filepath.Join(local,"HwigoatRustSetup")
    legacyVersion:=os.Getenv("HWIGOAT_BETA_TEST_LEGACY_VERSION")
    if legacyVersion==""{legacyVersion="1.2.4"}
    if !supportedLegacyBetaVersion(legacyVersion){t.Fatal("Unsupported legacy fixture version")}
    if recordedVersion(root)!=legacyVersion{t.Fatal("Pinned legacy version not installed:",legacyVersion)}
    base:=filepath.Join(local,"Programs","Hwigoat Rust")
    old:=filepath.Join(installDir(base),"Hwigoat Rust.exe")
    oldHash,e:=fileHash(old);if e!=nil{t.Fatal(e)}
    session:=filepath.Join(local,"HwigoatRust","session.json")
    type sessionEntry struct { Title string `json:"title"`; URL string `json:"url"` }
    type sessionWindow struct { Tabs []sessionEntry `json:"tabs"`; Active int `json:"active"` }
    expected:=sessionWindow{Active:24}
    for i:=1;i<=25;i++{
        expected.Tabs=append(expected.Tabs,sessionEntry{fmt.Sprintf("Tab %d",i),fmt.Sprintf("https://example.invalid/tab/%d",i)})
    }
    var legacyProfile map[string]any
    if e=json.Unmarshal([]byte(`{"bookmarks":[{"title":"Keep","url":"https://example.org/"}],"history":[{"title":"History","url":"https://example.org/history"}],"light":true,"auto_update":true,"memory_saver":true,"auto_release":true,"release_minutes":30}`),&legacyProfile);e!=nil{t.Fatal(e)}
    legacyProfile["windows"]=[]sessionWindow{expected}
    legacy,e:=json.Marshal(legacyProfile);if e!=nil{t.Fatal(e)}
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
    launcherHash,e:=fileHash(launcher);if e!=nil{t.Fatal(e)}
    checks:=betaChecks{
        shell:func(exe string)error{if e:=smokeCEF(exe);e!=nil{return e};return checkIsolatedShell(exe)},
        installed:func(string)error{return errors.New("intentional installed-launcher failure")},
    }
    if e=installVerifiedBeta(local,root,&z.Reader,launcher,launcherHash,checks);e==nil{t.Fatal("failure was not rejected")}
    if recordedVersion(root)!=legacyVersion||verifyHash(old,oldHash)!=nil{t.Fatal("Failed upgrade did not restore the original executable/ledger")}
    if restored,e:=os.ReadFile(session);e!=nil||!bytes.Equal(restored,legacy){t.Fatal("Rollback changed legacy data",e)}
    if _,e=os.Stat(installedFile);!os.IsNotExist(e){t.Fatal("Rollback unexpectedly created installed browser preferences",e)}
    packageDir,e:=os.MkdirTemp(filepath.Dir(archive),"signed-beta-fixture-");if e!=nil{t.Fatal(e)}
    t.Cleanup(func(){_ = os.RemoveAll(packageDir)})
    archiveName:=assetName(betaVersion,true)
    if e=os.Link(archive,filepath.Join(packageDir,archiveName));e!=nil{t.Fatal("Stage runtime in fixture package:",e)}
    digest,e:=fileHash(archive);if e!=nil{t.Fatal(e)}
    info,e:=os.Stat(archive);if e!=nil{t.Fatal(e)}
    public,private,e:=ed25519.GenerateKey(nil);if e!=nil{t.Fatal(e)}
    bridge:=filepath.Join(t.TempDir(),"bridge.exe")
    flags:="-X main.updatePublicKey="+base64.StdEncoding.EncodeToString(public)+" -X main.expectedBetaArchiveSHA256="+digest+" -X main.betaVersion="+betaVersion
    build:=exec.Command("go","build","-tags","cefota","-ldflags",flags,"-o",bridge,".")
    if log,e:=build.CombinedOutput();e!=nil{t.Fatalf("fixture bridge build: %v: %s",e,log)}
    m:=manifest{Version:betaVersion,File:archiveName,Size:info.Size(),SHA256:digest,Kind:"cef-preview-win64"}
    metadata,e:=json.Marshal(m);if e!=nil{t.Fatal(e)}
    if e=os.WriteFile(filepath.Join(packageDir,"cef-preview.json"),metadata,0600);e!=nil{t.Fatal(e)}
    signature:=base64.StdEncoding.EncodeToString(ed25519.Sign(private,metadata))
    launch:=func()([]byte,error){return exec.Command(bridge,"--automatic","--bundle-dir",packageDir).CombinedOutput()}
    sigPath:=filepath.Join(packageDir,"cef-preview.sig")
    // One wrong-key manifest and one correctly signed wrong digest must not
    // touch the launcher or ledger. Neither uses production signing secrets.
    _,wrongKey,e:=ed25519.GenerateKey(nil);if e!=nil{t.Fatal(e)}
    wrongSig:=base64.StdEncoding.EncodeToString(ed25519.Sign(wrongKey,metadata))
    if e=os.WriteFile(sigPath,[]byte(wrongSig),0600);e!=nil{t.Fatal(e)}
    if log,e:=launch();e==nil||!bytes.Contains(log,[]byte("signature")){t.Fatalf("wrong-key rejection: %v: %s",e,log)}
    m.SHA256=string(bytes.Repeat([]byte{'0'},64))
    wrongDigest,e:=json.Marshal(m);if e!=nil{t.Fatal(e)}
    if e=os.WriteFile(filepath.Join(packageDir,"cef-preview.json"),wrongDigest,0600);e!=nil{t.Fatal(e)}
    if e=os.WriteFile(sigPath,[]byte(base64.StdEncoding.EncodeToString(ed25519.Sign(private,wrongDigest))),0600);e!=nil{t.Fatal(e)}
    if log,e:=launch();e==nil||!bytes.Contains(log,[]byte("does not match")){t.Fatalf("archive pin rejection: %v: %s",e,log)}
    if recordedVersion(root)!=legacyVersion||verifyHash(old,oldHash)!=nil{t.Fatal("Rejected package changed the original installation")}
    if e=os.WriteFile(filepath.Join(packageDir,"cef-preview.json"),metadata,0600);e!=nil{t.Fatal(e)}
    if e=os.WriteFile(sigPath,[]byte(signature),0600);e!=nil{t.Fatal(e)}
    if log,e:=launch();e!=nil{t.Fatalf("Ed25519-signed bridge runtime install: %v: %s",e,log)}
    if recordedVersion(root)!=betaVersion||verifyHash(old+".previous",oldHash)!=nil{t.Fatal("Missing successful ledger or legacy recovery binary")}
    if log,e:=launch();e==nil{t.Fatalf("Duplicate bridge accepted: %s",log)}
    if recordedVersion(root)!=betaVersion{t.Fatal("Duplicate changed ledger")}
    if !newer(betaVersion,legacyVersion){t.Fatal("Dated ledger does not compare above legacy floor")}
    goHealth:=exec.Command(old,"--verify-launch")
    if log,e:=goHealth.CombinedOutput();e!=nil{t.Fatalf("Existing shortcut selected wrong bootstrap runtime: %v: %s",e,log)}
    newHash,e:=fileHash(launcher);if e!=nil||verifyHash(old,newHash)!=nil{t.Fatal("Existing shortcut path was not updated")}
    for attempt:=1;attempt<=2;attempt++{
        if e=checkShell(filepath.Join(base,"cef-engines",betaVersion,"HwigoatRustCef.exe"),local);e!=nil{t.Fatal(e)}
        snapshot,e:=os.ReadFile(installedFile);if e!=nil{t.Fatal(e)}
        var restored struct{ Windows []sessionWindow `json:"windows"` }
        if e=json.Unmarshal(snapshot,&restored);e!=nil{t.Fatal(e)}
        if len(restored.Windows)!=1||len(restored.Windows[0].Tabs)!=len(expected.Tabs)||restored.Windows[0].Active!=expected.Active{
            t.Fatalf("launch %d did not retain all 25 tabs and selected tab: %+v",attempt,restored)
        }
        for i,want:=range expected.Tabs{
            if restored.Windows[0].Tabs[i].URL!=want.URL{
                t.Fatalf("launch %d: restored tab %d URL = %q, want %q",attempt,i,restored.Windows[0].Tabs[i].URL,want.URL)
            }
        }
    }
    t.Log("PASS: all 25 ordered legacy tabs and selected tab survived two installed CEF launches")
    original,e:=os.ReadFile(session);if e!=nil||string(original)!=string(legacy){t.Fatal("Legacy profile changed")}
    data,e:=os.ReadFile(installedFile)
    if e!=nil||!containsImportedMetadata(data){t.Fatal("Installed profile missing legacy bookmark, history or theme",e)}
    var preference struct {
        AutoUpdate *bool `json:"auto_update"`
        Origin string `json:"cef_auto_update_origin"`
    }
    if e=json.Unmarshal(data,&preference);e!=nil || preference.AutoUpdate==nil || !*preference.AutoUpdate || preference.Origin!="legacy" {
        t.Fatal("Installed shell discarded the legacy automatic update preference",e)
    }
    t.Log("PASS: legacy automatic-update preference survived the installed CEF shell")
    var memoryPreference struct {
        MemorySaver *bool `json:"memory_saver"`
        AutoRelease *bool `json:"auto_release"`
        ReleaseMinutes int `json:"release_minutes"`
    }
    if e=json.Unmarshal(data,&memoryPreference);e!=nil||memoryPreference.MemorySaver==nil||!*memoryPreference.MemorySaver||
        memoryPreference.AutoRelease==nil||!*memoryPreference.AutoRelease||memoryPreference.ReleaseMinutes!=30{
        t.Fatal("Installed shell discarded legacy memory preferences",e)
    }
    t.Log("PASS: legacy memory preferences survived the installed CEF shell")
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
