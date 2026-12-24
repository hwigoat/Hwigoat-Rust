//go:build windows

package main

import (
 consent "../beta-consent"
 update ".."
)

const titleBeta = "휘고트 브라우저 퍼블릭 베타 설정"

func chooseBetaConsent(i *update.Installer,cache string) error {
 active,err:=i.OpenActive()
 if err!=nil{return err}
 if err:=active.Close();err!=nil{return err}
 state:="끔"
 if s,err:=consent.Open(cache);err==nil{
  if _,err=s.Snapshot();err==nil{state="켬"}
 }
 ret,err:=showDialog(titleBeta,
  "현재 베타 허용: "+state+"\n\n서명된 퍼블릭 베타가 준비되면 베타 사용을 허용할까요?\n\n예: 베타 사용 허용\n아니요: 베타 사용 안 함\n\n이 설정만으로는 지금 설치되지 않습니다. 정식판과 기존 데이터는 그대로 유지됩니다.",
  msgYesNo|iconQuestion|buttonDefault2)
 if err!=nil{return err}
 if ret!=buttonYes&&ret!=buttonNo{return nil}
 s,err:=consent.Provision(cache)
 if err!=nil{return err}
 return s.Set(ret==buttonYes)
}
