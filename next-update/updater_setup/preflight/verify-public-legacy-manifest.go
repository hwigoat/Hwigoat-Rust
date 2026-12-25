//go:build ignore

// Non-mutating audit of already published legacy product manifest signature.
// Does not build, sign, fetch, apply or reinterpret as a Next-channel offer.
package main
import("crypto/ed25519";"crypto/sha256";"encoding/base64";"encoding/hex";"fmt";"os";"strings")
func digest(b []byte)string{h:=sha256.Sum256(b);return hex.EncodeToString(h[:])}
func read(p string,limit int64)[]byte{
 i,e:=os.Lstat(p);if e!=nil||!i.Mode().IsRegular()||i.Size()<1||i.Size()>limit{panic("invalid bounded public input")}
 b,e:=os.ReadFile(p);if e!=nil||int64(len(b))!=i.Size(){panic("public input changed")};return b
}
func main(){
 if len(os.Args)!=4{panic("public key, immutable public manifest, public signature required")}
 key64:=strings.TrimSpace(string(read(os.Args[1],128)))
 key,e:=base64.StdEncoding.Strict().DecodeString(key64)
 if e!=nil||len(key)!=32||base64.StdEncoding.EncodeToString(key)!=key64||digest(key)!="3e91ad3eb28e20a9328cd6ec6ef3b784dbdf0d20647e88452c16c7954cdd073e"{panic("bad public anchor")}
 raw:=read(os.Args[2],8192);sigRaw:=read(os.Args[3],1024)
 if digest(raw)!="4c724e4a77cc3ffba58e4e42267acea2fdf2efbe4e63a5bd5869062a8e4169c3"||digest(sigRaw)!="b48a4d0ab11636cf0a862247be318ff94830b9ab2b77db3566cece0290277140"{panic("published legacy proof bytes changed")}
 sig,e:=base64.StdEncoding.Strict().DecodeString(strings.TrimSpace(string(sigRaw)))
 if e!=nil||len(sig)!=64||!ed25519.Verify(key,raw,sig){panic("published legacy signature rejected")}
 fmt.Println("PASS exact existing v1.2.7 legacy update.json/update.sig verified under audited embedded product public identity. Legacy format only; not a managed Next update offer.")
}
