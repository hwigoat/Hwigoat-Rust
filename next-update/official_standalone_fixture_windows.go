//go:build windows && standalone_update_fixture
// Isolated hosted test build only; no external requests, no production artifact.
package nextupdate
import("bytes";"errors";"io";"net/http";"os";"path/filepath";"strconv";"strings")
type isolatedStandaloneTransport struct{root string}
func (t isolatedStandaloneTransport) RoundTrip(r *http.Request)(*http.Response,error){
 if r.Method!="GET"||!fixedRequest(r.URL){return nil,errors.New("isolated fixed transport rejected URL")}
 paths:=map[string]string{
  apiRoot+"/tags/1.3.1d":"previous/release.json",
  assetRoot+"1.3.1d/"+manifestFile:"previous/"+manifestFile,
  assetRoot+"1.3.1d/"+signatureFile:"previous/"+signatureFile,
  assetRoot+"1.3.1d/"+archiveName("1.3.1d"):"previous/"+archiveName("1.3.1d"),
  apiRoot+"/tags/1.3.1e":"release.json",
  assetRoot+controlTag+"/"+controlFile:controlFile,
  assetRoot+controlTag+"/"+controlSignature:controlSignature,
  assetRoot+"1.3.1e/"+manifestFile:manifestFile,
  assetRoot+"1.3.1e/"+signatureFile:signatureFile,
  assetRoot+"1.3.1e/"+archiveName("1.3.1e"):archiveName("1.3.1e"),
 }
 name,ok:=paths[r.URL.String()];if !ok{return nil,errors.New("unexpected fixture-only fixed URL")}
 p:=filepath.Join(t.root,name)
 b,e:=readRegular(p,artifactMax);if e!=nil{return nil,e}
 return &http.Response{StatusCode:200,Status:"200 OK",Header:http.Header{"Content-Length":[]string{strconv.Itoa(len(b))}},ContentLength:int64(len(b)),Body:io.NopCloser(bytes.NewReader(b)),Request:r},nil
}
func standaloneFixtureOfficialFeed(i *Installer)(*OfficialFeed,bool,error){
 root:=os.Getenv("HWIGOAT_STANDALONE_FIXTURE_ROOT")
 temp:=os.Getenv("RUNNER_TEMP")
 if os.Getenv("GITHUB_ACTIONS")!="true"||os.Getenv("RUNNER_OS")!="Windows"||!filepath.IsAbs(root)||!filepath.IsAbs(temp)||
  !strings.HasPrefix(strings.ToLower(filepath.Clean(root)),strings.ToLower(filepath.Clean(temp))+string(filepath.Separator))||checkRoot(root)!=nil{
   return nil,true,errors.New("fixture transport cannot run outside disposable hosted runner")
 }
 f:=newOfficialFeed(isolatedStandaloneTransport{root},i.key);f.controlStore=i
 return f,true,nil
}
