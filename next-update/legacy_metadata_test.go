package nextupdate

import (
    "bytes"
    "context"
    "encoding/json"
    "errors"
    "os"
    "path/filepath"
    "testing"
)

func legacyInstallerFixture(t *testing.T) (string,*Installer) {
    t.Helper()
    local := t.TempDir()
    base := filepath.Join(local,"HwigoatNextServicing")
    if err := os.Mkdir(base,0700); err != nil { t.Fatal(err) }
    i, err := NewInstaller(base,pinned)
    if err != nil { t.Fatal(err) }
    return local,i
}

func writeLegacyFixture(t *testing.T, local string, metadata []byte) string {
    t.Helper()
    path := filepath.Join(local,legacyProfileName)
    if err := os.Mkdir(path,0700); err != nil { t.Fatal(err) }
    dest := filepath.Join(path,sessionFileName)
    if err := os.WriteFile(dest,metadata,0600); err != nil { t.Fatal(err) }
    return dest
}

func fixtureMetadata(base string) []byte {
    meta := map[string]any{
        "windows": []legacyWindow{{Tabs:[]legacyEntry{
            {URL:base+"/saved",Title:"Saved"},
            {URL:base+"/forbidden#access_token=synthetic",Title:"Forbidden"},
            {URL:base+"/selected",Title:"Selected"},
        },Active:2}},
        "bookmarks":[]legacyEntry{{URL:"https://example.org/bookmark?a=b",Title:"Keep\tBookmark"},
            {URL:"https://accounts.google.com/",Title:"Ignore OAuth"},
            {URL:"file:///private",Title:"Ignore local"}},
        "light":true,"memory_saver":false,"release_minutes":30,"native_frame":true,
        "auto_update":true,"auto_release":true,"permissions":map[string]bool{"folder":true},
    }
    payload, _ := json.Marshal(meta)
    return payload
}

func bytesUnchanged(t *testing.T, file string, want []byte) {
    t.Helper()
    data, err := os.ReadFile(file)
    if err != nil || !bytes.Equal(want,data) { t.Fatal("retained fixture bytes changed",err) }
}

func TestLegacyMetadataMigrationIsOneTimeAndNonDestructive(t *testing.T) {
    local, i := legacyInstallerFixture(t)
    src := fixtureMetadata("https://example.org")
    save := writeLegacyFixture(t,local,src)
    if err := i.ImportLegacyMetadataOnce(local); err == nil { t.Fatal("import without verified active slot") }
    c := makeUpdate(t,"1.3.1c")
    if err := i.InstallFirst(context.Background(),c.s,bytes.NewReader(c.data),c.lookup,fixtureProbe); err != nil {
        t.Fatal(err)
    }
    open := mustActive(t,i,"1.3.1c")
    if err := i.ImportLegacyMetadataOnce(local); err == nil { t.Fatal("import while Next owns a live lease") }
    if err := open.Close(); err != nil { t.Fatal(err) }
    if err := i.ImportLegacyMetadataOnce(local); err != nil { t.Fatal(err) }
    bytesUnchanged(t,save,src)
    dest := filepath.Join(local,nextProfileName,sessionFileName)
    data, err := os.ReadFile(dest)
    if err != nil { t.Fatal(err) }
    var decoded legacyMetadata
    if err := json.Unmarshal(data,&decoded); err != nil { t.Fatal(err) }
    if len(decoded.Windows) != 1 || decoded.Windows[0].Active != 1 || len(decoded.Windows[0].Tabs) != 2 ||
        len(decoded.Bookmarks) != 1 || decoded.Bookmarks[0].Title != "KeepBookmark" ||
        !decoded.Light || decoded.MemorySaver || decoded.ReleaseMinutes != 30 || !decoded.NativeFrame ||
        decoded.AutoRelease || decoded.AutoUpdate || bytes.Contains(data,[]byte("permissions")) {
        t.Fatal("incorrect import: ",string(data))
    }
    if err := i.ImportLegacyMetadataOnce(local); err == nil { t.Fatal("existing Next profile replaced") }
    bytesUnchanged(t,dest,data)
    bytesUnchanged(t,save,src)
}

func TestLegacyMetadataRejectsUnsafeOrOversizedInput(t *testing.T) {
    for _, bad := range []string{"null", "[]", "{", "{\"memory_saver\":5}"} {
        if _, err := convertLegacySnapshot([]byte(bad)); err == nil { t.Fatal("accepted",bad) }
    }
    for _, bad := range []string{
        "file:///secret","https://user:pass@example.org/","https://hwigoat.localhost./",
        "https://auth0.com/","https://example.org/#SAMLResponse=secret",
        "https://example.org/?%61ccess_token=secret","https://example.org/?token=secret",
        "https://example.org/\\unsafe","https://example.org/?safe=x;token=hidden",
    } {
        if legacyURL(bad) { t.Fatal("accepted",bad) }
    }
    local,i := legacyInstallerFixture(t)
    src := writeLegacyFixture(t,local,[]byte("{}"))
    c := makeUpdate(t,"1.3.1c")
    if err := i.InstallFirst(context.Background(),c.s,bytes.NewReader(c.data),c.lookup,fixtureProbe); err != nil {
        t.Fatal(err)
    }
    if err := os.Truncate(src,legacySessionMax+1); err != nil { t.Fatal(err) }
    if err := i.ImportLegacyMetadataOnce(local); err == nil { t.Fatal("oversized session imported") }
    if _, err := os.Lstat(filepath.Join(local,nextProfileName)); !errors.Is(err,os.ErrNotExist) { t.Fatal("created Next profile from rejected source") }
}

func TestLegacyMetadataNeverFollowsIndirectProfilePath(t *testing.T) {
    local,i := legacyInstallerFixture(t)
    c := makeUpdate(t,"1.3.1c")
    if err := i.InstallFirst(context.Background(),c.s,bytes.NewReader(c.data),c.lookup,fixtureProbe); err != nil {
        t.Fatal(err)
    }
    elsewhere := t.TempDir()
    if err := os.WriteFile(filepath.Join(elsewhere,sessionFileName),[]byte("{}"),0600); err != nil { t.Fatal(err) }
    if err := os.Symlink(elsewhere,filepath.Join(local,legacyProfileName)); err != nil { t.Skipf("native symlink unavailable: %v",err) }
    if err := i.ImportLegacyMetadataOnce(local); err == nil { t.Fatal("followed indirect legacy profile") }
    if _, err := os.Lstat(filepath.Join(local,nextProfileName)); !errors.Is(err,os.ErrNotExist) { t.Fatal("created Next profile from indirect source") }
}
