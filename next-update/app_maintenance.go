package nextupdate

import (
 "bytes"
 "context"
 "crypto/ed25519"
 "encoding/base64"
 "encoding/json"
 "errors"
 "os"
 "path/filepath"
 "time"
)

const appPolicyDomain="Hwigoat stable application maintenance policy v1\x00"
const appGrantDomain="Hwigoat stable application maintenance delegate v1\x00"
const appPolicyScope="hwigoat-browser-stable-win64"
const appPolicyTag="hwigoat-app-policy"
const appPolicyFile="next-app-maintenance.json"
const appPolicyURL=assetRoot+appPolicyTag+"/"+appPolicyFile
const appPolicyReceipt="next-app-maintenance-receipt-v1"

type AppMaintenanceGrant struct {
 Scope string
 OperatorKey string
 FirstSequence uint64
 LastSequence uint64
 Expires int64
 Signature string
}
type grantBody struct {
 Scope string
 OperatorKey string
 FirstSequence uint64
 LastSequence uint64
 Expires int64
}
type AppMaintenancePolicy struct {
 Scope string
 Sequence uint64
 Issued int64
 Effective int64
 Expires int64
 Mode string
 MinimumVersion string
 Grant *AppMaintenanceGrant
}
type appEnvelope struct {
 Policy AppMaintenancePolicy
 Signature string
}
type AppMaintenanceDecision struct {
 BlockLaunch bool
 AskSafeClose bool
 RequireUpdate bool
 MinimumVersion string
}
func appKey(s string)(ed25519.PublicKey,error){
 b,e:=base64.StdEncoding.Strict().DecodeString(s)
 if e!=nil||len(b)!=ed25519.PublicKeySize||base64.StdEncoding.EncodeToString(b)!=s{return nil,errors.New("invalid app key")}
 return ed25519.PublicKey(b),nil
}
func canonicalSignature(pub ed25519.PublicKey,dom string,body any,s string)bool{
 raw,e:=json.Marshal(body)
 sig,d:=base64.StdEncoding.Strict().DecodeString(s)
 return e==nil && d==nil && len(pub)==ed25519.PublicKeySize && len(sig)==ed25519.SignatureSize && base64.StdEncoding.EncodeToString(sig)==s && ed25519.Verify(pub,append([]byte(dom),raw...),sig)
}
func verifyAppEnvelope(raw []byte, owner ed25519.PublicKey)(appEnvelope,error){
 bad:=errors.New("app maintenance policy rejected")
 var env appEnvelope
 if len(raw)==0||len(raw)>8192||json.Unmarshal(raw,&env)!=nil{return env,bad}
 c,e:=json.Marshal(env)
 if e!=nil||!bytes.Equal(c,raw){return env,bad}
 p:=env.Policy
 if p.Scope!=appPolicyScope||p.Sequence==0||p.Issued<=0||p.Effective<p.Issued||p.Effective-p.Issued>24*3600||p.Expires<=p.Effective||p.Expires-p.Effective>24*3600{return env,bad}
 switch p.Mode {case "maintenance","resume":if p.MinimumVersion!=""{return env,bad};case "required-update":if _,ok:=version(p.MinimumVersion);!ok{return env,bad};default:return env,bad}
 signer:=owner
 if g:=p.Grant;g!=nil {
  if g.Scope!=appPolicyScope||g.FirstSequence==0||g.FirstSequence>p.Sequence||g.LastSequence<p.Sequence||g.LastSequence-g.FirstSequence>1000||g.Expires<p.Expires{return env,bad}
  if !canonicalSignature(owner,appGrantDomain,grantBody{g.Scope,g.OperatorKey,g.FirstSequence,g.LastSequence,g.Expires},g.Signature){return env,bad}
  signer,e=appKey(g.OperatorKey)
  if e!=nil||bytes.Equal(owner,signer){return env,bad}
 }
 if !canonicalSignature(signer,appPolicyDomain,p,env.Signature){return env,bad}
 return env,nil
}
func decideAppPolicy(p AppMaintenancePolicy,current string,now int64)(AppMaintenanceDecision,error){
 if now<p.Effective||now>=p.Expires||p.Mode=="resume"{return AppMaintenanceDecision{},nil}
 if p.Mode=="maintenance"{return AppMaintenanceDecision{BlockLaunch:true,AskSafeClose:true},nil}
 cur,ok:=version(current); min,good:=version(p.MinimumVersion)
 if !ok||!good{return AppMaintenanceDecision{},errors.New("invalid installed version")}
 need:=newer(min,cur)
 return AppMaintenanceDecision{BlockLaunch:need,AskSafeClose:need,RequireUpdate:need,MinimumVersion:p.MinimumVersion},nil
}
// Checks only a fixed application policy asset and only when the existing
// local updater consent allows networking. The owner key is supplied by the
// compiled launcher, not a URL or user-controlled config.
func(i *Installer) AppMaintenance(ctx context.Context,owner ed25519.PublicKey,current string, now time.Time)(AppMaintenanceDecision,error){
 return i.appMaintenanceWithFeed(ctx,owner,current,now,func()(*OfficialFeed,error){return i.OfficialFeed()})
}
func(i *Installer) appMaintenanceWithFeed(ctx context.Context,owner ed25519.PublicKey,current string,now time.Time,makeFeed func()(*OfficialFeed,error))(AppMaintenanceDecision,error){
 if i==nil||ctx==nil||len(owner)!=ed25519.PublicKeySize||makeFeed==nil{return AppMaintenanceDecision{},errors.New("no app policy authority")}
 if e:=checkRoot(i.root);e!=nil{return AppMaintenanceDecision{},e}
 var incoming []byte
 consent,e:=i.AutomaticPolicy()
 if e==nil&&consent==AutomaticRequiredAfterClose{
  request,cancel:=context.WithTimeout(ctx,4*time.Second)
  defer cancel()
  if feed,err:=makeFeed();err==nil{incoming,_,_=feed.get(request,appPolicyURL,8192,false)}
 }
 if c,e:=i.AutomaticPolicy();e!=nil||c!=AutomaticRequiredAfterClose{incoming=nil}
 return i.acceptAppPolicy(owner,current,now.Unix(),incoming)
}
func(i *Installer) acceptAppPolicy(owner ed25519.PublicKey,current string,now int64,incoming []byte)(AppMaintenanceDecision,error){
 lock,e:=takeLock(filepath.Join(i.root,".next-app-maintenance-lock"),true)
 if e!=nil{return AppMaintenanceDecision{},e}
 defer lock.Close()
 path:=filepath.Join(i.root,appPolicyReceipt)
 old,e:=readRegular(path,8192)
 var currentEnv appEnvelope
 if e==nil{
  currentEnv,e=verifyAppEnvelope(old,owner)
  if e!=nil{return AppMaintenanceDecision{},e}
 }else if !errors.Is(e,os.ErrNotExist){return AppMaintenanceDecision{},e}
 // Ignore unusable new records rather than lengthen cached maintenance or
 // turn a bad response into an indefinite outage. Keep the sequence receipt
 // even after expiry.
 if len(incoming)>0{
  candidate,e:=verifyAppEnvelope(incoming,owner)
  if e==nil&&candidate.Policy.Issued<=now+30&&candidate.Policy.Expires>now&&candidate.Policy.Sequence>currentEnv.Policy.Sequence{
   temp,e:=os.CreateTemp(i.root,".next-app-maintenance-")
   if e!=nil{return AppMaintenanceDecision{},e}
   defer os.Remove(temp.Name())
   if e=writeSync(temp,incoming);e!=nil{return AppMaintenanceDecision{},e}
   if e=atomicReplace(temp.Name(),path);e!=nil{return AppMaintenanceDecision{},e}
   currentEnv=candidate
  }
 }
 if currentEnv.Policy.Sequence==0{return AppMaintenanceDecision{},nil}
 return decideAppPolicy(currentEnv.Policy,current,now)
}
// PreviewAppMaintenanceBytes emits the canonical unsigned payload for the
// offline owner console. No signing, publishing, URL, or process action.
func PreviewAppMaintenanceBytes(p AppMaintenancePolicy)([]byte,error){
 raw,err:=json.Marshal(p)
 if err!=nil{return nil,err}
 return append([]byte(appPolicyDomain),raw...),nil
}
// Prepare delegated grant signing payload. Scope sequence and expiry remain narrow.
func PreviewAppGrantBytes(g AppMaintenanceGrant)([]byte,error){
 if g.Signature!="" {return nil,errors.New("grant preparation expects no signature")}
 b,err:=json.Marshal(grantBody{g.Scope,g.OperatorKey,g.FirstSequence,g.LastSequence,g.Expires})
 if err!=nil{return nil,err}
 return append([]byte(appGrantDomain),b...),nil
}
func BuildAppMaintenanceEnvelope(p AppMaintenancePolicy,signature string,owner ed25519.PublicKey)([]byte,error){
 raw,err:=json.Marshal(appEnvelope{p,signature})
 if err!=nil{return nil,err}
 if _,err=verifyAppEnvelope(raw,owner);err!=nil{return nil,err}
 return raw,nil
}
func VerifyAppMaintenancePreview(raw []byte,owner ed25519.PublicKey,installed string,at time.Time)(AppMaintenanceDecision,error){
 env,err:=verifyAppEnvelope(raw,owner)
 if err!=nil{return AppMaintenanceDecision{},err}
 return decideAppPolicy(env.Policy,installed,at.Unix())
}

// HasAppMaintenanceReceipt is a conservative enrollment marker. Even an
// unreadable or damaged receipt must never silently downgrade an enrolled
// installation to ownerless mode; only absence on an ordinary root qualifies.
func(i *Installer) HasAppMaintenanceReceipt()(bool,error){
 if i==nil{return false,errors.New("missing app updater")}
 if e:=checkRoot(i.root);e!=nil{return false,e}
 _,e:=os.Lstat(filepath.Join(i.root,appPolicyReceipt))
 if errors.Is(e,os.ErrNotExist){return false,nil}
 if e!=nil{return false,e}
 return true,nil
}
