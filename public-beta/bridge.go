// Copied only into the generated, dedicated Public Beta installer scaffold.
// The original setup and preview agents remain unchanged.
package main

import (
    "archive/zip"
    "crypto/sha256"
    "encoding/hex"
    "errors"
    "fmt"
    "io"
    "io/fs"
    "os"
    "os/exec"
    "path/filepath"
    "strings"
    "syscall"
)

var betaVersion="1.3.0" // Set explicitly in a dated signed installer build.
var expectedBetaArchiveSHA256 string

func normalBetaPath(path string, directory bool) error{
    info,e:=os.Lstat(path);if e!=nil{return e}
    if data,ok:=info.Sys().(*syscall.Win32FileAttributeData);ok&&data.FileAttributes&0x400!=0{
        return errors.New("Reparse points are not allowed in Public Beta install paths")
    }
    if (directory&&!info.IsDir())||(!directory&&!info.Mode().IsRegular()){return errors.New("Unexpected install path type")}
    return nil
}
func makeBetaDirs(local string,parts ...string)(string,error){
    if !filepath.IsAbs(local){return "",errors.New("LOCALAPPDATA unavailable")}
    if e:=normalBetaPath(local,true);e!=nil{return "",e}
    p:=local
    for _,part:=range parts{
        p=filepath.Join(p,part)
        if e:=os.Mkdir(p,0700);e!=nil&&!os.IsExist(e){return "",e}
        if e:=normalBetaPath(p,true);e!=nil{return "",e}
    }
    return p,nil
}

// An existing stage may only be reused if every file is exactly equal to
// the signed archive, with no extra executable, directory or reparse point.
func verifyBetaTree(bundle *zip.Reader,dest string) error{
    expected:=map[string]*zip.File{}
    for _,z:=range bundle.File{
        if z.Mode().IsDir(){continue}
        if !safeCefName(z.Name,false){return errors.New("Unsafe CEF package member")}
        expected[strings.ToLower(z.Name)]=z
    }
    seen:=map[string]bool{}
    e:=filepath.WalkDir(dest,func(path string,d fs.DirEntry,e error)error{
        if e!=nil{return e}
        if e=normalBetaPath(path,d.IsDir());e!=nil{return e}
        rel,e:=filepath.Rel(dest,path);if e!=nil{return e}
        if d.IsDir(){if rel!="."&&rel!="locales"{return errors.New("Unexpected engine directory")};return nil}
        name:=strings.ToLower(filepath.ToSlash(rel));z:=expected[name]
        if z==nil||seen[name]{return errors.New("Unexpected engine file")}
        seen[name]=true
        in,e:=z.Open();if e!=nil{return e}
        h:=sha256.New()
        n,e:=io.Copy(h,io.LimitReader(in,int64(z.UncompressedSize64)+1));ce:=in.Close()
        if e!=nil||ce!=nil||uint64(n)!=z.UncompressedSize64{return errors.New("Invalid ZIP member")}
        return verifyHash(path,hex.EncodeToString(h.Sum(nil)))
    })
    if e!=nil{return e}
    if len(seen)!=len(expected){return errors.New("Engine files missing")}
    return nil
}

// Only released legacy browser lineages supported by this transition.
func supportedLegacyBetaVersion(version string)bool{
    switch version{
    case "1.2.4","1.2.5","1.2.6","261208_1.2.6b","261209_1.2.6b": return true
    default: return false
    }
}

type betaChecks struct{
    shell func(string)error
    installed func(string)error
}
func installVerifiedBeta(local,root string,bundle *zip.Reader,launcher,launcherSHA256 string,checks betaChecks)error{
    if !IsInitialDeployment(betaVersion){return errors.New("Invalid compiled Public Beta deployment ID")}
    if checks.shell==nil||checks.installed==nil{return errors.New("All verification stages required")}
    prior:=recordedVersion(root)
    if prior!=""&&!supportedLegacyBetaVersion(prior){return fmt.Errorf("Unsupported installed version: %s",prior)}
    base,e:=makeBetaDirs(local,"Programs","Hwigoat Rust");if e!=nil{return e}
    engines,e:=makeBetaDirs(local,"Programs","Hwigoat Rust","cef-engines");if e!=nil{return e}
    dest:=filepath.Join(engines,betaVersion)
    health:=func(exe string)error{
        if e:=verifyBetaTree(bundle,filepath.Dir(exe));e!=nil{return e}
        return checks.shell(exe)
    }
    // Refuse to close a running user browser or replace a reopened process.
    if e=closeBrowser(root);e!=nil{return e}
    if _,e=os.Lstat(dest);os.IsNotExist(e){
        if e=commitCefPreview(bundle,dest,health);e!=nil{return e}
    }else if e!=nil{return e}else{
        if e=health(filepath.Join(dest,"HwigoatRustCef.exe"));e!=nil{return e}
    }
    if e=normalBetaPath(launcher,false);e!=nil{return e}
    if e=verifyHash(launcher,launcherSHA256);e!=nil{return e}
    if e=closeBrowser(root);e!=nil{return e}
    paths:=installTargets(base)
    // Never patch junctions/symlinks or non-regular existing executables.
    for _,p:=range paths{
        if _,e=os.Lstat(p);e==nil{
            if e=normalBetaPath(filepath.Dir(p),true);e!=nil{return e}
            if e=normalBetaPath(p,false);e!=nil{return e}
            if _,e=os.Lstat(p+".previous");e==nil{
                if e=normalBetaPath(p+".previous",false);e!=nil{return e}
            }else if !os.IsNotExist(e){return e}
        }else if !os.IsNotExist(e){return e}
    }
    // The old installer paths and shortcuts are preserved. On any validation
    // failure patchTransaction restores changed binaries; ledger stays old.
    // Keep the staged engine on failed rollback so a launcher is never stranded.
    return patchTransaction(launcher,paths,func()error{
        for _,p:=range paths{
            if e:=verifyHash(p,launcherSHA256);e!=nil{return e}
            if e:=checks.installed(p);e!=nil{return e}
        }
        return writeInstalledVersion(root,betaVersion)
    })
}

func runBetaBridge()error{
    if !IsInitialDeployment(betaVersion){return errors.New("Invalid compiled Public Beta deployment ID")}
    automatic:=false
    localPackage:=""
    args:=os.Args[1:]
    if len(args)>0&&args[0]=="--automatic"{automatic=true;args=args[1:]}
    if len(args)==2&&args[0]=="--bundle-dir"{
        var e error
        localPackage,e=filepath.Abs(args[1]);if e!=nil{return e}
        args=nil
    }
    if len(args)!=0{return errors.New("Unsupported Public Beta installer arguments")}
    // A manual invocation may not race the installed updater. The old agent
    // already holds this gate when it invokes --automatic.
    if !automatic{
        unlock,e:=acquireUpgradeGate();if e!=nil{return e};defer unlock()
    }
    // Both modes defer rather than closing or killing a live browser.
    _=os.Setenv("HWIGOAT_AUTOMATIC","1")
    local:=os.Getenv("LOCALAPPDATA")
    root,e:=makeBetaDirs(local,"HwigoatRustSetup");if e!=nil{return e}
    unlock,e:=acquireSetupLock(root);if e!=nil{return e};defer unlock()
    prior:=recordedVersion(root)
    if automatic&&!supportedLegacyBetaVersion(prior){return errors.New("Public Beta automatic upgrade requires supported 1.2.4, 1.2.5, 1.2.5b, 1.2.5C, or 1.2.5d")}
    if prior!=""&&!supportedLegacyBetaVersion(prior){return errors.New("Public Beta will not replace this installed version")}
    if !automatic&&prior==""{
        for _,p:=range installTargets(filepath.Join(local,"Programs","Hwigoat Rust")){
            if exists(p){return errors.New("Unrecognized existing install; refusing overwrite")}
        }
    }
    key,e:=trustedKey();if e!=nil{return e}
    // The existing updater verifies the bridge itself with the installed
    // Ed25519 key. This bridge independently authenticates the CEF archive.
    // No requirement on Windows publisher signatures and no OS policy change.
    pin,e:=hex.DecodeString(expectedBetaArchiveSHA256)
    if e!=nil||len(pin)!=sha256.Size{return errors.New("Public Beta archive digest is not configured")}
    log,e:=os.OpenFile(filepath.Join(root,"public-beta-install.log"),os.O_CREATE|os.O_WRONLY|os.O_APPEND,0600);if e!=nil{return e};defer log.Close()
    out=log
    report:=func(s string){logf("%s",s);fmt.Println(s)}
    tmp,e:=os.MkdirTemp(root,".beta-install-");if e!=nil{return e};defer os.RemoveAll(tmp)
    prefix:=releaseBase+betaDeploymentTag(betaVersion)+"/"
    get:=func(name string,limit int64)([]byte,error){
        if localPackage!=""{return boundedUpdateRead(filepath.Join(localPackage,name),limit)}
        return fetchUpdate(prefix+name,limit)
    }
    report("Checking signed CEF runtime")
    data,e:=get("cef-preview.json",8192);if e!=nil{return e}
    sig,e:=get("cef-preview.sig",1024);if e!=nil{return e}
    m,e:=verifyManifestType(data,sig,key,"1.2.6",true)
    if e!=nil{return e}
    if m.Version!=betaVersion||m.SHA256!=hex.EncodeToString(pin){return errors.New("Public Beta archive does not match the exact signed installer")}
    zipPath:=filepath.Join(tmp,m.File)
    if localPackage!=""{
        in,e:=os.Open(filepath.Join(localPackage,m.File));if e!=nil{return e}
        defer in.Close()
        info,e:=in.Stat();if e!=nil{return e}
        e=storeAsset(in,info.Size(),zipPath,m,func(int64,int64){},func(){})
        if e!=nil{return e}
    }else{
        report("Downloading CEF runtime; the installed browser is still unchanged")
        if e=downloadAsset(prefix+m.File,zipPath,m,func(int64,int64){},func(){report("Verifying CEF runtime")});e!=nil{return e}
    }
    f,e:=os.Open(zipPath);if e!=nil{return e};defer f.Close()
    archive,e:=verifiedArchive(f,m);if e!=nil{return e}
    launcherDir:=filepath.Join(tmp,"launcher")
    if e=os.Mkdir(launcherDir,0700);e!=nil{return e}
    launcher:=filepath.Join(launcherDir,"Hwigoat Rust.exe")
    if e=os.WriteFile(launcher,prebuiltBinary,0700);e!=nil{return e}
    checks:=betaChecks{
        shell:func(exe string)error{if e:=smokeCEF(exe);e!=nil{return e};return checkIsolatedShell(exe)},
        installed:func(exe string)error{return exec.Command(exe,"--verify-launch").Run()},
    }
    report("Testing runtime, then replacing the existing launchers transactionally")
    launcherDigest:=sha256.Sum256(prebuiltBinary)
    if e=installVerifiedBeta(local,root,archive,launcher,hex.EncodeToString(launcherDigest[:]),checks);e!=nil{logf("Public Beta install failed: %v",e);return e}
    report("Hwigoat Rust 1.3.0 Public Beta installed; original WebView2 data retained")
    if !automatic{
        exe:=filepath.Join(installDir(filepath.Join(local,"Programs","Hwigoat Rust")),"Hwigoat Rust.exe")
        cmd:=exec.Command(exe);cmd.Dir=filepath.Dir(exe)
        if e=cmd.Start();e!=nil{return fmt.Errorf("Installed, but launch failed: %w",e)}
        _=cmd.Process.Release()
    }
    return nil
}

func betaDeploymentTag(id string)string{
    if strings.Contains(id,"_"){return id}
    return "v"+id
}

func main(){
    if e:=runBetaBridge();e!=nil{
        fmt.Fprintln(os.Stderr,"Public Beta install deferred:",e)
        os.Exit(1)
    }
}
