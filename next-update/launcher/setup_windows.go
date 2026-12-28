//go:build windows

package main

import (
	"context"
	"errors"
	"fmt"
	"os"
	"syscall"
	"unsafe"

	update ".."
)

const (
	titleSetup = "휘고트 브라우저 설치"
	titleUpdates = "휘고트 브라우저 업데이트 설정"
	titleRecovery = "휘고트 브라우저 버전 복구"
	msgOK = 0
	msgYesNo = 0x4
	iconQuestion = 0x20
	iconInformation = 0x40
	buttonDefault2 = 0x100
	buttonYes = 6
	buttonNo = 7
)

func showDialog(title, message string, flags uintptr) (uintptr, error) {
	titlePtr, err := syscall.UTF16PtrFromString(title)
	if err != nil {
		return 0, err
	}
	messagePtr, err := syscall.UTF16PtrFromString(message)
	if err != nil {
		return 0, err
	}
	ret, _, err := syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(
		0, uintptr(unsafe.Pointer(messagePtr)), uintptr(unsafe.Pointer(titlePtr)), flags)
	if ret == 0 {
		return 0, err
	}
	return ret, nil
}

func chooseUpdates(i *update.Installer, firstRun bool) error {
	title := titleUpdates
	intro := "필수 업데이트를 자동으로 설치할까요?"
	if firstRun {
		title = titleSetup
		intro = "설치를 확인했습니다. 필수 업데이트를 자동으로 설치할까요?"
	}
	ret, err := showDialog(title, intro+"\n\n예: 모든 휘고트 창을 정상 종료한 뒤 서명된 필수 업데이트만 설치합니다.\n아니요: 자동 설치를 끕니다.\n\n설치 때문에 창을 닫거나 브라우저를 다시 열지 않습니다.", msgYesNo|iconQuestion|buttonDefault2)
	if err != nil {
		return err
	}
	policy := update.AutomaticOff
	if ret == buttonYes {
		policy = update.AutomaticRequiredAfterClose
	} else if ret != buttonNo {
		return nil
	}
	return i.SetAutomaticPolicy(policy)
}

func chooseRecovery(ctx context.Context, i *update.Installer) error {
	tag, ok, err := i.VerifiedRecoveryTarget()
	if err != nil {
		return err
	}
	if !ok {
		_, err := showDialog(titleRecovery, "복구할 수 있는 이전 설치본이 없습니다.", msgOK|iconInformation)
		return err
	}
	ret, err := showDialog(titleRecovery, fmt.Sprintf("검증된 이전 버전 %s(으)로 돌아갈까요?\n모든 휘고트 창을 닫아야 하며, 프로필은 그대로 유지됩니다. 이전 실행 파일을 정리했다면 공식 서버에서 검증된 설치본을 다시 받습니다.", tag), msgYesNo|iconQuestion|buttonDefault2)
	if err != nil || ret != buttonYes {
		return err
	}
	if err:=i.RecoverPrevious(ctx,tag,probe);err!=nil{return err}
    if _,err:=i.PruneInactiveOfficial(ctx);err!=nil{fmt.Fprintln(os.Stderr,"Recovery succeeded; old-version cleanup deferred:",err)}
    return nil
}

func setupInterface(ctx context.Context, i *update.Installer, install func() error) error {
	if install == nil {
		return errors.New("missing authenticated setup bundle")
	}
	if err := install(); err != nil {
		return err // never prompt for consent on an unverified install
	}
	pending, err := i.FirstRunPolicyPending()
	if err != nil || !pending {
		return err
	}
	return chooseUpdates(i, true)
}
