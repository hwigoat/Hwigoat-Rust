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
 "strings"
)

// Beta catalog is a separate authorization domain. It cannot authorize the
// stable lane or alter the updater/dispatcher; its format has no URLs,
// command, arguments, destination path, or callbacks.
const betaCatalogDomain = "Hwigoat beta components Windows x64 v1\x00"
const betaCatalogChannel = "next-public-beta-win64-components-v1"
const betaComponentLimit = 64 << 20
const betaCatalogLimit = 8192

type betaComponent struct {
 Kind string `json:"kind"`
 Revision uint64 `json:"revision"`
 ABI uint32 `json:"abi"`
 Size int64 `json:"size"`
 SHA256 string `json:"sha256"`
}
type betaCatalog struct {
 Schema uint32 `json:"schema"`
 Channel string `json:"channel"`
 Tag string `json:"tag"`
 Sequence uint64 `json:"sequence"`
 MinimumUpdaterABI uint32 `json:"minimum_updater_abi"`
 Components []betaComponent `json:"components"`
}
// BetaComponentFloor represents an independently durable local anti-rollback
// floor supplied by the launcher, not by the catalog or another remote source.
type BetaComponentFloor struct { Revision uint64; SHA256 string }
type BetaCatalogAccepted struct { verified bool; value betaCatalog }
func (a BetaCatalogAccepted) Sequence() uint64 { if !a.verified{return 0};return a.value.Sequence }
func (a BetaCatalogAccepted) Tag() string { if !a.verified{return ""};return a.value.Tag }
func betaDigest(s string) bool { b,e:=hex.DecodeString(s);return e==nil && len(b)==sha256.Size && hex.EncodeToString(b)==s }

// VerifyBetaCatalog is transport-only verification. Call with a locally
// pinned beta-specific key, capabilities from the compiled launcher and
// durable local floors. The browser is required; optional renderer/media
// can be authorized only when the actual launcher supports the exact ABI.
func VerifyBetaCatalog(tag string, raw, encoded []byte, betaKey ed25519.PublicKey, updaterABI uint32, supported map[string]uint32, priorSequence uint64, floors map[string]BetaComponentFloor) (BetaCatalogAccepted,error) {
 bad:=errors.New("beta component catalog rejected")
 base:=strings.TrimSuffix(tag,"_pb")
 parsed,ok:=version(base)
 if base==tag || !ok || newer(releaseOrder{1,3,2,0},parsed) || len(raw)==0 || len(raw)>betaCatalogLimit ||
  len(betaKey)!=ed25519.PublicKeySize || len(encoded)!=base64.StdEncoding.EncodedLen(ed25519.SignatureSize) || updaterABI==0 {return BetaCatalogAccepted{},bad}
 sig,err:=base64.StdEncoding.Strict().DecodeString(string(encoded))
 if err!=nil || base64.StdEncoding.EncodeToString(sig)!=string(encoded) || !ed25519.Verify(betaKey,append([]byte(betaCatalogDomain),raw...),sig){return BetaCatalogAccepted{},bad}
 var c betaCatalog
 if err=json.Unmarshal(raw,&c);err!=nil{return BetaCatalogAccepted{},bad}
 canon,err:=json.Marshal(c)
 if err!=nil || !bytes.Equal(canon,raw) || c.Schema!=1 || c.Channel!=betaCatalogChannel || c.Tag!=tag || c.Sequence<=priorSequence ||
  c.MinimumUpdaterABI==0 || c.MinimumUpdaterABI>updaterABI || len(c.Components)<1 || len(c.Components)>3 {return BetaCatalogAccepted{},bad}
 seen:=map[string]bool{};var total int64
 for _,p:=range c.Components {
  switch p.Kind {case "browser","renderer","media":default:return BetaCatalogAccepted{},bad}
  knownABI:=supported[p.Kind]
  if seen[p.Kind] || p.Revision==0 || knownABI==0 || p.ABI!=knownABI || p.Size<=0 || p.Size>betaComponentLimit || !betaDigest(p.SHA256){return BetaCatalogAccepted{},bad}
  if old,ok:=floors[p.Kind];ok && (p.Revision<old.Revision || (p.Revision==old.Revision && p.SHA256!=old.SHA256)){return BetaCatalogAccepted{},bad}
  seen[p.Kind]=true;total+=p.Size
 }
 if !seen["browser"] || total>128<<20{return BetaCatalogAccepted{},bad}
 for kind:=range floors {if !seen[kind]{return BetaCatalogAccepted{},bad}}
 return BetaCatalogAccepted{true,c},nil
}

// ReadComponent validates exact bounded bytes against an accepted catalog.
// No extraction, execution or path is supplied by this API. The typed native
// activation implementation must use independent per-kind fixed slots, a
// shared transaction and a final consent/sequence recheck before commit.
func (a BetaCatalogAccepted) ReadComponent(kind string, r io.Reader) ([]byte,error) {
 if !a.verified || r==nil{return nil,errors.New("missing beta catalog or component")}
 for _,c:=range a.value.Components{if c.Kind==kind{
   data,err:=io.ReadAll(io.LimitReader(r,c.Size+1))
   if err!=nil || int64(len(data))!=c.Size{return nil,errors.New("beta component size invalid")}
   sum:=sha256.Sum256(data)
   if hex.EncodeToString(sum[:])!=c.SHA256{return nil,errors.New("beta component digest invalid")}
   return data,nil
 }}
 return nil,errors.New("component not authorized by beta catalog")
}
