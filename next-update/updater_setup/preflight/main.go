// Read-only standalone updater release preflight. No signing or publishing.
package main
import(
 "bytes"
 "crypto/ed25519"
 "crypto/sha256"
 "encoding/base64"
 "encoding/hex"
 "encoding/json"
 "errors"
 "fmt"
 "io"
 "os"
 "strings"
 "time"
 update "../.."
)
const productAnchor="3e91ad3eb28e20a9328cd6ec6ef3b784dbdf0d20647e88452c16c7954cdd073e"
const policyURL="https://github.com/hwigoat/Hwigoat-Rust/releases/download/hwigoat-app-policy/next-app-maintenance.json"
func digest(b []byte)string{h:=sha256.Sum256(b);return hex.EncodeToString(h[:])}
func read(p string,max int64)([]byte,error){
 i,e:=os.Lstat(p);if e!=nil||!i.Mode().IsRegular()||i.Size()<1||i.Size()>max{return nil,errors.New("missing or invalid bounded regular input")}
 f,e:=os.Open(p);if e!=nil{return nil,e};defer f.Close()
 b,e:=io.ReadAll(io.LimitReader(f,max+1));if e!=nil||int64(len(b))!=i.Size(){return nil,errors.New("changed input")}
 return b,nil
}
func public(b []byte)(ed25519.PublicKey,error){
 s:=strings.TrimSpace(string(b));p,e:=base64.StdEncoding.Strict().DecodeString(s)
 if e!=nil||len(p)!=ed25519.PublicKeySize||base64.StdEncoding.EncodeToString(p)!=s{return nil,errors.New("expected canonical public Ed25519 key")}
 return ed25519.PublicKey(p),nil
}
func validate(productText,ownerText,receipt []byte,expectedProduct,expectedOwner string,now time.Time)error{
 p,e:=public(productText);if e!=nil||digest(p)!=expectedProduct{return errors.New("trusted existing product fingerprint mismatch")}
 o,e:=public(ownerText);if e!=nil||digest(o)!=expectedOwner||bytes.Equal(p,o){return errors.New("missing, mismatched or reused owner authority")}
 var env struct{Policy update.AppMaintenancePolicy;Signature string}
 if json.Unmarshal(receipt,&env)!=nil{return errors.New("invalid initial policy")}
 if env.Policy.Mode!="resume"||env.Policy.Grant!=nil||env.Policy.Effective>now.Unix()||env.Policy.Issued>now.Unix()+30||env.Policy.Expires<now.Unix()+120{return errors.New("initial feed must be an effective fresh owner-only resume policy")}
 d,e:=update.VerifyAppMaintenancePreview(receipt,o,"1.3.1d",now)
 if e!=nil||d.BlockLaunch||d.AskSafeClose||d.RequireUpdate{return errors.New("initial signed policy rejected")}
 return nil
}
func run(args []string,w io.Writer)error{
 if len(args)!=4{return errors.New("usage: PRODUCT_PUBLIC_FILE OWNER_PUBLIC_FILE EXPECTED_OWNER_SHA256 INITIAL_SIGNED_RESUME_FILE")}
 p,e:=read(args[0],128);if e!=nil{return e}
 o,e:=read(args[1],128);if e!=nil{return e}
 r,e:=read(args[3],8192);if e!=nil{return e}
 if e=validate(p,o,r,productAnchor,args[2],time.Now());e!=nil{return e}
 pk,_:=public(p);ok,_:=public(o)
 fmt.Fprintf(w,"Preflight public identities only: product=%s owner=%s resume_sha256=%s fixed_endpoint=%s\n",digest(pk),digest(ok),digest(r),policyURL)
 return nil
}
func main(){if e:=run(os.Args[1:],os.Stdout);e!=nil{fmt.Fprintln(os.Stderr,e);os.Exit(1)}}
