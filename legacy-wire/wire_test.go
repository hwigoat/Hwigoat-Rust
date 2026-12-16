package main

import (
    "bytes"
    "crypto/ed25519"
    "crypto/sha256"
    "encoding/base64"
    "encoding/json"
    "fmt"
    "os"
    "path/filepath"
    "testing"
)

// Never a release, production private key, executable or installer. The same
// exact client code handles each of the pinned historical source trees.
const candidateWire = "1.3.1.4"

func fixtureRow(tag, wire string) json.RawMessage {
    return json.RawMessage(fmt.Sprintf(
        `{"tag_name":%q,"draft":false,"prerelease":false,"assets":[{"name":%q},{"name":"update.json"},{"name":"update.sig"}]}`,
        tag, installerName(wire)))
}

func stockRows(t *testing.T) []json.RawMessage {
    t.Helper()
    data, err := os.ReadFile("legacy-stock-feed.json")
    if err != nil { t.Fatal(err) }
    var rows []json.RawMessage
    if err = json.Unmarshal(data, &rows); err != nil { t.Fatal(err) }
    return rows
}

func wireFetch(t *testing.T, rows []json.RawMessage, tag, wire string,
               key ed25519.PrivateKey, requests *[]string) upgradeFetch {
    t.Helper()
    bin := []byte("NOT AN EXE: legacy wire fixture contents")
    m := manifest{Version: wire, File: installerName(wire),
        SHA256: fmt.Sprintf("%x", sha256.Sum256(bin)), Size: int64(len(bin))}
    data, _ := json.Marshal(m)
    index, _ := json.Marshal(rows)
    sig := []byte(base64.StdEncoding.EncodeToString(ed25519.Sign(key, data)))
    prefix := releaseBase + tag + "/"
    return func(u string, limit int64) ([]byte, error) {
        *requests = append(*requests, u)
        var result []byte
        switch u {
        case releaseAPI: result = index
        case prefix+"update.json": result = data
        case prefix+"update.sig": result = sig
        case prefix+m.File: result = bin
        default: return nil, fmt.Errorf("wrong candidate selected: %s", u)
        }
        if int64(len(result)) > limit { return nil, fmt.Errorf("fixture crossed size bound") }
        return result, nil
    }
}

func TestLegacyWireIDOrder(t *testing.T) {
    v, ok := releaseTagVersion("v"+candidateWire)
    if !ok || v != candidateWire || !newer(v, deploymentID) { t.Fatal(deploymentID, v, ok) }
    for _, display := range []string{"1.3.1d", "v1.3.1d", "1.3.1d_pb", "1.3.1.4", "v1.3.1.04"} {
        if _, ok = releaseTagVersion(display); ok { t.Fatal("unsupported tag parsed", display) }
    }
    for _, order := range [][2]string{
        {"261211_1.2.6", canonical125d}, {"261214_1.2.6", "261211_1.2.6"},
        {"1.2.7", "261214_1.2.6"}, {candidateWire, "1.2.7"},
        {"1.3.1.5", candidateWire}, {"1.3.2", "1.3.1.5"},
    } {
        if !newer(order[0],order[1]) || newer(order[1],order[0]) { t.Fatal("bad ordering", order) }
    }
    // Do not silently mix dated and undated same-core tracks; date outranks revision.
    if !newer("261217_1.3.1", "1.3.1.5") || newer("261217_1.2.6", candidateWire) || newer(v,v) {
        t.Fatal("unexpected dated, downgrade or replay ordering")
    }
}

func TestLegacyWireStockDiscovery(t *testing.T) {
    pub, priv, err := ed25519.GenerateKey(nil)
    if err != nil { t.Fatal(err) }
    var requests []string
    root := t.TempDir()
    report := func(string,string,string) {}
    m, err := prepareUpgrade(root, pub, wireFetch(t,stockRows(t),"v1.2.7","1.2.7",priv,&requests),report)
    if err != nil { t.Fatal(err) }
    if deploymentID == "1.2.7" {
        if len(requests) != 1 || m.Version != "" { t.Fatal("replay", m, requests) }
    } else if len(requests) != 4 || m.Version != "1.2.7" {
        t.Fatal("stock candidate missing", m, requests)
    }
}

func TestLegacyWireStageAndProtect(t *testing.T) {
    pub, priv, err := ed25519.GenerateKey(nil)
    if err != nil { t.Fatal(err) }
    _, foreign, err := ed25519.GenerateKey(nil)
    if err != nil { t.Fatal(err) }
    root := t.TempDir()
    files := map[string][]byte{"legacy.exe": []byte("stock executable canary"),
        "browser-profile.json": []byte("stock profile canary")}
    for name, data := range files {
        if err = os.WriteFile(filepath.Join(root,name),data,0600); err != nil { t.Fatal(err) }
    }
    if err = writeInstalledVersion(root,deploymentID); err != nil { t.Fatal(err) }
    tag := "v"+candidateWire
    // A higher but ZIP-only display entry is not an install offer.
    rows := append([]json.RawMessage{
        json.RawMessage(`{"tag_name":"v1.9.9","assets":[{"name":"manual.zip"}]}`),
        fixtureRow(tag,candidateWire),
    },stockRows(t)...)
    report := func(string,string,string) {}
    var requests []string
    m, err := prepareUpgrade(root,pub,wireFetch(t,rows,tag,candidateWire,priv,&requests),report)
    if err != nil || m.Version != candidateWire || len(requests) != 4 { t.Fatal(m,err,requests) }
    got, path, err := pending(root,pub,deploymentID)
    if err != nil || got != m { t.Fatal(got,err) }
    pristine, err := os.ReadFile(path)
    if err != nil || !bytes.HasPrefix(pristine,[]byte("NOT AN EXE")) { t.Fatal("not the inert fixture") }
    requests = nil
    if _, err = prepareUpgrade(root,pub,wireFetch(t,rows,tag,candidateWire,foreign,&requests),report); err == nil {
        t.Fatal("accepted a foreign signature")
    }
    if len(requests) != 3 { t.Fatal("fetched a body for an invalid signature",requests) }
    got, _, err = pending(root,pub,deploymentID)
    if err != nil || got != m { t.Fatal("foreign signature altered previous good queue", got,err) }
    for name, data := range files {
        actual, err := os.ReadFile(filepath.Join(root,name))
        if err != nil || !bytes.Equal(actual,data) { t.Fatal("stock state changed", name, err) }
    }
    if recordedVersion(root) != deploymentID { t.Fatal("staging changed installation receipt") }
}
