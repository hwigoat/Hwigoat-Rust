//go:build windows
package nextupdate
import(
 "crypto/sha256"
 "encoding/hex"
 "errors"
 "os"
 "path/filepath"
 "testing"
)
func TestStandaloneEntryRejectsForeignBeforeWorkerWrite(t *testing.T){
 root:=filepath.Join(t.TempDir(),FixedEntryRootName);if e:=os.Mkdir(root,0700);e!=nil{t.Fatal(e)}
 pair:=func(entry,worker string)(string,string,string){
  t.Helper();dir:=t.TempDir()
  for n,b:=range map[string]string{"dispatcher.exe":entry,"worker.exe":worker}{if e:=os.WriteFile(filepath.Join(dir,n),[]byte(b),0600);e!=nil{t.Fatal(e)}}
  h1,h2:=sha256.Sum256([]byte(entry)),sha256.Sum256([]byte(worker))
  return dir,hex.EncodeToString(h1[:]),hex.EncodeToString(h2[:])
 }
 d,ed,wd:=pair("MZfixture-entry-one","MZfixture-worker-one")
 entry,e:=InstallFixedEntry(root,d,ed,wd);if e!=nil{t.Fatal(e)}
 d2,ed2,wd2:=pair("MZfixture-entry-two","MZfixture-worker-two")
 if _,e:=InstallFixedEntry(root,d2,ed2,wd2);e==nil{t.Fatal("different occupied entry accepted")}
 p,e:=fixedWorkerPath(root,wd2);if e!=nil{t.Fatal(e)}
 if _,e=os.Lstat(p);!errors.Is(e,os.ErrNotExist){t.Fatal("foreign entry left new worker bytes",e)}
 b,e:=os.ReadFile(entry);if e!=nil||string(b)!="MZfixture-entry-one"{t.Fatal("old entry altered",e)}
 if _,e:=InstallFixedEntry(root,d,ed,wd);e!=nil{t.Fatal("exact repair failed",e)}
}
