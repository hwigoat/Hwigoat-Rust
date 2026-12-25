//go:build windows
package main

import (
 "context"
 "crypto/ed25519"
 "encoding/json"
 "errors"
 "fmt"
 "path/filepath"
 "syscall"
 "unsafe"
 update ".."
)

const titleStandaloneUpdater="휘고트 업데이터"

// Standard Windows file picker, not a shell command or executable picker.
// The selected path can only supply the existing signed product bundle.
type openFilename struct {
 size uint32
 owner,instance uintptr
 filter,customFilter *uint16
 maxCustomFilter,filterIndex uint32
 file *uint16
 maxFile uint32
 fileTitle *uint16
 maxFileTitle uint32
 initialDir,title *uint16
 flags uint32
 fileOffset,fileExtension uint16
 defaultExt *uint16
 customData,hook uintptr
 templateName *uint16
 reserved uintptr
 reserved2,flagsEx uint32
}

func chooseProductManifest()(string,error){
 buf:=make([]uint16,32768)
 filter:=[]uint16{'H','w','i','g','o','a','t',' ', 'm','a','n','i','f','e','s','t',0}
 pattern,_:=syscall.UTF16FromString("next-webview2-update.json")
 filter=append(filter,pattern...);filter=append(filter,0)
 title,_:=syscall.UTF16PtrFromString("서명된 휘고트 브라우저 배포 목록 선택")
 ofn:=openFilename{filter:&filter[0],filterIndex:1,file:&buf[0],maxFile:uint32(len(buf)),title:title,flags:0x80000|0x1000|0x800|0x8|0x4}
 ofn.size=uint32(unsafe.Sizeof(ofn))
 dll:=syscall.NewLazyDLL("comdlg32.dll")
 ok,_,_:=dll.NewProc("GetOpenFileNameW").Call(uintptr(unsafe.Pointer(&ofn)))
 if ok==0 {
  code,_,_:=dll.NewProc("CommDlgExtendedError").Call()
  if code==0{return "",nil}
  return "",fmt.Errorf("배포 파일 선택 실패: %x",code)
 }
 p:=syscall.UTF16ToString(buf)
 if !filepath.IsAbs(p)||len(filepath.VolumeName(p))!=2||filepath.VolumeName(p)[1]!=':'||filepath.Base(p)!="next-webview2-update.json"{return "",errors.New("검증된 상품 배포 목록 파일을 선택해 주세요.")}
 return p,nil
}

// Read only a requested version label; never trust it until installBundle
// authenticates the manifest, exact archive, and native readiness.
func selectProductBundle(ctx context.Context,i *update.Installer,k ed25519.PublicKey)error{
 p,err:=chooseProductManifest();if err!=nil||p==""{return err}
 raw,err:=readBounded(p,8192);if err!=nil{return err}
 var label struct{Version string `json:"version"`}
 if json.Unmarshal(raw,&label)!=nil||!tagPattern.MatchString(label.Version){return errors.New("배포 버전 형식이 올바르지 않습니다.")}
 r,err:=showDialog(titleStandaloneUpdater,fmt.Sprintf("선택한 제품의 요청 버전: %s\n공식 제품 서명과 파일 무결성이 확인된 경우에만 관리되는 설치를 진행합니다. 기존 비관리 브라우저 및 프로필은 변경하지 않습니다.\n계속할까요?",label.Version),msgYesNo|iconQuestion|buttonDefault2)
 if err!=nil||r!=buttonYes{return err}
 if err=setupInterface(ctx,i,func()error{return installBundle(ctx,i,true,label.Version,filepath.Dir(p),k)});err!=nil{return err}
 _,err=showDialog(titleStandaloneUpdater,"서명된 제품 설치 확인 완료. 기존 데이터는 변경하지 않았습니다.",msgOK|iconInformation)
 return err
}

func standaloneUpdaterInterface(ctx context.Context,i *update.Installer,k ed25519.PublicKey,status string,managed bool)error{
 if !managed {
  r,err:=showDialog(titleStandaloneUpdater,status+"\n\n직접 보유한 서명된 호환 제품 배포 패키지를 선택하여 설치할까요?",msgYesNo|iconQuestion|buttonDefault2)
  if err!=nil||r!=buttonYes{return err}
  return selectProductBundle(ctx,i,k)
 }
 r,err:=showDialog(titleStandaloneUpdater,status+"\n\n서명된 공식 제품 업데이트가 있는지 확인할까요?",msgYesNo|iconQuestion|buttonDefault2)
 if err!=nil||r!=buttonYes{return err}
 floor,err:=i.UpdateFloor();if err!=nil{return err}
 feed,err:=i.OfficialFeed();if err!=nil{return err}
 o,ok,err:=feed.Discover(ctx,floor)
 if err!=nil {
  _,dialogErr:=showDialog(titleStandaloneUpdater,"서명된 공식 업데이트를 확인할 수 없습니다. 기존 브라우저 및 데이터는 변경하지 않았습니다.",msgOK|iconInformation)
  return dialogErr
 }
 if !ok {_,err=showDialog(titleStandaloneUpdater,"현재 적용할 수 있는 검증된 새 업데이트가 없습니다.",msgOK|iconInformation);return err}
 r,err=showDialog(titleStandaloneUpdater,fmt.Sprintf("검증된 공식 업데이트: %s\n모든 휘고트 창을 정상 종료한 뒤 진행하세요. 현재 버전과 프로필은 설치 검증 완료 전까지 그대로 유지합니다.\n설치할까요?",o.Version()),msgYesNo|iconQuestion|buttonDefault2)
 if err!=nil||r!=buttonYes{return err}
 if err=feed.ApplyExplicit(ctx,i,o.Version(),probe);err!=nil{return err}
 _,err=showDialog(titleStandaloneUpdater,"공식 제품 업데이트 설치 완료.",msgOK|iconInformation)
 return err
}
