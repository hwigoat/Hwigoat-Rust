package nextupdate

import (
 "bytes"
 "crypto/ed25519"
 "crypto/sha256"
 "encoding/base64"
 "encoding/hex"
 "encoding/json"
 "errors"
 "io"
 "time"
)

const (
 recoveryCommandDomain = "Hwigoat The Next WebView2 owner recovery command v1\x00"
 recoveryGrantDomain = "Hwigoat The Next WebView2 owner recovery grant v1\x00"
 recoveryLeaseDomain = "Hwigoat The Next WebView2 owner recovery grant status v1\x00"
 recoveryDocumentMax = 2048
 recoveryProfileMode = "fresh-isolated-profile-only"
)

var (
 errOwnerRecoveryProof = errors.New("invalid owner recovery proof")
 errOwnerRecoveryReplay = errors.New("recovery sequence or current delegation status is missing or already consumed")
 errOwnerRecoveryUnsafe = errors.New("recovery requires a clean idle browser and a separate fresh profile")
 errOwnerRecoveryTarget = errors.New("exact local signed recovery archive unavailable")
)

// This package-private verifier is not wired into the client or the network.
// Owner and release are separate independently provisioned trust anchors.
type ownerRecoveryTrust struct {
 owner, release ed25519.PublicKey
}

type recoverySelection struct {
 Channel string `json:"channel"`
 Scope string `json:"scope"`
 Source string `json:"source"`
 ActiveArchive string `json:"active_archive"`
 Target string `json:"target"`
 TargetArchive string `json:"target_archive"`
}

type ownerRecoveryCommand struct {
 Schema uint32 `json:"schema"`
 Action string `json:"action"`
 Choice recoverySelection `json:"choice"`
 Sequence uint64 `json:"sequence"`
 IssuedAt int64 `json:"issued_at"`
 ExpiresAt int64 `json:"expires_at"`
}

type ownerRecoveryGrant struct {
 Schema uint32 `json:"schema"`
 ID string `json:"grant_id"`
 Delegate string `json:"delegate"`
 Choice recoverySelection `json:"choice"`
 CommandSequence uint64 `json:"command_sequence"`
 IssuedAt int64 `json:"issued_at"`
 ExpiresAt int64 `json:"expires_at"`
}

type ownerRecoveryLease struct {
 Schema uint32 `json:"schema"`
 ID string `json:"grant_id"`
 Scope string `json:"scope"`
 GrantSHA256 string `json:"grant_sha256"`
 CommandSequence uint64 `json:"command_sequence"`
 Generation uint64 `json:"generation"`
 Active bool `json:"active"`
 IssuedAt int64 `json:"issued_at"`
 ExpiresAt int64 `json:"expires_at"`
}

type recoveryDocument struct { body, signature []byte }

type ownerRecoveryProof struct {
 command recoveryDocument
 grant, lease *recoveryDocument
}

// A future caller must read this from the current verified install and an
// already-provisioned durable replay ledger under the last-close transaction.
// The verifier performs no I/O to obtain it and never assumes a missing
// ledger means a first use. A trusted caller is not yet shipped.
type ownerRecoveryLocal struct {
 scope, activeVersion, activeArchive, updateFloor string
 ledgerKnown, lastExitClean, isolatedProfileAvailable bool
 windows, downloads uint32
 lastCommandSequence, lastGrantGeneration uint64
}

// Only an already locally retained archive. A future catalog must map the
// exact version/hash to these bytes; remote addresses and caller paths are
// not protocol fields. The signed manifest & archive bytes are rechecked.
type ownerRecoveryArchive struct {
 manifest, signature []byte
 localArchive io.Reader
}

// No contents, program arguments, paths, network location or capability to
// execute. A later transaction must revalidate and atomically consume the
// sequence/lease before any transition. Normal update floor never changes.
type ownerRecoveryDecision struct {
 selection recoverySelection
 updateFloor, profileDisposition string
 commandSequence, grantGeneration uint64
 validUntil int64
}

func recoveryTime(issued, expires int64, now time.Time, max time.Duration) bool {
 n:=now.Unix()
 return issued>0 && issued<=n && expires>n && expires-issued<=int64(max/time.Second)
}

func recoveryHex(s string) bool {
 if len(s)!=2*sha256.Size {return false}
 b,e:=hex.DecodeString(s)
 return e==nil && hex.EncodeToString(b)==s
}

func recoveryKey(s string) (ed25519.PublicKey,error) {
 if len(s)!=base64.StdEncoding.EncodedLen(ed25519.PublicKeySize) {return nil,errOwnerRecoveryProof}
 b,e:=base64.StdEncoding.Strict().DecodeString(s)
 if e!=nil || len(b)!=ed25519.PublicKeySize || base64.StdEncoding.EncodeToString(b)!=s {return nil,errOwnerRecoveryProof}
 return ed25519.PublicKey(b),nil
}

func verifyRecoveryDoc[T any](doc recoveryDocument, key ed25519.PublicKey, domain string) (T,error) {
 var out T
 if len(doc.body)==0||len(doc.body)>recoveryDocumentMax||len(doc.signature)!=signatureBytes||len(key)!=ed25519.PublicKeySize{
  return out,errOwnerRecoveryProof
 }
 b,e:=base64.StdEncoding.Strict().DecodeString(string(doc.signature))
 if e!=nil||len(b)!=ed25519.SignatureSize||base64.StdEncoding.EncodeToString(b)!=string(doc.signature)||
  !ed25519.Verify(key,append([]byte(domain),doc.body...),b){return out,errOwnerRecoveryProof}
 if e=json.Unmarshal(doc.body,&out);e!=nil {return out,errOwnerRecoveryProof}
 canon,e:=json.Marshal(out)
 if e!=nil || !bytes.Equal(doc.body,canon) {return out,errOwnerRecoveryProof}
 return out,nil
}

func ownerRecoveryAuthorize(trust ownerRecoveryTrust, proof ownerRecoveryProof, local ownerRecoveryLocal, archive ownerRecoveryArchive, now time.Time) (ownerRecoveryDecision,error) {
 var reject ownerRecoveryDecision
 if len(trust.owner)!=ed25519.PublicKeySize||len(trust.release)!=ed25519.PublicKeySize||bytes.Equal(trust.owner,trust.release) {
  return reject,errOwnerRecoveryProof
 }
 signer:=trust.owner
 generation:=local.lastGrantGeneration
 var grant ownerRecoveryGrant
 var leaseEnd int64
 if (proof.grant==nil)!=(proof.lease==nil){return reject,errOwnerRecoveryProof}
 if proof.grant!=nil {
  g,e:=verifyRecoveryDoc[ownerRecoveryGrant](*proof.grant,trust.owner,recoveryGrantDomain)
  if e!=nil||g.Schema!=1||!recoveryHex(g.ID)||!recoveryTime(g.IssuedAt,g.ExpiresAt,now,24*time.Hour){return reject,errOwnerRecoveryProof}
  k,e:=recoveryKey(g.Delegate)
  if e!=nil||bytes.Equal(k,trust.owner)||bytes.Equal(k,trust.release){return reject,errOwnerRecoveryProof}
  lease,e:=verifyRecoveryDoc[ownerRecoveryLease](*proof.lease,trust.owner,recoveryLeaseDomain)
  sum:=sha256.Sum256(proof.grant.body)
  if e!=nil||lease.Schema!=1||!lease.Active||lease.ID!=g.ID||lease.Scope!=g.Choice.Scope||
   lease.GrantSHA256!=hex.EncodeToString(sum[:])||lease.CommandSequence!=g.CommandSequence||
   lease.IssuedAt<g.IssuedAt||lease.ExpiresAt>g.ExpiresAt||
   !recoveryTime(lease.IssuedAt,lease.ExpiresAt,now,2*time.Minute){return reject,errOwnerRecoveryProof}
  if lease.Generation<=local.lastGrantGeneration{return reject,errOwnerRecoveryReplay}
  signer,grant,generation,leaseEnd=k,g,lease.Generation,lease.ExpiresAt
 }
 c,e:=verifyRecoveryDoc[ownerRecoveryCommand](proof.command,signer,recoveryCommandDomain)
 if e!=nil||c.Schema!=1||c.Action!="recover-exact-local"||!recoveryTime(c.IssuedAt,c.ExpiresAt,now,30*time.Minute){return reject,errOwnerRecoveryProof}
 if proof.grant!=nil&&(c.Choice!=grant.Choice||c.Sequence!=grant.CommandSequence||
  c.IssuedAt<grant.IssuedAt||c.ExpiresAt>grant.ExpiresAt){return reject,errOwnerRecoveryProof}
 if !local.ledgerKnown||c.Sequence<=local.lastCommandSequence{return reject,errOwnerRecoveryReplay}
 q:=c.Choice
 src,sOK:=version(q.Source)
 dst,dOK:=version(q.Target)
 floor,fOK:=version(local.updateFloor)
 if q.Channel!=channel||!recoveryHex(q.Scope)||q.Scope!=local.scope||
  q.Source!=local.activeVersion||!recoveryHex(q.ActiveArchive)||q.ActiveArchive!=local.activeArchive||
  !recoveryHex(q.TargetArchive)||q.TargetArchive==q.ActiveArchive||!sOK||!dOK||!fOK||
  !newer(src,dst)||newer(src,floor){return reject,errOwnerRecoveryProof}
 if !local.lastExitClean||local.windows!=0||local.downloads!=0||!local.isolatedProfileAvailable {
  return reject,errOwnerRecoveryUnsafe
 }
 a,e:=verifyExact(q.Target,archive.manifest,archive.signature,trust.release)
 if e!=nil||a.info.SHA256!=q.TargetArchive||archive.localArchive==nil{return reject,errOwnerRecoveryTarget}
 if _,e=a.ReadExecutable(archive.localArchive);e!=nil{return reject,errOwnerRecoveryTarget}
 deadline:=c.ExpiresAt
 if leaseEnd>0&&leaseEnd<deadline{deadline=leaseEnd}
 return ownerRecoveryDecision{selection:q,updateFloor:local.updateFloor,profileDisposition:recoveryProfileMode,
  commandSequence:c.Sequence,grantGeneration:generation,validUntil:deadline},nil
}
