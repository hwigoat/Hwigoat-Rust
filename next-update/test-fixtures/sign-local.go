//go:build ignore

// Used only by the no-deploy launcher workflow. The private key exists only
// in this packaging process and is never compiled into the launcher.
package main

import (
	"archive/zip"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io/fs"
	"log"
	"os"
	"path/filepath"
	"regexp"
 "time"
)

var testTag = regexp.MustCompile(`^1\.3\.1[de]$`)

type manifest struct {
	Channel string `json:"channel"`
	Version string `json:"version"`
	Archive string `json:"archive"`
	Size int64 `json:"size"`
	SHA256 string `json:"sha256"`
	Required bool `json:"required"`
}
func must(err error) { if err != nil { log.Fatal(err) } }
func main() {
	if len(os.Args)!=5 { log.Fatal("test signer expects two tag and executable pairs") }
	public, private, err := ed25519.GenerateKey(rand.Reader)
	must(err)
	for j:=1;j<len(os.Args);j+=2 {
		tag, exe := os.Args[j], os.Args[j+1]
		if !testTag.MatchString(tag) { log.Fatal("fixture tag not permitted") }
		b, err := os.ReadFile(exe)
		must(err)
		if len(b)<2 || len(b)>32<<20 || string(b[:2])!="MZ" { log.Fatal("not a bounded Windows browser fixture") }
		dir := filepath.Join(filepath.Dir(exe),"test-bundle-"+tag)
		must(os.Mkdir(dir,0700))
		name := "Hwigoat-The-Next-"+tag+"-Windows-x64.zip"
		f, err := os.Create(filepath.Join(dir,name))
		must(err)
		writer := zip.NewWriter(f)
		h := &zip.FileHeader{Name:"hwigoat-rust.exe",Method:zip.Deflate}
		h.SetMode(fs.FileMode(0644))
		item, err := writer.CreateHeader(h)
		must(err)
		_, err = item.Write(b)
		must(err)
		must(writer.Close())
		must(f.Close())
		z, err := os.ReadFile(filepath.Join(dir,name))
		must(err)
		sum := sha256.Sum256(z)
		m := manifest{"next-webview2-win64-v1",tag,name,int64(len(z)),hex.EncodeToString(sum[:]),true}
		raw, err := json.Marshal(m)
		must(err)
		signature := ed25519.Sign(private,append([]byte("Hwigoat The Next WebView2 update v1\x00"),raw...))
		must(os.WriteFile(filepath.Join(dir,"next-webview2-update.json"),raw,0600))
		must(os.WriteFile(filepath.Join(dir,"next-webview2-update.sig"),[]byte(base64.StdEncoding.EncodeToString(signature)),0600))
	}
	if root:=os.Getenv("HWIGOAT_STANDALONE_FIXTURE_ROOT");root!=""{
  // Only this branch's disposable fixture receives the ephemeral signed
  // product control and immutable newer offer; no network or production key.
  if os.Getenv("GITHUB_ACTIONS")!="true"||os.Getenv("RUNNER_OS")!="Windows"{log.Fatal("hosted fixture only")}
  must(os.Mkdir(root,0700))
  src:=filepath.Join(filepath.Dir(os.Args[4]),"test-bundle-1.3.1e")
  assets:=[]map[string]any{}
  for _,name:=range []string{"next-webview2-update.json","next-webview2-update.sig","Hwigoat-The-Next-1.3.1e-Windows-x64.zip"}{
   b,e:=os.ReadFile(filepath.Join(src,name));must(e);must(os.WriteFile(filepath.Join(root,name),b,0600))
   assets=append(assets,map[string]any{"name":name,"state":"uploaded","size":len(b)})
  }
  release,e:=json.Marshal(map[string]any{"tag_name":"1.3.1e","draft":false,"prerelease":false,"assets":assets});must(e);must(os.WriteFile(filepath.Join(root,"release.json"),release,0600))
  // Prior fixture's exact signed release can be downloaded again after retirement.
  previous:=filepath.Join(root,"previous"); must(os.Mkdir(previous,0700))
  old:=filepath.Join(filepath.Dir(os.Args[2]),"test-bundle-1.3.1d")
  oldAssets:=[]map[string]any{}
  for _,name:=range []string{"next-webview2-update.json","next-webview2-update.sig","Hwigoat-The-Next-1.3.1d-Windows-x64.zip"}{
    b,e:=os.ReadFile(filepath.Join(old,name));must(e);must(os.WriteFile(filepath.Join(previous,name),b,0600))
    oldAssets=append(oldAssets,map[string]any{"name":name,"state":"uploaded","size":len(b)})
  }
  oldRelease,e:=json.Marshal(map[string]any{"tag_name":"1.3.1d","draft":false,"prerelease":false,"assets":oldAssets})
  must(e);must(os.WriteFile(filepath.Join(previous,"release.json"),oldRelease,0600))
  p:=struct{
   Schema uint32 `json:"schema"`
   Channel string `json:"channel"`
   Sequence uint64 `json:"sequence"`
   IssuedAt int64 `json:"issued_at"`
   ExpiresAt int64 `json:"expires_at"`
   Action string `json:"action"`
   Target string `json:"target"`
   MinimumFloor string `json:"minimum_floor"`
  }{1,"next-webview2-win64-v1",1,time.Now().Unix()-1,time.Now().Add(time.Hour).Unix(),"offer","1.3.1e","1.3.1d"}
  b,e:=json.Marshal(p);must(e)
  sig:=ed25519.Sign(private,append([]byte("Hwigoat The Next WebView2 channel policy v1\x00"),b...))
  must(os.WriteFile(filepath.Join(root,"next-webview2-channel-policy.json"),b,0600))
  must(os.WriteFile(filepath.Join(root,"next-webview2-channel-policy.sig"),[]byte(base64.StdEncoding.EncodeToString(sig)),0600))
 }
 fmt.Println(base64.StdEncoding.EncodeToString(public))
}
