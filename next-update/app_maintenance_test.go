package nextupdate
import("bytes";"context";"net/http";"crypto/ed25519";"crypto/rand";"encoding/base64";"encoding/json";"net/url";"testing";"time")
func TestAppMaintenanceBoundaries(t *testing.T){
 _,i:=legacyInstallerFixture(t)
 pub,priv,_:=ed25519.GenerateKey(rand.Reader)
 op,operator,_:=ed25519.GenerateKey(rand.Reader)
 now:=time.Now().Unix()
 sign:=func(p AppMaintenancePolicy,k ed25519.PrivateKey)[]byte{
  b,_:=json.Marshal(p)
  env:=appEnvelope{p,base64.StdEncoding.EncodeToString(ed25519.Sign(k,append([]byte(appPolicyDomain),b...)))}
  out,_:=json.Marshal(env)
  return out
 }
 p:=AppMaintenancePolicy{appPolicyScope,1,now-10,now-5,now+300,"maintenance","",nil}
 apply:=func(at int64,raw []byte,wantBlock,wantUpdate bool){
  t.Helper();d,e:=i.acceptAppPolicy(pub,"1.3.1c",at,raw)
  if e!=nil||d.BlockLaunch!=wantBlock||d.AskSafeClose!=wantBlock||d.RequireUpdate!=wantUpdate{t.Fatalf("decision %+v %v",d,e)}
 }
 apply(now,sign(p,operator),false,false)
 apply(now,sign(p,priv),true,false)
 apply(now,nil,true,false)
 resume:=p;resume.Sequence=2;resume.Mode="resume"
 apply(now,sign(resume,priv),false,false)
 apply(now,sign(p,priv),false,false)
 forged:=p;forged.Sequence=3;forged.Scope="all"
 apply(now,sign(forged,priv),false,false)
 g:=grantBody{appPolicyScope,base64.StdEncoding.EncodeToString(op),3,4,now+600}
 gb,_:=json.Marshal(g);gSig:=base64.StdEncoding.EncodeToString(ed25519.Sign(priv,append([]byte(appGrantDomain),gb...)))
 granted:=p;granted.Sequence=3;granted.Mode="required-update";granted.MinimumVersion="1.3.1d"
 granted.Grant=&AppMaintenanceGrant{g.Scope,g.OperatorKey,g.FirstSequence,g.LastSequence,g.Expires,gSig}
 apply(now,sign(granted,operator),true,true)
 if d,e:=i.acceptAppPolicy(pub,"1.3.1d",now,nil);e!=nil||d.BlockLaunch{t.Fatal("updated app still blocked",e)}
 apply(now+301,nil,false,false)
 apply(now+301,sign(p,priv),false,false)
 revoked:=resume;revoked.Sequence=5;revoked.Expires=now+600
 apply(now+301,sign(revoked,priv),false,false)
 granted.Sequence=6;granted.Expires=now+550
 apply(now+301,sign(granted,operator),false,false)
 for _,s:=range []string{appPolicyURL,appPolicyURL+"?evil=1",appPolicyURL+"/x","https://example.com/next-app-maintenance.json"}{
  u,e:=url.Parse(s);if e!=nil||fixedRequest(u)!=(s==appPolicyURL){t.Fatal("URL boundary",s)}
 }
}

func TestActualAppPolicyFeedAndConsent(t *testing.T){
 _,i:=legacyInstallerFixture(t)
 owner,key,_:=ed25519.GenerateKey(rand.Reader)
 now:=time.Now()
 p:=AppMaintenancePolicy{appPolicyScope,1,now.Unix()-5,now.Unix()-1,now.Unix()+100,"maintenance","",nil}
 bytesFor:=func()[]byte{
  body,_:=PreviewAppMaintenanceBytes(p)
  out,e:=BuildAppMaintenanceEnvelope(p,base64.StdEncoding.EncodeToString(ed25519.Sign(key,body)),owner)
  if e!=nil{t.Fatal(e)}
  return out
 }
 body:=bytesFor()
 hits:=0
 makeFeed:=func()(*OfficialFeed,error){
  return newOfficialFeed(transportFunc(func(r *http.Request)(*http.Response,error){
   hits++
   if r.URL.String()!=appPolicyURL||r.Method!="GET"{t.Fatal("unexpected policy request",r.URL)}
   return response(r,200,bytes.Clone(body)),nil
  }),pinned),nil
 }
 check:=func(want bool){
   t.Helper();d,e:=i.appMaintenanceWithFeed(context.Background(),owner,"1.3.1c",now,makeFeed)
   if e!=nil||d.BlockLaunch!=want{t.Fatalf("decision %+v err %v",d,e)}
 }
 check(false)
 if hits!=0{t.Fatal("default offline not respected")}
 if e:=i.SetAutomaticPolicy(AutomaticRequiredAfterClose);e!=nil{t.Fatal(e)}
 check(true)
 if hits!=1{t.Fatal("fixed endpoint not requested")}
 p.Sequence=2;p.Mode="resume";body=bytesFor()
 check(false)
 if hits!=2{t.Fatal("resume not requested")}
 p.Sequence=1;p.Mode="maintenance";body=bytesFor()
 check(false)
 if e:=i.SetAutomaticPolicy(AutomaticOff);e!=nil{t.Fatal(e)}
 check(false)
 if hits!=3{t.Fatal("networking continued after opt-out")}
}
