package nextupdate

import (
    "bytes"
    "context"
    "encoding/json"
    "errors"
    "net/http"
    "os"
    "path/filepath"
    "testing"
)

func receiptFeed(t *testing.T, updates ...updateFixture)*OfficialFeed{
    t.Helper()
    return newOfficialFeed(transportFunc(func(r *http.Request)(*http.Response,error){
        for _,u:=range updates{
            tag:=u.s.Version()
            prefix:=assetRoot+tag+"/"
            switch r.URL.String(){
            case apiRoot+"/tags/"+tag:
                assets:=[]map[string]any{
                    {"name":archiveName(tag),"state":"uploaded","size":len(u.data)},
                    {"name":manifestFile,"state":"uploaded","size":len(u.raw)},
                    {"name":signatureFile,"state":"uploaded","size":len(u.sig)},
                }
                b,_:=json.Marshal(map[string]any{"tag_name":tag,"draft":false,"prerelease":false,"assets":assets})
                return response(r,200,b),nil
            case prefix+manifestFile:return response(r,200,u.raw),nil
            case prefix+signatureFile:return response(r,200,u.sig),nil
            case prefix+archiveName(tag):return response(r,200,u.data),nil
            }
        }
        return response(r,404,nil),nil
    }),pinned)
}

func TestManagedRetentionAndOnlineRollback(t *testing.T){
    ctx:=context.Background()
    i,c:=bootstrap(t)
    s0,_:=i.state()
    d:=makeUpdate(t,"1.3.1d");e:=makeUpdate(t,"1.3.1e")
    if err:=i.ApplyAfterClose(ctx,d.s,bytes.NewReader(d.data),d.lookup,fixtureProbe);err!=nil{t.Fatal(err)}
    s1,_:=i.state()
    if err:=i.ApplyAfterClose(ctx,e.s,bytes.NewReader(e.data),e.lookup,fixtureProbe);err!=nil{t.Fatal(err)}
    s2,_:=i.state()
    profile:=filepath.Join(t.TempDir(),"session.json")
    user:=[]byte("browser-profile-sentinel");if err:=os.WriteFile(profile,user,0600);err!=nil{t.Fatal(err)}
    foreign:=filepath.Join(i.root,"next-slot-12345");if err:=os.Mkdir(foreign,0700);err!=nil{t.Fatal(err)}
    if err:=os.WriteFile(filepath.Join(foreign,"keep.txt"),user,0600);err!=nil{t.Fatal(err)}
    f:=receiptFeed(t,c,d,e)
    l:=mustActive(t,i,"1.3.1e")
    if _,err:=i.pruneInactive(ctx,f);err==nil{t.Fatal("cleanup during live browser")}
    if err:=l.Close();err!=nil{t.Fatal(err)}
    if n,err:=i.pruneInactive(ctx,f);err!=nil||n!=4{t.Fatalf("cleanup removed %d: %v",n,err)}
    for _,s:=range []slot{s0.Active,s1.Active}{
        for _,name:=range []string{executable,slotArchive}{
            if _,err:=os.Stat(filepath.Join(i.root,s.Dir,name));!errors.Is(err,os.ErrNotExist){t.Fatal("old payload remains",s.Version,name,err)}
        }
        if _,_,_,err:=i.slotReceipt(s);err!=nil{t.Fatal("lost signed receipt",err)}
    }
    if s,_:=i.state();s.Active!=s2.Active||s.Floor!="1.3.1e"{t.Fatal("cleanup changed pointer")}
    tag,ok,err:=i.VerifiedRecoveryTarget()
    if err!=nil||!ok||tag!="1.3.1d"{t.Fatal("recovery receipt not exposed",tag,ok,err)}
    // Offline or wrong-version recovery must leave latest active.
    missing:=receiptFeed(t)
    if err:=i.recoverPrevious(ctx,"1.3.1d",fixtureProbe,func()(*OfficialFeed,error){return missing,nil});err==nil{t.Fatal("missing online release accepted")}
    if err:=i.recoverPrevious(ctx,"1.3.1c",fixtureProbe,func()(*OfficialFeed,error){return f,nil});err==nil{t.Fatal("unrequested older receipt accepted")}
    if err:=i.recoverPrevious(ctx,"1.3.1d",func(context.Context,string,string)error{return errors.New("probe failed")},func()(*OfficialFeed,error){return f,nil});err==nil{t.Fatal("failed restore accepted")}
    _=mustActive(t,i,"1.3.1e").Close()
    if err:=i.recoverPrevious(ctx,"1.3.1d",fixtureProbe,func()(*OfficialFeed,error){return f,nil});err!=nil{t.Fatal(err)}
    now,err:=i.state()
    if err!=nil||now.Active.Version!="1.3.1d"||now.Active.Dir==s1.Active.Dir||now.Floor!="1.3.1e"{t.Fatalf("bad recovery state: %+v %v",now,err)}
    _=mustActive(t,i,"1.3.1d").Close()
    if n,err:=i.pruneInactive(ctx,f);err!=nil||n!=2{t.Fatalf("post-rollback cleanup %d: %v",n,err)}
    if n,err:=i.pruneInactive(ctx,f);err!=nil||n!=0{t.Fatalf("cleanup not idempotent: %d %v",n,err)}
    if err:=i.ApplyAfterClose(ctx,e.s,bytes.NewReader(e.data),e.lookup,fixtureProbe);err==nil{t.Fatal("rollback reduced update high-water")}
    for _,path:=range []string{profile,filepath.Join(foreign,"keep.txt")}{
        if b,err:=os.ReadFile(path);err!=nil||!bytes.Equal(b,user){t.Fatal("nonpayload data modified",err)}
    }
}

func TestRetentionDefersWhenExactRecoveryUnavailableOrUnexpectedFile(t *testing.T){
    ctx:=context.Background();i,c:=bootstrap(t);d:=makeUpdate(t,"1.3.1d")
    if err:=i.ApplyAfterClose(ctx,d.s,bytes.NewReader(d.data),d.lookup,fixtureProbe);err!=nil{t.Fatal(err)}
    s,_:=i.state();old:=filepath.Join(i.root,s.Previous.Dir)
    if n,err:=i.pruneInactive(ctx,receiptFeed(t));err==nil||n!=0{t.Fatalf("unsafe cleanup %d %v",n,err)}
    if _,err:=i.verifiedPath(*s.Previous);err!=nil{t.Fatal("offline fallback removed",err)}
    if err:=os.WriteFile(filepath.Join(old,"unexpected.txt"),[]byte("keep"),0600);err!=nil{t.Fatal(err)}
    if n,err:=i.pruneInactive(ctx,receiptFeed(t,c));err!=nil||n!=0{t.Fatalf("unexpected files did not inhibit cleanup %d %v",n,err)}
    if _,err:=i.verifiedPath(*s.Previous);err!=nil{t.Fatal("changed unknown directory",err)}
}

func TestRetentionNetworkDoesNotBlockReopening(t *testing.T){
    ctx:=context.Background();i,c:=bootstrap(t);d:=makeUpdate(t,"1.3.1d")
    if err:=i.ApplyAfterClose(ctx,d.s,bytes.NewReader(d.data),d.lookup,fixtureProbe);err!=nil{t.Fatal(err)}
    f:=receiptFeed(t,c)
    original:=f.client.Transport
    var live *LaunchLease
    f.client.Transport=transportFunc(func(r *http.Request)(*http.Response,error){
        if live==nil{
            l,err:=i.OpenActive()
            if err!=nil{t.Fatal("network cleanup prevents immediate reopen",err)}
            live=l
        }
        return original.RoundTrip(r)
    })
    if n,err:=i.pruneInactive(ctx,f);err==nil||n!=0||live==nil{t.Fatalf("cleanup race was not deferred %d %v",n,err)}
    _=live.Close()
    state,_:=i.state()
    if _,err:=i.verifiedPath(*state.Previous);err!=nil{t.Fatal("active reopen lost rollback copy",err)}
    if n,err:=i.pruneInactive(ctx,receiptFeed(t,c));err!=nil||n!=2{t.Fatalf("cleanup retry failed %d %v",n,err)}
}
