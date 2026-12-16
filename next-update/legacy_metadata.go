package nextupdate

import (
    "bytes"
    "encoding/json"
    "errors"
    "fmt"
    "net/url"
    "os"
    "path/filepath"
    "strings"
    "unicode"
    "unicode/utf8"
)

const (
    legacyProfileName = "HwigoatRust"
    nextProfileName = "HwigoatTheNext131WebView2"
    sessionFileName = "session.json"
    legacySessionMax = 16 << 20
)

type legacyEntry struct {
    URL string `json:"url"`
    Title string `json:"title"`
}

type legacyWindow struct {
    Tabs []legacyEntry `json:"tabs"`
    Active int `json:"active"`
}

type legacyMetadata struct {
    Windows []legacyWindow `json:"windows"`
    Tabs []legacyEntry `json:"tabs"`
    Active int `json:"active"`
    Bookmarks []legacyEntry `json:"bookmarks"`
    History []legacyEntry `json:"history"`
    Shortcuts []legacyEntry `json:"shortcuts"`
    Light bool `json:"light"`
    MemorySaver bool `json:"memory_saver"`
    ReleaseMinutes int `json:"release_minutes"`
    NativeFrame bool `json:"native_frame"`
    AutoRelease bool `json:"auto_release"`
    AutoUpdate bool `json:"auto_update"`
}

func legacyURL(s string) bool {
    if len(s) > 8192 || strings.ContainsRune(s, '\\') ||
        strings.ContainsFunc(s, unicode.IsControl) { return false }
    u, err := url.Parse(s)
    if err != nil || u.Opaque != "" || u.User != nil || (u.Scheme != "http" && u.Scheme != "https") { return false }
    host := strings.TrimRight(strings.ToLower(u.Hostname()), ".")
    switch host {
    case "", "hwigoat.localhost", "hwigoat-test.localhost", "claude.ai", "accounts.google.com",
        "login.microsoftonline.com", "login.live.com", "appleid.apple.com", "auth0.com":
        return false
    }
    if strings.HasSuffix(host, ".auth0.com") || strings.HasSuffix(host, ".claude.ai") { return false }
    // Migration is more conservative than ordinary navigation. Never copy
    // malformed or credential-bearing URL parameters into another profile.
    for _, value := range []string{u.RawQuery, u.Fragment} {
        values, err := url.ParseQuery(value)
        if err != nil { return false }
        for key := range values {
            switch strings.ToLower(key) {
            case "access_token", "refresh_token", "id_token", "oauth_token", "samlresponse",
                "token", "password", "session_state", "code":
                return false
            }
        }
    }
    return true
}

func legacyTitle(s string) string {
    s = strings.Map(func(r rune) rune {
        if unicode.IsControl(r) { return -1 }
        return r
    }, s)
    r := []rune(s)
    if len(r) > 180 { r = r[:180] }
    return string(r)
}

func sanitizedLegacyEntries(entries []legacyEntry, max int) []legacyEntry {
    result := make([]legacyEntry, 0, min(max, len(entries)))
    for _, e := range entries {
        if !legacyURL(e.URL) { continue }
        result = append(result, legacyEntry{URL: e.URL, Title: legacyTitle(e.Title)})
        if len(result) == max { break }
    }
    return result
}

func convertLegacySnapshot(raw []byte) ([]byte, error) {
    raw = bytes.TrimSpace(raw)
    if len(raw) == 0 || len(raw) > legacySessionMax || raw[0] != '{' || !utf8.Valid(raw) {
        return nil, errors.New("legacy browser metadata must be a bounded JSON object")
    }
    source := legacyMetadata{MemorySaver:true, ReleaseMinutes:10}
    if err := json.Unmarshal(raw, &source); err != nil {
        return nil, errors.New("legacy browser metadata is not valid")
    }
    if source.ReleaseMinutes != 3 && source.ReleaseMinutes != 10 && source.ReleaseMinutes != 30 {
        source.ReleaseMinutes = 10
    }
    result := legacyMetadata{
        Windows: []legacyWindow{}, Tabs: []legacyEntry{},
        Bookmarks: sanitizedLegacyEntries(source.Bookmarks, 500),
        History: sanitizedLegacyEntries(source.History, 500),
        Shortcuts: sanitizedLegacyEntries(source.Shortcuts, 50),
        Light:source.Light, MemorySaver:source.MemorySaver, ReleaseMinutes:source.ReleaseMinutes,
        NativeFrame:source.NativeFrame,
        // A new track never inherits its predecessor's update or eviction policy.
        AutoRelease:false, AutoUpdate:false,
    }
    windows := source.Windows
    if len(windows) == 0 {
        windows = []legacyWindow{{Tabs:source.Tabs, Active:source.Active}}
    }
    for _, w := range windows[:min(len(windows), 12)] {
        out := legacyWindow{Tabs:[]legacyEntry{}}
        for index, e := range w.Tabs[:min(len(w.Tabs), 80)] {
            if !legacyURL(e.URL) { continue }
            if index <= w.Active { out.Active = len(out.Tabs) }
            out.Tabs = append(out.Tabs, legacyEntry{URL:e.URL,Title:legacyTitle(e.Title)})
        }
        if len(out.Tabs) != 0 { result.Windows = append(result.Windows, out) }
    }
    if len(result.Windows) != 0 {
        result.Tabs, result.Active = result.Windows[0].Tabs, result.Windows[0].Active
    }
    return json.Marshal(result)
}

// ImportLegacyMetadataOnce is an explicit, post-bootstrap operation on an
// already authenticated Next slot, not a legacy automatic updater entry
// point. Call once before any unmanaged direct launch of Next. The normal
// launcher must take the same servicing lease as OpenActive.
func (i *Installer) ImportLegacyMetadataOnce(local string) (problem error) {
    if err := checkRoot(local); err != nil { return err }
    if err := checkRoot(i.root); err != nil { return err }
    rel, err := filepath.Rel(local, i.root)
    if err != nil || rel == "." || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
        return errors.New("servicing and legacy roots must be separate inside the same local user directory")
    }
    top := strings.ToLower(strings.SplitN(rel, string(filepath.Separator), 2)[0])
    if top == strings.ToLower(legacyProfileName) || top == "hwigoatrustsetup" || top == strings.ToLower(nextProfileName) || top == "programs" {
        return errors.New("installer root overlaps a protected legacy or profile directory")
    }
    lock, err := takeLock(filepath.Join(i.root, activationLock), true)
    if err != nil { return fmt.Errorf("close Next before importing old profile metadata: %w",err) }
    defer lock.Close()
    state, err := i.state()
    if err != nil { return err }
    if _, err = i.verifiedPath(state.Active); err != nil { return err }

    dest := filepath.Join(local, nextProfileName)
    if _, err = os.Lstat(dest); !errors.Is(err, os.ErrNotExist) {
        return errors.New("Next profile already exists or is inaccessible; no replacement permitted")
    }
    source := filepath.Join(local, legacyProfileName)
    if err = checkRoot(source); err != nil { return err }
    raw, err := readRegular(filepath.Join(source, sessionFileName), legacySessionMax)
    if err != nil { return err }
    prepared, err := convertLegacySnapshot(raw)
    if err != nil { return err }

    if err = os.Mkdir(dest, 0700); err != nil { return err }
    ident, err := directoryIdentity(dest)
    if err != nil { return err }
    published := false
    defer func() {
        if published { return }
        if found, err := directoryIdentity(dest); err == nil && os.SameFile(ident,found) {
            if err := os.Remove(dest); err != nil && !errors.Is(err,os.ErrNotExist) {
                problem = errors.Join(problem, errors.New("empty unused Next profile directory could not be cleaned"))
            }
        }
    }()
    // Complete and fsync the new contents before making the known filename
    // visible. Link publishes with no replacement on NTFS.
    f, err := os.CreateTemp(dest, ".legacy-import-")
    if err != nil { return err }
    defer os.Remove(f.Name())
    if err = writeSync(f, prepared); err != nil { return err }
    found, err := directoryIdentity(dest)
    if err != nil || !os.SameFile(ident,found) { return errors.New("Next profile path changed before import") }
    if err = os.Link(f.Name(), filepath.Join(dest, sessionFileName)); err != nil { return err }
    published = true
    return nil
}
