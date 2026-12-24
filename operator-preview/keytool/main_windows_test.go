//go:build windows
package main
import("bytes";"encoding/json";"encoding/base64";"crypto/ed25519";"crypto/rand";"os";"os/exec";"path/filepath";"testing";"time"; nextupdate "../../next-update")
func TestOwnerLocalEnrollment(t *testing.T){
 root:=t.TempDir();bin:=filepath.Join(root,"owner-key.exe")
 if b,e:=exec.Command("go","build","-o",bin,".").CombinedOutput();e!=nil{t.Fatal(e,string(b))}
 call:=func(want bool,args ...string)[]byte{
  t.Helper();c:=exec.Command(bin,args...);var stderr bytes.Buffer;c.Stderr=&stderr
  b,e:=c.Output();if (e==nil)!=want{t.Fatal(args[0],e,stderr.String())};if !want&&len(b)!=0{t.Fatal("refusal returned data")};return b
 }
 put:=func(name string,b []byte)string{t.Helper();p:=filepath.Join(root,name);if e:=os.WriteFile(p,b,0600);e!=nil{t.Fatal(e)};return p}
 js:=func(name string,v any)string{t.Helper();b,e:=json.Marshal(v);if e!=nil{t.Fatal(e)};return put(name,b)}
 dir:=filepath.Join(root,"private")
 pubOut:=call(true,"init",dir);call(false,"init",dir)
 if bytes.Contains(pubOut,[]byte("PRIVATE KEY")){t.Fatal("secret output")}
 var info struct{PublicKey string;Fingerprint string}
 if e:=json.Unmarshal(pubOut,&info);e!=nil{t.Fatal(e)}
 pub,e:=base64.StdEncoding.DecodeString(info.PublicKey);if e!=nil||len(pub)!=32{t.Fatal("public key invalid")}
 sealed,e:=os.ReadFile(keyPath(dir));if e!=nil{t.Fatal(e)}
 private,e:=localKey(dir);if e!=nil{t.Fatal(e)}
 if bytes.Contains(sealed,private)||bytes.Contains(pubOut,private){t.Fatal("unprotected private bytes")}
 zero(private)
 ch:=call(true,"challenge");chFile:=put("challenge.json",ch)
 proof:=call(true,"prove",dir,chFile);proofFile:=put("proof.json",proof)
 check:=call(true,"verify",chFile,proofFile)
 if !bytes.Contains(check,[]byte(info.Fingerprint)){t.Fatal("fingerprint differs")}
 another:=put("another.json",call(true,"challenge"));call(false,"verify",another,proofFile)
 var old challenge
 if e=json.Unmarshal(ch,&old);e!=nil{t.Fatal(e)}
 old.Issued-=900;old.Expires-=900
 call(false,"prove",dir,js("expired.json",old))
 op,priv,_:=ed25519.GenerateKey(rand.Reader);defer zero(priv)
 n:=time.Now().Unix()
 g:=nextupdate.AppMaintenanceGrant{Scope:scope,OperatorKey:encode(op),FirstSequence:2,LastSequence:4,Expires:n+120}
 gf:=js("grant.json",g);call(false,"sign-grant",dir,gf,"cancel")
 signed:=call(true,"sign-grant",dir,gf,"approve")
 if e=json.Unmarshal(signed,&g);e!=nil{t.Fatal(e)}
 p:=nextupdate.AppMaintenancePolicy{Scope:scope,Sequence:2,Issued:n,Effective:n,Expires:n+60,Mode:"maintenance",Grant:&g}
 m,e:=nextupdate.PreviewAppMaintenanceBytes(p);if e!=nil{t.Fatal(e)}
 raw,e:=nextupdate.BuildAppMaintenanceEnvelope(p,encode(ed25519.Sign(priv,m)),pub);if e!=nil{t.Fatal(e)}
 if d,e:=nextupdate.VerifyAppMaintenancePreview(raw,pub,"1.3.1d",time.Unix(n,0));e!=nil||!d.BlockLaunch{t.Fatal("grant does not authorize exact app",e)}
 p.Grant=nil;p.Sequence=5;p.Mode="resume"
 ownerRaw:=call(true,"sign-policy",dir,js("policy.json",p),"approve")
 if d,e:=nextupdate.VerifyAppMaintenancePreview(ownerRaw,pub,"1.3.1d",time.Unix(n,0));e!=nil||d.BlockLaunch{t.Fatal("owner resume not accepted",e)}
 p.Scope="all";call(false,"sign-policy",dir,js("bad.json",p),"approve")
}
