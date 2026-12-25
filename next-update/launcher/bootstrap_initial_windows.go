//go:build windows

package main

import (
 "context"
 "crypto/ed25519"
 "crypto/sha256"
 "encoding/hex"
 "errors"
 "fmt"
 "os"
 "path/filepath"
 "strings"

 update ".."
)

// Both pins are embedded intentionally only in a reviewed combined bootstrap.
// The dispatcher does not accept this action. Existing manual picker behavior
// is separate, and no public-feed or arbitrary executable path is accepted.
var initialProductTag, initialManifestDigest string

func checkInitialProductDir(tag,dir string)error{
 if tag!=initialProductTag || !tagPattern.MatchString(tag) || !filepath.IsAbs(dir) ||
    filepath.Clean(dir)!=dir || len(filepath.VolumeName(dir))!=2 || filepath.VolumeName(dir)[1]!=':' ||
    filepath.Base(dir)!="initial-product" {return errors.New("initial product does not match the reviewed bundle")}
 digest,e:=hex.DecodeString(initialManifestDigest)
 if e!=nil||len(digest)!=32||strings.ToLower(initialManifestDigest)!=initialManifestDigest{return errors.New("initial product not provisioned")}
 resolved,e:=filepath.EvalSymlinks(dir)
 if e!=nil||!strings.EqualFold(resolved,dir){return errors.New("unsafe initial product directory")}
 info,e:=os.Lstat(dir)
 if e!=nil||!info.IsDir()||info.Mode()&os.ModeSymlink!=0{return errors.New("missing ordinary initial product directory")}
 entries,e:=os.ReadDir(dir);if e!=nil{return e}
 expected:=map[string]bool{
  "next-webview2-update.json":true,
  "next-webview2-update.sig":true,
  "Hwigoat-The-Next-"+tag+"-Windows-x64.zip":true,
 }
 if len(entries)!=len(expected){return errors.New("unexpected component in initial product")}
 for _,v:=range entries{
  if !expected[v.Name()]{return errors.New("unexpected component in initial product")}
  p:=filepath.Join(dir,v.Name())
  resolved,e:=filepath.EvalSymlinks(p)
  if e!=nil||!strings.EqualFold(resolved,p){return errors.New("unsafe initial product file")}
  f,e:=os.Lstat(p)
  if e!=nil||!f.Mode().IsRegular(){return errors.New("invalid initial product file")}
 }
 return nil
}

func bootstrapInitialInterface(ctx context.Context,i *update.Installer,k ed25519.PublicKey,tag,dir string)error{
 if initialProductTag==""||initialManifestDigest==""||tag!=initialProductTag{return errors.New("initial product enrollment not provisioned")}
 // Missing owner authority must never reinterpret a stale or damaged local
 // enrollment receipt as an unprovisioned installation. Preserve it verbatim.
 if ownerPolicyKey=="" {
  present,err:=i.HasAppMaintenanceReceipt();if err!=nil{return err}
  if present{return errors.New("기존 운영 정책 권한 복구 필요. 기존 등록 기록을 변경하지 않았습니다.")}
 }else if maintenanceAuthority()==nil{return errors.New("운영 정책 공개 키 검증 실패. 기존 데이터와 등록 기록을 유지합니다.")}
 if l,e:=i.OpenActive();e==nil {
  active:=l.Version()
  if e=l.Close();e!=nil{return e}
  // The active pointer may have been committed before an interrupted
  // initial auto-choice. Ask only when the receipt is truly absent on a
  // healthy verified install. Invalid receipts fail closed and are retained.
  pending,e:=i.FirstRunPolicyPending();if e!=nil{return e}
  if pending{
   if e=chooseUpdates(i,true);e!=nil{return e}
  }
  if e=ensureCompanionManagedLink(ctx,i);e!=nil{return e}
  text:=fmt.Sprintf("업데이터를 설치했습니다. 이미 관리 중인 브라우저 %s을(를) 유지합니다. 기존 업데이트 설정은 변경하지 않았습니다.",active)
  if pending{text=fmt.Sprintf("업데이터를 설치했습니다. 이미 관리 중인 브라우저 %s을(를) 유지하고 미완료 업데이트 선택을 마쳤습니다.",active)}
  _,e=showDialog(titleStandaloneUpdater,text,msgOK|iconInformation)
  return e
 }
 if err:=checkInitialProductDir(tag,dir);err!=nil{return err}
 raw,err:=readBounded(filepath.Join(dir,"next-webview2-update.json"),8192);if err!=nil{return err}
 if fmt.Sprintf("%x",sha256.Sum256(raw))!=initialManifestDigest{return errors.New("initial product manifest pin mismatch")}
 sig,err:=readBounded(filepath.Join(dir,"next-webview2-update.sig"),88);if err!=nil{return err}
 if _,err=update.Verify(tag,"1.3.1",raw,sig,k);err!=nil{return err}
 answer,err:=showDialog(titleStandaloneUpdater,fmt.Sprintf("업데이터를 설치했습니다. 포함된 서명된 초기 브라우저 %s을(를) 설치할까요?\n\n예: 제품 서명, 파일 무결성, 실행 준비 검증 후 별도 관리되는 브라우저를 설치합니다. 모든 기존 브라우저 창을 정상 종료한 뒤 진행하세요.\n아니요: 업데이터만 설치한 상태를 유지합니다.\n기존 비관리 브라우저 및 프로필은 자동 변경하지 않습니다.",tag),msgYesNo|iconQuestion|buttonDefault2)
 if err!=nil{return err}
 if answer!=buttonYes {
  _,err=showDialog(titleStandaloneUpdater,"업데이터만 설치했습니다. 시작 메뉴에서 나중에 서명된 호환 제품을 선택할 수 있습니다.",msgOK|iconInformation)
  return err
 }
 if err=checkInitialProductDir(tag,dir);err!=nil{return err}
 if err=setupInterface(ctx,i,func()error{return installBundlePinned(ctx,i,true,tag,dir,k,initialManifestDigest)});err!=nil{return err}
 if err=ensureCompanionManagedLink(ctx,i);err!=nil{return err}
 _,err=showDialog(titleStandaloneUpdater,"서명된 초기 제품 설치 확인 완료. 시작 메뉴 휘고트 업데이터의 관리되는 브라우저로 실행할 수 있습니다. 기존 데이터와 바로가기는 변경하지 않았습니다.",msgOK|iconInformation)
 return err
}
