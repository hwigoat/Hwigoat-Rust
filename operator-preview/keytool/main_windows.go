//go:build windows

// Owner-local enrollment helper. This tool never contacts a network and never
// exports the private key, even during enrollment proof.
package main
import(
 "bytes"
 "crypto/ed25519"
 "crypto/rand"
 "crypto/sha256"
 "encoding/base64"
 "encoding/hex"
 "encoding/json"
 "errors"
 "fmt"
 "io"
 "os"
 "path/filepath"
 "strings"
 "syscall"
 "time"
 "unsafe"
 nextupdate "../../next-update"
)
const domain="Hwigoat owner enrollment proof v1\x00"
const scope="hwigoat-browser-stable-win64"
type blob struct { Size uint32; Data *byte }
var protect=syscall.NewLazyDLL("crypt32.dll").NewProc("CryptProtectData")
var unprotect=syscall.NewLazyDLL("crypt32.dll").NewProc("CryptUnprotectData")
var free=syscall.NewLazyDLL("kernel32.dll").NewProc("LocalFree")
func zero(b []byte){for j:=range b{b[j]=0}}
func crypt(in []byte,decrypt bool)([]byte,error){
 if len(in)==0||len(in)>8192{return nil,errors.New("invalid protected key bytes")}
 src:=blob{uint32(len(in)),&in[0]}
 var dst blob
 var ok uintptr
 if decrypt{ok,_,_=unprotect.Call(uintptr(unsafe.Pointer(&src)),0,0,0,0,1,uintptr(unsafe.Pointer(&dst)))}else{
 ok,_,_=protect.Call(uintptr(unsafe.Pointer(&src)),0,0,0,0,1,uintptr(unsafe.Pointer(&dst)))}
 if ok==0||dst.Data==nil{return nil,errors.New("Windows user-scope key protection failed")}
 defer free.Call(uintptr(unsafe.Pointer(dst.Data)))
 if dst.Size==0||dst.Size>8192{return nil,errors.New("invalid protected result")}
 b:=unsafe.Slice(dst.Data,dst.Size)
 out:=bytes.Clone(b)
 if decrypt{zero(b)}
 return out,nil
}
func read(path string,limit int64)([]byte,error){
 f,e:=os.Open(path);if e!=nil{return nil,e};defer f.Close()
 info,e:=f.Stat();if e!=nil||!info.Mode().IsRegular()||info.Size()>limit{return nil,errors.New("unexpected key/proof file")}
 b,e:=io.ReadAll(io.LimitReader(f,limit+1))
 if e!=nil||int64(len(b))>limit{return nil,errors.New("input too large")}
 return b,nil
}
func decode(path string,v any)error{
 b,e:=read(path,8192);if e!=nil{return e}
 d:=json.NewDecoder(bytes.NewReader(b));d.DisallowUnknownFields()
 if e=d.Decode(v);e!=nil{return e}
 var extra any
 if d.Decode(&extra)!=io.EOF{return errors.New("extra JSON value")}
 return nil
}
func keyPath(dir string)string{return filepath.Join(dir,"owner-key.dpapi")}
func pubPath(dir string)string{return filepath.Join(dir,"owner.pub")}
func encode(b []byte)string{return base64.StdEncoding.EncodeToString(b)}
func parse(s string,size int)([]byte,error){
 b,e:=base64.StdEncoding.Strict().DecodeString(strings.TrimSpace(s))
 if e!=nil||len(b)!=size||encode(b)!=strings.TrimSpace(s){return nil,errors.New("noncanonical key or signature")}
 return b,nil
}
func initialize(dir string,w io.Writer)error{
 if !filepath.IsAbs(dir){return errors.New("use an explicit absolute path for a new private local directory")}
 // A pre-existing path is refused; never replace an existing owner key.
 if e:=os.Mkdir(dir,0700);e!=nil{return e}
 pub,key,e:=ed25519.GenerateKey(rand.Reader);if e!=nil{return e}
 defer zero(key)
 encrypted,e:=crypt(key,false);if e!=nil{return e}
 if e=os.WriteFile(keyPath(dir),encrypted,0600);e!=nil{return e}
 if e=os.WriteFile(pubPath(dir),[]byte(encode(pub)),0600);e!=nil{return e}
 return describe(pub,w)
}
func describe(pub []byte,w io.Writer)error{
 h:=sha256.Sum256(pub)
 return json.NewEncoder(w).Encode(struct{PublicKey string;Fingerprint string;Notice string}{encode(pub),hex.EncodeToString(h[:]),"Public key only. The owner-key.dpapi file stays in the original Windows user account."})
}
func localKey(dir string)(ed25519.PrivateKey,error){
 b,e:=read(keyPath(dir),8192);if e!=nil{return nil,e}
 key,e:=crypt(b,true);if e!=nil||len(key)!=ed25519.PrivateKeySize{zero(key);return nil,errors.New("protected key unavailable for this Windows user")}
 pubFile,e:=read(pubPath(dir),128);if e!=nil{zero(key);return nil,e}
 pub,e:=parse(string(pubFile),ed25519.PublicKeySize);if e!=nil||!bytes.Equal(pub,key[32:]){zero(key);return nil,errors.New("local key/public key mismatch")}
 return ed25519.PrivateKey(key),nil
}
type challenge struct { Scope string;Nonce string;Issued int64;Expires int64 }
type proof struct{Challenge challenge;PublicKey string;Signature string}
func valid(c challenge,n int64)bool{
 b,e:=hex.DecodeString(c.Nonce)
 return e==nil&&len(b)==32&&hex.EncodeToString(b)==c.Nonce&&c.Scope==scope&&c.Issued>0&&c.Issued<=n&&c.Expires>n&&c.Expires-c.Issued<=600
}
func message(c challenge)([]byte,error){b,e:=json.Marshal(c);return append([]byte(domain),b...),e}
func newChallenge(w io.Writer,now int64)error{
 var n [32]byte
 if _,e:=rand.Read(n[:]);e!=nil{return e}
 return json.NewEncoder(w).Encode(challenge{scope,hex.EncodeToString(n[:]),now,now+300})
}
func run(args []string,w io.Writer,now int64)error{
 if len(args)==0{return errors.New("owner-key: init ABSENT_DIRECTORY | public DIRECTORY | challenge | prove DIRECTORY CHALLENGE_JSON | verify CHALLENGE_JSON PROOF_JSON")}
 switch args[0]{
 case "init":
  if len(args)!=2{return errors.New("init ABSENT_DIRECTORY")}
  return initialize(args[1],w)
 case "public":
  if len(args)!=2{return errors.New("public DIRECTORY")}
  b,e:=read(pubPath(args[1]),128);if e!=nil{return e}
  p,e:=parse(string(b),ed25519.PublicKeySize);if e!=nil{return e}
  return describe(p,w)
 case "challenge":
  if len(args)!=1{return errors.New("challenge")}
  return newChallenge(w,now)
 case "prove":
  if len(args)!=3{return errors.New("prove DIRECTORY CHALLENGE_JSON")}
  var c challenge
  if e:=decode(args[2],&c);e!=nil{return e}
  if !valid(c,now){return errors.New("expired or wrong application challenge")}
  k,e:=localKey(args[1]);if e!=nil{return e};defer zero(k)
  m,e:=message(c);if e!=nil{return e}
  return json.NewEncoder(w).Encode(proof{c,encode(k.Public().(ed25519.PublicKey)),encode(ed25519.Sign(k,m))})
 case "sign-grant":
  if len(args)!=4||args[3]!="approve"{return errors.New("sign-grant DIRECTORY GRANT_JSON approve (review exact scope and sequence first)")}
  var g nextupdate.AppMaintenanceGrant;if e:=decode(args[2],&g);e!=nil{return e}
  if g.Scope!=scope||g.FirstSequence==0||g.LastSequence<g.FirstSequence||g.LastSequence-g.FirstSequence>1000||g.Expires<=now||g.Expires-now>86400{return errors.New("grant outside approved app scope/window")}
  op,e:=parse(g.OperatorKey,ed25519.PublicKeySize);if e!=nil{return e}
  k,e:=localKey(args[1]);if e!=nil{return e};defer zero(k)
  if bytes.Equal(op,k[32:]){return errors.New("operator must have an independent key")}
  b,e:=nextupdate.PreviewAppGrantBytes(g);if e!=nil{return e}
  g.Signature=encode(ed25519.Sign(k,b))
  return json.NewEncoder(w).Encode(g)
 case "sign-policy":
  if len(args)!=4||args[3]!="approve"{return errors.New("sign-policy DIRECTORY POLICY_JSON approve (review exact action first)")}
  var p nextupdate.AppMaintenancePolicy;if e:=decode(args[2],&p);e!=nil{return e}
  if p.Scope!=scope||p.Grant!=nil||p.Issued<=0||p.Issued>now||now-p.Issued>300||p.Expires<=now{return errors.New("invalid owner app policy or stale issuance")}
  k,e:=localKey(args[1]);if e!=nil{return e};defer zero(k)
  b,e:=nextupdate.PreviewAppMaintenanceBytes(p);if e!=nil{return e}
  raw,e:=nextupdate.BuildAppMaintenanceEnvelope(p,encode(ed25519.Sign(k,b)),k.Public().(ed25519.PublicKey))
  if e!=nil{return e}
  _,e=w.Write(raw);return e
 case "verify":
  if len(args)!=3{return errors.New("verify CHALLENGE_JSON PROOF_JSON")}
  var c challenge;var p proof
  if e:=decode(args[1],&c);e!=nil{return e};if e:=decode(args[2],&p);e!=nil{return e}
  if c!=p.Challenge||!valid(c,now){return errors.New("challenge mismatch or expired")}
  pub,e:=parse(p.PublicKey,ed25519.PublicKeySize);if e!=nil{return e}
  sig,e:=parse(p.Signature,ed25519.SignatureSize);if e!=nil{return e}
  m,e:=message(c);if e!=nil{return e}
  if !ed25519.Verify(pub,m,sig){return errors.New("enrollment possession proof invalid")}
  // Valid possession is not production authority; a trusted owner-key
  // provisioning process must bind this exact fingerprint once.
  return describe(pub,w)
 default:return errors.New("unknown command")
 }
}
func main(){if e:=run(os.Args[1:],os.Stdout,time.Now().Unix());e!=nil{fmt.Fprintln(os.Stderr,e);os.Exit(1)}}
