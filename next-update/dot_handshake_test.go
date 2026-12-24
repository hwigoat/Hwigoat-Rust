package nextupdate

import (
 "bytes"
 "context"
 "crypto/ed25519"
 "crypto/rand"
 "crypto/sha256"
 "encoding/base64"
 "net/http"
 "os"
 "path/filepath"
 "strconv"
 "testing"
 "time"
)

// Isolated hosted test only. Export public test authority and exact accepted
// signed receipts, never a private key, for the unchanged installed launcher.
func TestDotChallengeReceipt(t *testing.T) {
 out:=os.Getenv("HWIGOAT_DOT_CHALLENGE_DIR")
 id:=os.Getenv("GITHUB_RUN_ID")
 seq,e:=strconv.ParseUint(id,10,64)
 if os.Getenv("GITHUB_ACTIONS")!="true" || out=="" || e!=nil || seq==0 {t.Skip("explicit hosted correlation fixture only")}
 _,i:=legacyInstallerFixture(t)
 pub,priv,e:=ed25519.GenerateKey(rand.Reader);if e!=nil{t.Fatal(e)}
 now:=time.Now()
 if e=i.SetAutomaticPolicy(AutomaticRequiredAfterClose);e!=nil{t.Fatal(e)}
 var candidate []byte
 requests:=0
 feed:=func()(*OfficialFeed,error){
  return newOfficialFeed(transportFunc(func(r *http.Request)(*http.Response,error){
   if r.Method!="GET"||r.URL.String()!=appPolicyURL{t.Fatal("unexpected policy request",r.URL)}
   requests++
   return response(r,200,bytes.Clone(candidate)),nil
  }),pinned),nil
 }
 if e=os.WriteFile(filepath.Join(out,"owner-public.txt"),[]byte(base64.StdEncoding.EncodeToString(pub)),0600);e!=nil{t.Fatal(e)}
 for n,mode:=range []string{"maintenance","resume"} {
  p:=AppMaintenancePolicy{appPolicyScope,seq+uint64(n),now.Unix(),now.Unix(),now.Add(20*time.Minute).Unix(),mode,"",nil}
  msg,e:=PreviewAppMaintenanceBytes(p);if e!=nil{t.Fatal(e)}
  candidate,e=BuildAppMaintenanceEnvelope(p,base64.StdEncoding.EncodeToString(ed25519.Sign(priv,msg)),pub);if e!=nil{t.Fatal(e)}
  decision,e:=i.appMaintenanceWithFeed(context.Background(),pub,"1.3.1d",now,feed)
  if e!=nil||decision.BlockLaunch!=(n==0){t.Fatalf("correlation decision %+v %v",decision,e)}
  accepted,e:=os.ReadFile(filepath.Join(i.root,appPolicyReceipt));if e!=nil||!bytes.Equal(accepted,candidate){t.Fatal("receipt mismatch",e)}
  if e=os.WriteFile(filepath.Join(out,mode+".json"),accepted,0600);e!=nil{t.Fatal(e)}
  t.Logf("DOT_CHALLENGE=%s mode=%s sequence=%d accepted_sha256=%x",id,mode,p.Sequence,sha256.Sum256(accepted))
 }
 if requests!=2{t.Fatal("expected exact two fixed transport requests")}
}
