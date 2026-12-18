//go:build windows

// Fixture-only read-only guard exercised against exact publicly installed
// historical cohorts. Not yet wired into any deliverable successor.
package main

import (
    "crypto/sha256"
    "encoding/hex"
    "errors"
    "fmt"
    "io"
    "os"
    "path/filepath"
    "strings"
    "syscall"
)

var blockedAuthentic = map[string]string{
	"1.0.3": "8111b5f68efa894758492577f72560bf2a801a1c6d20a8cb0afaa0a149e25255",
	"1.1.2": "7298d41ad8b4d188ad3f656b6a2dcfde879bbfb4261d3f97b2d5630bd317392f",
	"1.2.4": "d2e14f372027a7c06bf37f675aa6c5924ddf478f7e010c0f2d00061192ab4d63",
	"1.2.6": "3027dba86464e7602ebf7a3c7539bd294585908321647689bb14897b8429bb75",
	"261208_1.2.6b": "ff3a0a42ead084df1f9b2f547b15a1ef9ac2d953201e1e94a9b878a63de8c4ea",
}
const (
    legacyRoot = "HwigoatRustSetup"
    legacyBrowser = "Hwigoat Rust.exe"
    maxLegacyInstaller = 128 << 20
)

func regular(path string, wantDir bool)(os.FileInfo,error) {
    info,err:=os.Lstat(path)
    if err!=nil{return nil,err}
    sys,ok:=info.Sys().(*syscall.Win32FileAttributeData)
    if !ok || sys.FileAttributes&syscall.FILE_ATTRIBUTE_REPARSE_POINT!=0 || info.IsDir()!=wantDir || (!wantDir && !info.Mode().IsRegular()){
        return nil,errors.New("noncanonical Windows install object")
    }
    return info,nil
}
func openExisting(path string)(*os.File,error){
    info,err:=regular(path,false)
    if err!=nil{return nil,err}
    f,err:=os.Open(path)
    if err!=nil{return nil,err}
    got,err:=f.Stat()
    if err!=nil || !os.SameFile(info,got) || !got.Mode().IsRegular(){
        _=f.Close()
        return nil,errors.New("install evidence changed while opening")
    }
    return f,nil
}
func smallExisting(path string,cap int64)(string,error){
    f,err:=openExisting(path)
    if err!=nil{return "",err}
    defer f.Close()
    b,err:=io.ReadAll(io.LimitReader(f,cap+1));if err!=nil||int64(len(b))>cap{return "",errors.New("unreadable/oversized legacy record")}
    return string(b),nil
}
func digestExisting(path string,cap int64)(string,error){
    f,err:=openExisting(path)
    if err!=nil{return "",err}
    defer f.Close()
    sum:=sha256.New()
    n,err:=io.Copy(sum,io.LimitReader(f,cap+1))
    if err!=nil||n<=0||n>cap{return "",errors.New("invalid historical file length")}
    return hex.EncodeToString(sum.Sum(nil)),nil
}
func readEarlyAdmission(local string)(string,string,error) {
    if !filepath.IsAbs(local) {return "","",errors.New("expected absolute local user directory")}
    root:=filepath.Join(local,legacyRoot)
    base:=filepath.Join(local,"Programs","Hwigoat Rust")
    for _,p:=range []string{local,root,filepath.Join(local,"Programs"),base}{
        if _,err:=regular(p,true);err!=nil{return "","",err}
    }
    raw,err:=smallExisting(filepath.Join(root,"installed-version.txt"),64)
    if err!=nil{return "","",err}
    id:=strings.TrimSpace(raw)
    want,ok:=blockedAuthentic[id]
    if !ok{return "","",errors.New("unrecognized historical receipt")}
    ch,err:=smallExisting(filepath.Join(root,"next-channel.txt"),64)
    if !errors.Is(err,os.ErrNotExist) && (err!=nil || ch!="stable"){
        return "","",errors.New("historical stable lane only; do not override an explicit mode")
    }
    agent,err:=digestExisting(filepath.Join(root,"update-agent-"+id+".exe"),maxLegacyInstaller)
    if err!=nil||agent!=want{return "","",errors.New("historical receipt does not match the exact published updater")}
    browser,err:=digestExisting(filepath.Join(base,legacyBrowser),maxLegacyInstaller)
    if err!=nil{return "","",err}
    return id,browser,nil
}
func main(){
    // No browser role, release endpoints, fixture key, or write access.
    if len(os.Args)!=2{fmt.Fprintln(os.Stderr,"want expected exact stock receipt");os.Exit(2)}
    actual,browser,err:=readEarlyAdmission(os.Getenv("LOCALAPPDATA"))
    if err!=nil||actual!=os.Args[1]{fmt.Fprintf(os.Stderr,"EARLY-ADMISSION-REJECT got=%q %v\n",actual,err);os.Exit(2)}
    fmt.Printf("EARLY-ADMISSION %s browser-sha256=%s\n",actual,browser)
}
