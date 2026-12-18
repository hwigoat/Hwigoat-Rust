//go:build windows

package main

import (
 "archive/zip"
 "context"
 "crypto/ed25519"
 "crypto/sha256"
 "encoding/base64"
 "encoding/hex"
 "encoding/json"
 "errors"
 "io"
 "os"
 "os/exec"
 "path/filepath"
 "regexp"
 "strings"
 "syscall"
 "time"

 update ".."
)

const titleInstalledCEF = "설치형 휘고트 CEF 베타 데이터 가져오기"
const legacyAnchor = "3e91ad3eb28e20a9328cd6ec6ef3b784dbdf0d20647e88452c16c7954cdd073e"
const betaArchiveHash = "433c37ee557ee275e101c40b8911cdabed84c26696a4125e4af1ef807baa6842"
const betaArchiveSize int64 = 252666355
const betaBootstrap = "Hwigoat-The-Next-1.3.0b-pb-Windows-x64/HwigoatRustCef.exe"
var embeddedPublicKey = regexp.MustCompile(`[A-Za-z0-9+/]{43}=`)

func installedCEFPath(cache string) (string,string,error) {
 if !filepath.IsAbs(cache){return "","",errors.New("invalid local app directory")}
 root:=filepath.Join(cache,"HwigoatRustSetup")
 dir:=root
 for _,p:=range []string{"","next-130b","installed","data","HwigoatRust-Cef-1.3.0-PublicBeta"} {
  dir=filepath.Join(dir,p)
  if err:=plainInstalledCEF(dir,true);err!=nil{return "","",err}
 }
 return root,filepath.Join(dir,"browser.json"),nil
}

func plainInstalledCEF(path string, directory bool) error {
 i,err:=os.Lstat(path)
 if err!=nil{return err}
 a,ok:=i.Sys().(*syscall.Win32FileAttributeData)
 if !ok || a.FileAttributes&0x400!=0 || i.IsDir()!=directory ||
      (!directory&&!i.Mode().IsRegular()){
  return errors.New("unsupported or redirected profile/legacy artifact")
 }
 return nil
}
func readInstalledCEF(path string,limit int64)([]byte,error){
 if err:=plainInstalledCEF(path,false);err!=nil{return nil,err}
 return readBounded(path,limit)
}
func hashHex(b []byte)string{sum:=sha256.Sum256(b);return hex.EncodeToString(sum[:])}
func hashStream(r io.Reader,n int64)(string,error){
 h:=sha256.New()
 got,err:=io.Copy(h,io.LimitReader(r,n+1))
 if err!=nil||got!=n{return "",errors.New("legacy artifact length changed")}
 return hex.EncodeToString(h.Sum(nil)),nil
}

func verifyLegacyCEFReceipt(root string)error{
 receipt,err:=readInstalledCEF(filepath.Join(root,"installed-version.txt"),128)
 if err!=nil{return err}
 version:=strings.TrimSpace(string(receipt))
 if version!="1.2.7"&&version!="261214_1.2.6"{return errors.New("unsupported installed beta receipt")}
 mode,err:=readInstalledCEF(filepath.Join(root,"next-channel.txt"),128)
 if err!=nil{return err}
 state:=strings.TrimSpace(string(mode))
 if state!="1.3.0b_pb"&&state!="stable"{return errors.New("unsupported installed beta channel")}
 raw,err:=readInstalledCEF(filepath.Join(root,"bridge.json"),8192)
 if err!=nil{return err}
 sigText,err:=readInstalledCEF(filepath.Join(root,"bridge.sig"),1024)
 if err!=nil{return err}
 sig,err:=base64.StdEncoding.Strict().DecodeString(strings.TrimSpace(string(sigText)))
 if err!=nil||len(sig)!=ed25519.SignatureSize{return errors.New("invalid legacy bridge signature")}
 var m struct{Version string;SHA256 string;Size int64;File string}
 if err:=json.Unmarshal(raw,&m);err!=nil{return err}
 if m.Version!=version||m.File!="Hwigoat_Rust_Setup_v"+version+"_x64.exe"||m.Size<2||m.Size>128<<20{
  return errors.New("legacy bridge receipt does not match its signed installer")
 }
 agent,err:=readInstalledCEF(filepath.Join(root,"update-agent-"+version+".exe"),m.Size)
 if err!=nil{return err}
 if int64(len(agent))!=m.Size||hashHex(agent)!=m.SHA256{return errors.New("old installer integrity could not be verified")}
 // Find only the already pinned public verification identity; never trust an
 // arbitrary key embedded in a moved or altered executable.
 for _,candidate:=range embeddedPublicKey.FindAll(agent,-1){
  pub,err:=base64.StdEncoding.Strict().DecodeString(string(candidate))
  if err==nil&&len(pub)==ed25519.PublicKeySize&&hashHex(pub)==legacyAnchor&&ed25519.Verify(ed25519.PublicKey(pub),raw,sig){return nil}
 }
 return errors.New("old bridge signature does not match the known publisher")
}

func verifyInstalledCEFPayload(root string)error{
 parent:=filepath.Join(root,"next-130b")
 archive:=filepath.Join(parent,"payload.zip")
 if err:=plainInstalledCEF(archive,false);err!=nil{return err}
 f,err:=os.Open(archive)
 if err!=nil{return err}
 defer f.Close()
 i,err:=f.Stat()
 if err!=nil||i.Size()!=betaArchiveSize{return errors.New("unknown installed beta archive")}
 got,err:=hashStream(f,betaArchiveSize)
 if err!=nil||got!=betaArchiveHash{return errors.New("installed beta archive integrity check failed")}
 z,err:=zip.NewReader(f,betaArchiveSize)
 if err!=nil{return err}
 engine:=filepath.Join(parent,"installed","engine")
 if err:=plainInstalledCEF(engine,true);err!=nil{return err}
 for _,entry:=range z.File{
  if entry.Name!=betaBootstrap{continue}
  if entry.UncompressedSize64==0||entry.UncompressedSize64>32<<20{return errors.New("invalid old CEF bootstrap")}
  n:=int64(entry.UncompressedSize64)
  original,err:=entry.Open()
  if err!=nil{return err}
  expected,e:=hashStream(original,n)
  original.Close()
  if e!=nil{return e}
  stock,err:=readInstalledCEF(filepath.Join(engine,"HwigoatRustCef.exe"),n)
  if err!=nil||int64(len(stock))!=n||hashHex(stock)!=expected{return errors.New("installed CEF bootstrap does not match the original")}
  return nil
 }
 return errors.New("pinned CEF bootstrap missing")
}
func chooseInstalledCEFImport(ctx context.Context,i *update.Installer,cache string)error{
 if _,err:=os.Lstat(filepath.Join(cache,profileName));!errors.Is(err,os.ErrNotExist){return errors.New("새 휘고트 프로필이 이미 있어 덮어쓰지 않습니다.")}
 root,profile,err:=installedCEFPath(cache)
 if err!=nil{return err}
 if err:=plainInstalledCEF(profile,false);err!=nil{return err}
 lease,err:=i.OpenActive()
 if err!=nil{return err}
 defer lease.Close()
 button,err:=showDialog(titleInstalledCEF,
   "설치되어 있던 1.3.0b 공개 베타를 정상 종료했나요? 이 베타의 저장된 일반 탭, 북마크, 바로가기와 일부 설정을 가져올까요?\n\n"+
   "이전 설치본과 프로필은 그대로 남습니다. 로그인, 쿠키, 방문 기록, 시크릿과 폴더 권한은 가져오지 않습니다.",
   msgYesNo|iconQuestion|buttonDefault2)
 if err!=nil||button!=buttonYes{return err}
 if err:=verifyLegacyCEFReceipt(root);err!=nil{return err}
 if err:=verifyInstalledCEFPayload(root);err!=nil{return err}
 ctx,cancel:=context.WithTimeout(ctx,30*time.Second)
 defer cancel()
 cmd:=exec.CommandContext(ctx,lease.Path(),"--next-managed-launch","--next-import-cef-installed")
 cmd.Env=processEnv("")
 return cmd.Run()
}
