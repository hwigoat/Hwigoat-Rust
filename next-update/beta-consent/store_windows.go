//go:build windows

// Package consent owns only the independent per-user beta permission record.
// It does not trust network policy, select executable paths or launch anything.
package consent

import (
 "bytes"
 "crypto/rand"
 "encoding/hex"
 "encoding/json"
 "errors"
 "io"
 "os"
 "path/filepath"
 "syscall"
 "time"
 "unsafe"
)

const RootName = "HwigoatTheNextBetaUpdater"
const recordName = "beta-consent-v1.json"
const lockName = "beta-consent-v1.lock"

var ErrNotEnabled = errors.New("managed beta consent is off")
var ErrChanged = errors.New("managed beta consent changed before launch")

type Store struct {root string}
type Grant struct { generation string }
type record struct {
 Enabled bool `json:"enabled"`
 Generation string `json:"generation"`
}

// Open uses the beta-specific directory provisioned by the installed worker.
// It cannot select a stable service root or a redirected profile.
func Open(localAppData string) (*Store,error) {return open(localAppData,false)}

// Provision creates only the independent beta folder after a verified local UI action.
func Provision(localAppData string)(*Store,error){return open(localAppData,true)}

func open(localAppData string,create bool)(*Store,error){
 if !filepath.IsAbs(localAppData) || filepath.Clean(localAppData)!=localAppData ||
 len(filepath.VolumeName(localAppData))!=2 || filepath.VolumeName(localAppData)[1]!=':' {
  return nil,errors.New("beta consent requires an existing local per-user path")
 }
 anchor,err:=syscall.UTF16PtrFromString(filepath.VolumeName(localAppData)+`\`)
 if err!=nil{return nil,err}
 drive,_,_:=syscall.NewLazyDLL("kernel32.dll").NewProc("GetDriveTypeW").Call(uintptr(unsafe.Pointer(anchor)))
 if drive!=3{return nil,errors.New("beta consent requires a fixed local volume")}
 root:=filepath.Join(localAppData,RootName)
 if create{
  if err:=validRoot(localAppData);err!=nil{return nil,err}
  if err:=os.Mkdir(root,0700);err!=nil&&!errors.Is(err,os.ErrExist){return nil,err}
 }
 if err:=validRoot(root);err!=nil{return nil,err}
 return &Store{root},nil
}

func validRoot(root string) error {
 for p:=root;;p=filepath.Dir(p) {
  st,err:=os.Lstat(p)
  if err!=nil{return err}
  a,ok:=st.Sys().(*syscall.Win32FileAttributeData)
  if !ok || !st.IsDir() || a.FileAttributes&syscall.FILE_ATTRIBUTE_REPARSE_POINT!=0{
   return errors.New("invalid beta store directory")
  }
  if p==filepath.Dir(p){return nil}
 }
}

func openRegular(path string, access,share,mode uint32)(*os.File,error){
 name,err:=syscall.UTF16PtrFromString(path)
 if err!=nil{return nil,err}
 h,err:=syscall.CreateFile(name,access,share,nil,mode,syscall.FILE_FLAG_OPEN_REPARSE_POINT,0)
 if err!=nil{return nil,err}
 var info syscall.ByHandleFileInformation
 if err:=syscall.GetFileInformationByHandle(h,&info);err!=nil ||
 info.FileAttributes&(syscall.FILE_ATTRIBUTE_DIRECTORY|syscall.FILE_ATTRIBUTE_REPARSE_POINT)!=0 {
  _=syscall.CloseHandle(h)
  return nil,errors.New("invalid beta consent file")
 }
 return os.NewFile(uintptr(h),path),nil
}

func(s *Store) lock(exclusive bool)(*os.File,error){
 if s==nil || s.root=="" {return nil,ErrNotEnabled}
 if err:=validRoot(s.root);err!=nil{return nil,err}
 access,share:=uint32(syscall.GENERIC_READ),uint32(syscall.FILE_SHARE_READ)
 if exclusive{access,share=syscall.GENERIC_READ|syscall.GENERIC_WRITE,0}
 end:=time.Now().Add(time.Second)
 for {
  f,err:=openRegular(filepath.Join(s.root,lockName),access,share,syscall.OPEN_ALWAYS)
  if !errors.Is(err,syscall.Errno(32))||time.Now().After(end){return f,err}
  time.Sleep(10*time.Millisecond)
 }
}

func(s *Store) read()(record,error){
 var r record
 f,err:=openRegular(filepath.Join(s.root,recordName),syscall.GENERIC_READ,syscall.FILE_SHARE_READ,syscall.OPEN_EXISTING)
 if errors.Is(err,os.ErrNotExist){return r,nil}
 if err!=nil{return r,err}
 defer f.Close()
 raw,err:=io.ReadAll(io.LimitReader(f,257))
 if err!=nil||len(raw)>256||json.Unmarshal(raw,&r)!=nil{return r,errors.New("malformed beta consent record; left disabled")}
 b,e:=json.Marshal(r)
 g,hexErr:=hex.DecodeString(r.Generation)
 if e!=nil||!bytes.Equal(raw,b)||hexErr!=nil||len(g)!=16||hex.EncodeToString(g)!=r.Generation {
  return r,errors.New("noncanonical beta consent record; left disabled")
 }
 return r,nil
}

// Set is called only for an explicit local choice. Every change, including
// off then on again, invalidates any already prepared beta launch.
func(s *Store) Set(enabled bool) error {
 lock,err:=s.lock(true)
 if err!=nil{return err}
 defer lock.Close()
 var g [16]byte
 if _,err:=rand.Read(g[:]);err!=nil{return err}
 data,err:=json.Marshal(record{enabled,hex.EncodeToString(g[:])})
 if err!=nil{return err}
 f,err:=os.CreateTemp(s.root,".beta-consent-")
 if err!=nil{return err}
 defer os.Remove(f.Name())
 n,w:=f.Write(data)
 if w==nil&&n!=len(data){w=io.ErrShortWrite}
 if err:=errors.Join(w,f.Sync(),f.Close());err!=nil{return err}
 from,err:=syscall.UTF16PtrFromString(f.Name())
 if err!=nil{return err}
 to,err:=syscall.UTF16PtrFromString(filepath.Join(s.root,recordName))
 if err!=nil{return err}
 ok,_,e:=syscall.NewLazyDLL("kernel32.dll").NewProc("MoveFileExW").Call(uintptr(unsafe.Pointer(from)),uintptr(unsafe.Pointer(to)),0x9)
 if ok==0{return e}
 return nil
}

// Snapshot obtains the current opt-in before preparing uncommitted work.
func(s *Store) Snapshot()(Grant,error){
 l,e:=s.lock(false)
 if e!=nil{return Grant{},e}
 defer l.Close()
 r,e:=s.read()
 if e!=nil{return Grant{},e}
 if !r.Enabled{return Grant{},ErrNotEnabled}
 return Grant{r.Generation},nil
}

// Start rechecks consent at the process creation boundary. It does not hold
// the lease through browsing, readiness, file staging or a network request.
func(s *Store) Start(g Grant, start func()error)error{
 if g.generation==""||start==nil{return ErrNotEnabled}
 l,e:=s.lock(false)
 if e!=nil{return e}
 defer l.Close()
 r,e:=s.read()
 if e!=nil{return e}
 if !r.Enabled||r.Generation!=g.generation{return ErrChanged}
 return start()
}
