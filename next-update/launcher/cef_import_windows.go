//go:build windows

package main

import (
 "context"
 "errors"
 "fmt"
 "os"
 "os/exec"
 "path/filepath"
 "time"

 update ".."
)

const titleCEFImport = "휘고트 브라우저 CEF 공개 베타 데이터 가져오기"

func chooseCEFImport(ctx context.Context, i *update.Installer, cache string) error {
 if _,err:=os.Lstat(filepath.Join(cache,profileName)); !errors.Is(err,os.ErrNotExist){
  return errors.New("새 휘고트 프로필이 이미 있어 덮어쓰지 않습니다.")
 }
 source:=filepath.Join(cache,"HwigoatRust-Cef-1.3.0-PublicBeta","browser.json")
 if _,err:=os.Lstat(source);err!=nil{return errors.New("독립 실행한 CEF 공개 베타의 저장 데이터를 찾지 못했습니다.")}
 lease,err:=i.OpenActive()
 if err!=nil{return err}
 defer lease.Close()
 selected,err:=showDialog(titleCEFImport,
   "기존 공개 베타를 정상 종료했나요? 저장된 일반 탭, 북마크, 바로가기와 일부 설정을 가져올까요?\n\n"+
   "로그인, 쿠키, 방문 기록, 시크릿 및 폴더 권한은 가져오지 않습니다. 기존 베타는 그대로 남습니다.",
   msgYesNo|iconQuestion|buttonDefault2)
 if err!=nil||selected!=buttonYes{return err}
 ctx,cancel:=context.WithTimeout(ctx,30*time.Second)
 defer cancel()
 cmd:=exec.CommandContext(ctx,lease.Path(),"--next-managed-launch","--next-import-cef-standalone")
 cmd.Env=processEnv("")
 if err:=cmd.Run();err!=nil{return fmt.Errorf("검증된 브라우저의 가져오기 작업이 완료되지 않았습니다: %w",err)}
 return nil
}
