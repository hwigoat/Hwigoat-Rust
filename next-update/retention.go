package nextupdate

import (
    "bytes"
    "context"
    "crypto/sha256"
    "encoding/json"
    "errors"
    "fmt"
    "os"
    "path/filepath"
    "time"
)

// Signed receipts stay locally; no executable or ZIP is needed for an online
// recovery. The ledger's previous pointer and high-water format stay intact.
func (i *Installer) slotReceipt(s slot) (Accepted, []byte, []byte, error) {
    if !validSlot(s) { return Accepted{},nil,nil,errors.New("invalid retained receipt slot") }
    dir:=filepath.Join(i.root,s.Dir)
    if err:=checkRoot(dir);err!=nil {return Accepted{},nil,nil,err}
    raw,err:=readRegular(filepath.Join(dir,manifestFile),manifestMax)
    if err!=nil{return Accepted{},nil,nil,err}
    sig,err:=readRegular(filepath.Join(dir,signatureFile),signatureBytes)
    if err!=nil{return Accepted{},nil,nil,err}
    a,err:=verifyExact(s.Version,raw,sig,i.key)
    return a,raw,sig,err
}

// Validate the exact local state before offering recovery. The authorized
// cleanup removes the executable before its archive. Reject a present
// modified payload, including an impossible executable-only state.
func (i *Installer) recoveryReceipt(s slot)(Accepted,[]byte,[]byte,bool,error){
    a,raw,sig,err:=i.slotReceipt(s)
    if err!=nil{return Accepted{},nil,nil,false,err}
    dir:=filepath.Join(i.root,s.Dir)
    _,exeErr:=os.Lstat(filepath.Join(dir,executable))
    _,zipErr:=os.Lstat(filepath.Join(dir,slotArchive))
    if exeErr==nil && zipErr==nil {
        _,err=i.verifiedPath(s)
        return a,raw,sig,false,err
    }
    if !errors.Is(exeErr,os.ErrNotExist){return Accepted{},nil,nil,false,errors.New("invalid partially retained executable")}
    if zipErr==nil {
        z,err:=readRegular(filepath.Join(dir,slotArchive),a.info.Size)
        if err!=nil{return Accepted{},nil,nil,false,err}
        if _,err=a.ReadExecutable(bytes.NewReader(z));err!=nil{return Accepted{},nil,nil,false,err}
    }else if !errors.Is(zipErr,os.ErrNotExist){return Accepted{},nil,nil,false,zipErr}
    return a,raw,sig,true,nil
}

// Exact historical metadata is not a normal update offer. Only a formerly
// committed signed receipt can authorize this dedicated recovery fetch.
func (f *OfficialFeed) matchRecoveryReceipt(ctx context.Context,a Accepted,raw,sig []byte) error {
    if f==nil || !a.verified {return ErrOfficialOfferChanged}
    tag:=a.Version()
    checked,err:=verifyExact(tag,raw,sig,f.pinned)
    if err!=nil || checked.info!=a.info{return ErrOfficialOfferChanged}
    exact,ok,err:=f.get(ctx,apiRoot+"/tags/"+tag,releaseListLimit,false)
    if err!=nil{return err}
    if !ok{return ErrOfficialOfferChanged}
    var r struct{
        Tag string `json:"tag_name"`
        Draft *bool `json:"draft"`
        Prerelease *bool `json:"prerelease"`
        Assets []struct{
            Name string `json:"name"`
            State string `json:"state"`
            Size int64 `json:"size"`
        } `json:"assets"`
    }
    if json.Unmarshal(exact,&r)!=nil || r.Tag!=tag || r.Draft==nil || *r.Draft || r.Prerelease==nil || *r.Prerelease{return ErrOfficialOfferChanged}
    want:=map[string]int64{manifestFile:int64(len(raw)),signatureFile:int64(len(sig)),a.info.Archive:a.info.Size}
    seen:=map[string]bool{}
    for _,e:=range r.Assets {
        n,needed:=want[e.Name]
        if !needed{continue}
        if seen[e.Name] || e.State!="uploaded" || e.Size!=n{return ErrOfficialOfferChanged}
        seen[e.Name]=true
    }
    if len(seen)!=len(want){return ErrOfficialOfferChanged}
    m,ok,err:=f.asset(ctx,tag,manifestFile,manifestMax,false)
    if err!=nil{return err}
    if !ok || !bytes.Equal(m,raw){return ErrOfficialOfferChanged}
    s,ok,err:=f.asset(ctx,tag,signatureFile,signatureBytes,true)
    if err!=nil{return err}
    if !ok || !bytes.Equal(s,sig){return ErrOfficialOfferChanged}
    return nil
}

func (f *OfficialFeed) downloadRecovery(ctx context.Context,a Accepted,raw,sig []byte)([]byte,error){
    if err:=f.matchRecoveryReceipt(ctx,a,raw,sig);err!=nil{return nil,err}
    z,ok,err:=f.asset(ctx,a.Version(),a.info.Archive,a.info.Size,true)
    if err!=nil{return nil,err}
    if !ok{return nil,ErrOfficialOfferChanged}
    if _,err:=a.ReadExecutable(bytes.NewReader(z));err!=nil{return nil,err}
    if err:=f.matchRecoveryReceipt(ctx,a,raw,sig);err!=nil{return nil,err}
    return z,nil
}

// PruneInactiveOfficial only touches authenticated managed slot payloads,
// never recursive removal, normal profiles, or unmanaged old installations.
// Before removing a previous package, prove the identical signed receipt is
// still offered by the official release endpoint; otherwise retain it.
// Returning an error here is a maintenance failure, not an activation failure.
func (i *Installer) PruneInactiveOfficial(ctx context.Context) (int,error) {
    f,err:=i.OfficialFeed()
    if err!=nil{return 0,err}
    return i.pruneInactive(ctx,f)
}

func (i *Installer) pruneInactive(ctx context.Context,f *OfficialFeed)(int,error){
    if i==nil || ctx==nil || f==nil || !bytes.Equal(f.pinned,i.key){return 0,errors.New("invalid cleanup trust")}
    if err:=checkRoot(i.root);err!=nil{return 0,err}
    lock,err:=takeLock(filepath.Join(i.root,activationLock),true)
    if err!=nil{return 0,err}
    state,err:=i.state()
    if err!=nil{lock.Close();return 0,err}
    if _,err:=i.verifiedPath(state.Active);err!=nil{lock.Close();return 0,err}
    entries,err:=os.ReadDir(i.root)
    closeErr:=lock.Close()
    if err!=nil||closeErr!=nil{return 0,errors.Join(err,closeErr)}
    // Never hold the servicing/launch lock across network requests. A user
    // may reopen the browser immediately. Reacquire exclusively before the
    // bounded deletion and abandon if a launch or commit won the race.
    ctx,cancelAll:=context.WithTimeout(ctx,45*time.Second)
    defer cancelAll()
    removed:=0
    var problems error
    for _,entry:=range entries {
        if ctx.Err()!=nil{return removed,errors.Join(problems,ctx.Err())}
        name:=entry.Name()
        // Never touch any path outside canonical slot inventory.
        if name==state.Active.Dir || !validSlot(slot{"1.3.1",name}) || !entry.IsDir(){continue}
        dir:=filepath.Join(i.root,name)
        if checkRoot(dir)!=nil{continue}
        identity,err:=directoryIdentity(dir)
        if err!=nil{continue}
        files,err:=os.ReadDir(dir)
        if err!=nil{continue}
        allowed:=true
        hasExe,hasZip:=false,false
        for _,file:=range files {
            switch file.Name(){
            case executable:hasExe=true
            case slotArchive:hasZip=true
            case manifestFile,signatureFile:
            default:allowed=false
            }
            info,e:=os.Lstat(filepath.Join(dir,file.Name()))
            if e!=nil || !info.Mode().IsRegular() || indirect(info){allowed=false}
        }
        if !allowed || !hasZip || (!hasExe && len(files)!=3) || (hasExe && len(files)!=4){continue}
        raw,err:=readRegular(filepath.Join(dir,manifestFile),manifestMax)
        if err!=nil{continue}
        var m manifest
        if json.Unmarshal(raw,&m)!=nil{continue}
        tag:=m.Version
        ord,valid:=version(tag)
        floor,_:=version(state.Floor)
        if !valid || newer(ord,floor){continue}
        a,r,sig,err:=i.slotReceipt(slot{tag,name})
        if err!=nil || !bytes.Equal(raw,r){continue}
        z,err:=readRegular(filepath.Join(dir,slotArchive),a.info.Size)
        if err!=nil{continue}
        body,err:=a.ReadExecutable(bytes.NewReader(z))
        if err!=nil{continue}
        if hasExe && verifyStagedFile(filepath.Join(dir,executable),int64(len(body)),sha256.Sum256(body))!=nil{continue}
        // The exact signed package remains downloadable. A metadata or
        // connection failure safely leaves the old local fallback intact.
        check,cancel:=context.WithTimeout(ctx,30*time.Second)
        remote,err:=f.downloadRecovery(check,a,r,sig)
        cancel()
        if err!=nil || !bytes.Equal(z,remote){problems=errors.Join(problems,fmt.Errorf("retain %s: recovery source unavailable",tag));continue}
        n,err:=i.removeInactivePayload(state,slot{tag,name},identity,a,r,sig,z,hasExe)
        removed+=n
        if err!=nil{return removed,errors.Join(problems,err)}
    }
    return removed,problems
}

func (i *Installer) removeInactivePayload(state ledger,s slot,identity os.FileInfo,a Accepted,raw,sig,z []byte,hasExe bool)(int,error){
    lock,err:=takeLock(filepath.Join(i.root,activationLock),true)
    if err!=nil{return 0,fmt.Errorf("cleanup deferred during browser reopening: %w",err)}
    defer lock.Close()
    if s.Dir==state.Active.Dir{return 0,errors.New("active slot cleanup refused")}
    if err=i.requireUnchanged(state,false);err!=nil{return 0,err}
    if _,err=i.verifiedPath(state.Active);err!=nil{return 0,err}
    dir:=filepath.Join(i.root,s.Dir)
    now,e:=directoryIdentity(dir)
    if e!=nil||!os.SameFile(identity,now)||checkRoot(dir)!=nil{return 0,errors.New("slot changed; cleanup refused")}
    // Revalidate original signed content & inventory after network waits.
    b,r,sg,e:=i.slotReceipt(s)
    if e!=nil||b.info!=a.info||!bytes.Equal(r,raw)||!bytes.Equal(sg,sig){return 0,errors.New("slot receipt changed")}
    archive,e:=readRegular(filepath.Join(dir,slotArchive),a.info.Size)
    if e!=nil||!bytes.Equal(archive,z){return 0,errors.New("slot archive changed")}
    body,e:=a.ReadExecutable(bytes.NewReader(archive))
    if e!=nil{return 0,e}
    files,e:=os.ReadDir(dir)
    if e!=nil{return 0,e}
    expected:=map[string]bool{manifestFile:true,signatureFile:true,slotArchive:true}
    if hasExe{expected[executable]=true}
    if len(files)!=len(expected){return 0,errors.New("slot inventory changed")}
    for _,file:=range files{if !expected[file.Name()]{return 0,errors.New("unexpected slot item")}}
    if hasExe&&verifyStagedFile(filepath.Join(dir,executable),int64(len(body)),sha256.Sum256(body))!=nil{return 0,errors.New("slot executable changed")}
    removed:=0
    for _,file:=range []string{executable,slotArchive}{
        if file==executable&&!hasExe{continue}
        now,e:=directoryIdentity(dir)
        if e!=nil||!os.SameFile(identity,now)||checkRoot(dir)!=nil{return removed,errors.New("slot changed; cleanup refused")}
        path:=filepath.Join(dir,file)
        info,e:=os.Lstat(path)
        if e!=nil||!info.Mode().IsRegular()||indirect(info){return removed,errors.New("slot file changed; cleanup refused")}
        if e=os.Remove(path);e!=nil{return removed,e}
        removed++
    }
    return removed,nil
}

// Restore into a new verified slot, never overwrite the receipt-only directory.
func (i *Installer) restoreDownloaded(ctx context.Context, before ledger, a Accepted,raw,sig,z []byte, probe Probe, recheck func()error)(problem error) {
    body,err:=a.ReadExecutable(bytes.NewReader(z))
    if err!=nil{return err}
    dir,err:=os.MkdirTemp(i.root,"next-slot-")
    if err!=nil{return err}
    committed:=false
    defer func(){
        if !committed{for _,name:=range []string{executable,slotArchive,manifestFile,signatureFile,""}{
            if e:=os.Remove(filepath.Join(dir,name));e!=nil&&!errors.Is(e,os.ErrNotExist){problem=errors.Join(problem,e)}
        }}
    }()
    for _,f:=range []struct{name string;data []byte;mode os.FileMode}{
        {manifestFile,raw,0600},{signatureFile,sig,0600},{slotArchive,z,0600},{executable,body,0700},
    }{
        if err=writeExclusive(filepath.Join(dir,f.name),f.data,f.mode);err!=nil{return err}
    }
    next:=slot{a.Version(),filepath.Base(dir)}
    if err=i.ready(ctx,next,probe);err!=nil{return err}
    if err=recheck();err!=nil{return err}
    if err=ctx.Err();err!=nil{return err}
    if _,err=i.verifiedPath(next);err!=nil{return err}
    if err=i.requireUnchanged(before,false);err!=nil{return err}
    if err=i.commit(ledger{Active:next,Previous:&before.Active,Floor:before.Floor});err!=nil{return err}
    committed=true
    return nil
}
