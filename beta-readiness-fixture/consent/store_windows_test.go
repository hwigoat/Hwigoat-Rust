//go:build windows

package consent

import ("errors";"os";"path/filepath";"testing")

func TestSeparateStoreRestartAndRevocation(t *testing.T){
 local:=t.TempDir()
 stable:=filepath.Join(local,"HwigoatTheNextUpdater")
 beta:=filepath.Join(local,RootName)
 if e:=os.MkdirAll(stable,0700);e!=nil{t.Fatal(e)}
 if e:=os.MkdirAll(beta,0700);e!=nil{t.Fatal(e)}
 sentinel:=filepath.Join(stable,"next-active-v1.json")
 if e:=os.WriteFile(sentinel,[]byte("unchanged"),0600);e!=nil{t.Fatal(e)}
 s,e:=Open(local);if e!=nil{t.Fatal(e)}
 if _,e=s.Snapshot();!errors.Is(e,ErrNotEnabled){t.Fatalf("new store: %v",e)}
 if e=s.Set(true);e!=nil{t.Fatal(e)}
 again,e:=Open(local);if e!=nil{t.Fatal(e)}
 grant,e:=again.Snapshot();if e!=nil{t.Fatal(e)}
 calls:=0
 start:=func()error{calls++;return nil}
 if e=again.Start(grant,start);e!=nil||calls!=1{t.Fatalf("start with opt-in: %v %d",e,calls)}
 if e=s.Set(false);e!=nil{t.Fatal(e)}
 if e=again.Start(grant,start);!errors.Is(e,ErrChanged)||calls!=1{t.Fatalf("revoked start: %v %d",e,calls)}
 if e=s.Set(true);e!=nil{t.Fatal(e)}
 if e=again.Start(grant,start);!errors.Is(e,ErrChanged)||calls!=1{t.Fatalf("regrant revived stale launch: %v %d",e,calls)}
 fresh,e:=s.Snapshot();if e!=nil{t.Fatal(e)}
 if e=again.Start(fresh,start);e!=nil||calls!=2{t.Fatalf("fresh launch: %v %d",e,calls)}
 if e=os.WriteFile(filepath.Join(beta,recordName),[]byte(`{"enabled":true}`),0600);e!=nil{t.Fatal(e)}
 if _,e=s.Snapshot();e==nil{t.Fatal("malformed persisted approval accepted")}
 if e=s.Start(fresh,start);e==nil||calls!=2{t.Fatal("corrupt consent caused a launch")}
 if got,e:=os.ReadFile(sentinel);e!=nil||string(got)!="unchanged"{t.Fatal("stable pointer changed")}
}
