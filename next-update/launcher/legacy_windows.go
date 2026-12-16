//go:build windows

package main

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"

	update ".."
)

const titleLegacy = "휘고트 브라우저 이전 데이터 가져오기"

// Legacy migration is explicit and decoupled from installation, update policy,
// and startup. Only the registered user's saved snapshot is read; no other app
// is closed, no process is elevated, and the old updater is left untouched.
func chooseLegacyImport(i *update.Installer, cache string) error {
	lease, err := i.OpenActive()
	if err != nil {
		return err
	}
	if err = lease.Close(); err != nil {
		return err
	}
	if _, err := os.Lstat(filepath.Join(cache, profileName)); !errors.Is(err, os.ErrNotExist) {
		return errors.New("새 휘고트 프로필이 이미 있어 덮어쓰지 않습니다")
	}
	ret, err := showDialog(titleLegacy,
		"이전 휘고트를 정상 종료한 뒤 마지막으로 저장된 데이터를 가져올까요?\n\n"+
			"지원되는 일반 탭, 북마크, 바로가기 및 일부 설정만 복사합니다. 로그인, 쿠키, 암호, 방문 기록, 시크릿 데이터는 가져오지 않습니다.\n\n"+
			"기존 브라우저와 데이터는 그대로 남습니다.",
		msgYesNo|iconQuestion|buttonDefault2)
	if err != nil || ret != buttonYes {
		return err
	}
	if err := i.ImportLegacyMetadataOnce(cache); err != nil {
		return fmt.Errorf("이전 데이터를 가져오지 않았습니다: %w", err)
	}
	return nil
}
