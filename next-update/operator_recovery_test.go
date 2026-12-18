package nextupdate

import (
 "archive/zip"
 "bytes"
 "crypto/ed25519"
 "crypto/sha256"
 "encoding/base64"
 "encoding/hex"
 "encoding/json"
 "errors"
 "strings"
 "testing"
 "time"
)

type ownerRecoveryFixture struct {
 t *testing.T
 now time.Time
 root, publisher, delegate ed25519.PrivateKey
 trust ownerRecoveryTrust
 command ownerRecoveryCommand
 local ownerRecoveryLocal
 zip []byte
 manifest recoveryDocument
}

func recoveryTestKey(ch byte) ed25519.PrivateKey {
 return ed25519.NewKeyFromSeed(bytes.Repeat([]byte{ch},ed25519.SeedSize))
}

func recoveryTestSign(value any,key ed25519.PrivateKey,domain string) recoveryDocument {
 body,e:=json.Marshal(value)
 if e!=nil{panic(e)}
 return recoveryTestSignBytes(body,key,domain)
}

func recoveryTestSignBytes(body []byte,key ed25519.PrivateKey,domain string) recoveryDocument {
 sig:=ed25519.Sign(key,append([]byte(domain),body...))
 return recoveryDocument{body,[]byte(base64.StdEncoding.EncodeToString(sig))}
}

func makeOwnerRecoveryFixture(t *testing.T) *ownerRecoveryFixture {
 t.Helper()
 f:=&ownerRecoveryFixture{t:t,now:time.Unix(1700000000,0),root:recoveryTestKey('o'),publisher:recoveryTestKey('p'),delegate:recoveryTestKey('d')}
 f.trust=ownerRecoveryTrust{owner:f.root.Public().(ed25519.PublicKey),release:f.publisher.Public().(ed25519.PublicKey)}
 var b bytes.Buffer
 z:=zip.NewWriter(&b)
 w,e:=z.Create(executable);if e!=nil{t.Fatal(e)}
 if _,e=w.Write([]byte("MZ/INERT OWNER RECOVERY FIXTURE/DO NOT EXECUTE"));e!=nil{t.Fatal(e)}
 if e=z.Close();e!=nil{t.Fatal(e)}
 f.zip=b.Bytes()
 digest:=sha256.Sum256(f.zip)
 f.local=ownerRecoveryLocal{scope:strings.Repeat("a",64),activeVersion:"1.3.4",activeArchive:strings.Repeat("b",64),updateFloor:"1.3.5",ledgerKnown:true,lastExitClean:true,isolatedProfileAvailable:true,lastCommandSequence:7,lastGrantGeneration:9}
 q:=recoverySelection{Channel:channel,Scope:f.local.scope,Source:f.local.activeVersion,ActiveArchive:f.local.activeArchive,Target:"1.3.1b",TargetArchive:hex.EncodeToString(digest[:])}
 f.command=ownerRecoveryCommand{Schema:1,Action:"recover-exact-local",Choice:q,Sequence:8,IssuedAt:f.now.Unix()-15,ExpiresAt:f.now.Unix()+100}
 f.manifest=recoveryTestSign(manifest{Channel:channel,Version:q.Target,Archive:archiveName(q.Target),Size:int64(len(f.zip)),SHA256:q.TargetArchive},f.publisher,domain)
 return f
}

func (f *ownerRecoveryFixture) archive() ownerRecoveryArchive {
 return ownerRecoveryArchive{f.manifest.body,f.manifest.signature,bytes.NewReader(f.zip)}
}
func (f *ownerRecoveryFixture) direct() ownerRecoveryProof {
 return ownerRecoveryProof{command:recoveryTestSign(f.command,f.root,recoveryCommandDomain)}
}
func (f *ownerRecoveryFixture) delegated() (ownerRecoveryGrant,ownerRecoveryLease) {
 public:=base64.StdEncoding.EncodeToString(f.delegate.Public().(ed25519.PublicKey))
 g:=ownerRecoveryGrant{Schema:1,ID:strings.Repeat("c",64),Delegate:public,Choice:f.command.Choice,CommandSequence:f.command.Sequence,IssuedAt:f.now.Unix()-60,ExpiresAt:f.now.Unix()+900}
 sig:=recoveryTestSign(g,f.root,recoveryGrantDomain)
 sum:=sha256.Sum256(sig.body)
 lease:=ownerRecoveryLease{Schema:1,ID:g.ID,Scope:g.Choice.Scope,GrantSHA256:hex.EncodeToString(sum[:]),CommandSequence:g.CommandSequence,Generation:10,Active:true,IssuedAt:f.now.Unix()-10,ExpiresAt:f.now.Unix()+55}
 return g,lease
}
func (f *ownerRecoveryFixture) proof(g ownerRecoveryGrant,l ownerRecoveryLease) ownerRecoveryProof {
 gb:=recoveryTestSign(g,f.root,recoveryGrantDomain)
 lb:=recoveryTestSign(l,f.root,recoveryLeaseDomain)
 return ownerRecoveryProof{command:recoveryTestSign(f.command,f.delegate,recoveryCommandDomain),grant:&gb,lease:&lb}
}

func TestOperatorRecoveryExactOlderArchiveIndependentOfPredecessor(t *testing.T) {
 f:=makeOwnerRecoveryFixture(t)
 d,e:=ownerRecoveryAuthorize(f.trust,f.direct(),f.local,f.archive(),f.now)
 if e!=nil||d.selection.Target!="1.3.1b"||d.updateFloor!="1.3.5"||
  d.profileDisposition!="fresh-isolated-profile-only"||d.commandSequence!=8||d.grantGeneration!=9{
  t.Fatalf("wrong non-executing exact recovery decision: %+v %v",d,e)
 }
 f.local.lastCommandSequence=d.commandSequence
 if _,e:=ownerRecoveryAuthorize(f.trust,f.direct(),f.local,f.archive(),f.now);!errors.Is(e,errOwnerRecoveryReplay){t.Fatal("owner command replay was not rejected",e)}
}

func TestOperatorRecoveryStrictOwnerScopeAndCanonicalData(t *testing.T) {
 for _,mode:=range []string{"ordinary release signer","grant wrong domain","purpose","bad scope","wildcard","foreign channel","different active version","different active archive","not older","stale sequence","missing ledger","stale command","future command","noncanonical","extra URL","ambiguous source","anchor reused"}{
  t.Run(mode,func(t *testing.T){
   f:=makeOwnerRecoveryFixture(t)
   domain,key:=recoveryCommandDomain,f.root
   switch mode {
   case "ordinary release signer":key=f.publisher
   case "grant wrong domain":domain=recoveryGrantDomain
   case "purpose":f.command.Action="offer"
   case "bad scope":f.command.Choice.Scope=strings.Repeat("d",64)
   case "wildcard":f.command.Choice.Scope="*"
   case "foreign channel":f.command.Choice.Channel="another-project"
   case "different active version":f.command.Choice.Source="1.3.3"
   case "different active archive":f.command.Choice.ActiveArchive=strings.Repeat("e",64)
   case "not older":f.command.Choice.Target="1.3.5"
   case "stale sequence":f.command.Sequence=6
   case "missing ledger":f.local.ledgerKnown=false
   case "stale command":f.command.ExpiresAt=f.now.Unix()
   case "future command":f.command.IssuedAt=f.now.Unix()+1
   case "anchor reused":f.trust.owner=f.trust.release;key=f.publisher
   }
   blob:=recoveryTestSign(f.command,key,domain)
   switch mode {
   case "noncanonical":blob=recoveryTestSignBytes(append(blob.body,' '),key,domain)
   case "extra URL":blob=recoveryTestSignBytes(append(blob.body[:len(blob.body)-1],[]byte(`,"url":"https://example.test/arbitrary.exe"}`)...),key,domain)
   case "ambiguous source":blob=recoveryTestSignBytes(append(blob.body[:len(blob.body)-1],[]byte(`,"action":"recover-exact-local"}`)...),key,domain)
   }
   if _,e:=ownerRecoveryAuthorize(f.trust,ownerRecoveryProof{command:blob},f.local,f.archive(),f.now);e==nil{t.Fatal("untrusted scope, authority or canonical data accepted")}
  })
 }
}

func TestOperatorRecoveryRejectsUnsafeLocalConditionsAndUnverifiedArchive(t *testing.T){
 for _,mode:=range []string{"unclean close","window open","download active","no clean profile","missing archive","tampered archive","wrong declared digest","owner signed artifact","wrong signed tag"} {
  t.Run(mode,func(t *testing.T){
   f:=makeOwnerRecoveryFixture(t)
   a:=f.archive()
   want:=errOwnerRecoveryUnsafe
   switch mode {
   case "unclean close":f.local.lastExitClean=false
   case "window open":f.local.windows=1
   case "download active":f.local.downloads=1
   case "no clean profile":f.local.isolatedProfileAvailable=false
   case "missing archive":a.localArchive=nil;want=errOwnerRecoveryTarget
   case "tampered archive":b:=append([]byte(nil),f.zip...);b[len(b)-1]^=1;a.localArchive=bytes.NewReader(b);want=errOwnerRecoveryTarget
   case "wrong declared digest":f.command.Choice.TargetArchive=strings.Repeat("f",64);want=errOwnerRecoveryTarget
   case "owner signed artifact":a.signature=recoveryTestSignBytes(a.manifest,f.root,domain).signature;want=errOwnerRecoveryTarget
   case "wrong signed tag":f.command.Choice.Target="1.3.1c";want=errOwnerRecoveryTarget
   }
   if _,e:=ownerRecoveryAuthorize(f.trust,f.direct(),f.local,a,f.now);!errors.Is(e,want){t.Fatalf("expected %v; got %v",want,e)}
  })
 }
}

func TestOperatorRecoveryExplicitScopedDelegateEndsAfterOneUse(t *testing.T){
 f:=makeOwnerRecoveryFixture(t)
 g,l:=f.delegated()
 p:=f.proof(g,l)
 d,e:=ownerRecoveryAuthorize(f.trust,p,f.local,f.archive(),f.now)
 if e!=nil||d.commandSequence!=8||d.grantGeneration!=10{t.Fatal("valid specific grant was not accepted",e)}
 f.local.lastCommandSequence,f.local.lastGrantGeneration=d.commandSequence,d.grantGeneration
 if _,e:=ownerRecoveryAuthorize(f.trust,p,f.local,f.archive(),f.now);!errors.Is(e,errOwnerRecoveryReplay){t.Fatal("consumed grant was not refused",e)}
}

func TestOperatorRecoveryRejectsRevokedExpiredOrTooBroadDelegate(t *testing.T){
 for _,mode:=range []string{"missing status","unknown grant","changed command target","changed sequence","revoked","status expired","grant expired","wrong scope","wrong grant signature","status replay","wrong delegate","overlong status"}{
  t.Run(mode,func(t *testing.T){
   f:=makeOwnerRecoveryFixture(t)
   g,l:=f.delegated()
   switch mode{
   case "unknown grant":l.GrantSHA256=strings.Repeat("e",64)
   case "changed command target":f.command.Choice.Target="1.3.1c"
   case "changed sequence":f.command.Sequence++
   case "revoked":l.Active=false
   case "status expired":l.ExpiresAt=f.now.Unix()
   case "grant expired":g.ExpiresAt=f.now.Unix()
   case "wrong scope":l.Scope=strings.Repeat("d",64)
   case "status replay":l.Generation=f.local.lastGrantGeneration
   case "overlong status":l.ExpiresAt=f.now.Unix()+121
   }
   p:=f.proof(g,l)
   switch mode{
   case "missing status":p.lease=nil
   case "wrong grant signature":bad:=recoveryTestSign(g,f.publisher,recoveryGrantDomain);p.grant=&bad
   case "wrong delegate":p.command=recoveryTestSign(f.command,recoveryTestKey('u'),recoveryCommandDomain)
   }
   if _,e:=ownerRecoveryAuthorize(f.trust,p,f.local,f.archive(),f.now);e==nil{t.Fatal("unauthorized delegated decision accepted")}
  })
 }
}
