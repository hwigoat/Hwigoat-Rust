package main

import (
	"crypto/sha256"
	_ "embed"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// The fixed, already published Windows installer and its authenticated EXE
// cover clients that skipped the Christmas delivery. Never execute a user path.
//
//go:embed christmas.bin
var stockBrowser []byte

//go:embed christmas-agent.bin
var stockAgent []byte

const shippedSetup = "e08576a95f278864821f94a48a7a65a3bbafc6797b10b8bee892280a40713e21"
const shippedExe = "739e1d9d9d3c9551209b0407773b4d479a82f33da15ef6403cd128b5fae24e53"
const modeFile = "next-channel.txt"
const betaDir = "next-130b"

func hashBytes(b []byte) string { return fmt.Sprintf("%x", sha256.Sum256(b)) }
func activeNext(root string) bool {
	b, e := boundedUpdateRead(filepath.Join(root, modeFile), 200)
	return e == nil && strings.TrimSpace(string(b)) == tagNext
}
func fixedWrite(path string, b []byte, hash string) error {
	if hashBytes(b) != hash {
		return errors.New("wrong embedded digest")
	}
	if _, e := os.Lstat(path); e == nil {
		if e = plain(path, false); e != nil {
			return e
		}
		if verifyHash(path, hash) == nil {
			return nil
		}
	} else if !os.IsNotExist(e) {
		return e
	}
	if e := writeSmall(filepath.Dir(path), filepath.Base(path), string(b)); e != nil {
		return e
	}
	return verifyHash(path, hash)
}
func anchor(root string, install bool) error {
	if stockHash != shippedExe || hashBytes(stockBrowser) != shippedExe || hashBytes(stockAgent) != shippedSetup {
		return errors.New("bad stock recovery pin")
	}
	key, e := trustedKey()
	if e != nil {
		return e
	}
	if e = checkSignature(); e != nil {
		return e
	}
	from := root
	name := "bridge."
	if install {
		from = filepath.Join(root, "pending-update")
		name = "update."
	}
	if e = plain(from, true); e != nil {
		return e
	}
	b, e := boundedUpdateRead(filepath.Join(from, name+"json"), 8192)
	if e != nil {
		return e
	}
	s, e := boundedUpdateRead(filepath.Join(from, name+"sig"), 1024)
	if e != nil {
		return e
	}
	m, e := verifyManifest(b, s, key, stockID)
	if e != nil || m.Version != deploymentID {
		return errors.New("missing signed bridge receipt")
	}
	agent := filepath.Join(root, "update-agent-"+deploymentID+".exe")
	if e = plain(agent, false); e != nil {
		return e
	}
	if e = verifyHash(agent, m.SHA256); e != nil {
		return e
	}
	if !install {
		self, e := os.Executable()
		if e != nil || !strings.EqualFold(filepath.Clean(self), agent) {
			return errors.New("unexpected agent")
		}
		return nil
	}
	if e = writeSmall(root, "bridge.json", string(b)); e != nil {
		return e
	}
	if e = writeSmall(root, "bridge.sig", string(s)); e != nil {
		return e
	}
	if e = writeSmall(root, modeFile, "stable"); e != nil {
		return e
	}
	return nil
}
func standardPaths(root string) (string, error) {
	local := filepath.Dir(root)
	if !filepath.IsAbs(local) || filepath.Base(root) != "HwigoatRustSetup" {
		return "", errors.New("invalid install root")
	}
	base := filepath.Join(local, "Programs", "Hwigoat Rust")
	paths := installTargets(base)
	if len(paths) != 1 {
		return "", errors.New("ambiguous launcher")
	}
	for _, p := range []string{local, root, filepath.Join(local, "Programs"), base, filepath.Dir(paths[0]), filepath.Join(local, "HwigoatRust")} {
		if e := plain(p, true); e != nil {
			return "", e
		}
	}
	return paths[0], plain(paths[0], false)
}

// The stable receipt remains at its highest authenticated version. Returning
// is a local switch between two embedded, pinned EXEs, never an update feed
// downgrade. Neither profile is written or copied during the switch.
func switchStable(root string, selectAgain bool) error {
	unlock, e := acquireSetupLock(filepath.Join(root, "update-agent-lock"))
	if e != nil {
		return e
	}
	defer unlock()
	release, e := acquireUpgradeGate()
	if e != nil {
		return e
	}
	defer release()
	installation, e := acquireSetupLock(root)
	if e != nil {
		return e
	}
	defer installation()
	exe, e := standardPaths(root)
	if e != nil {
		return e
	}
	if recordedVersion(root) != deploymentID || activeNext(root) == selectAgain {
		return errors.New("stale channel")
	}
	if e = anchor(root, false); e != nil {
		return e
	}
	if e = checkIdle(root); e != nil {
		return e
	}
	p := filepath.Join(filepath.Dir(root), "HwigoatRust", "session.json")
	if e = plain(p, false); e != nil {
		return e
	}
	if selectAgain {
		if verifyHash(exe, shippedExe) != nil {
			return errors.New("stale stable browser")
		}
		if e = writeSmall(root, modeFile, "stable"); e != nil {
			return e
		}
		return fixedWrite(exe, prebuiltBinary, hashBytes(prebuiltBinary))
	}
	if verifyHash(exe, hashBytes(prebuiltBinary)) != nil && verifyHash(exe, shippedExe) != nil {
		return errors.New("unexpected browser")
	}
	// Backup was made immediately before the last opt-in. A changed stable
	// profile may contain newer data. Leave it in place instead of overwriting it.
	base := filepath.Join(root, betaDir)
	if e = plain(base, true); e != nil {
		return e
	}
	if e = plain(filepath.Join(base, "session-before.json"), false); e != nil {
		return e
	}
	sha, e := fileHash(filepath.Join(base, "session-before.json"))
	if e != nil {
		return e
	}
	if e = verifyHash(p, sha); e != nil {
		return errors.New("stable session changed")
	}
	if e = fixedWrite(filepath.Join(root, "update-agent-"+stockID+".exe"), stockAgent, shippedSetup); e != nil {
		return e
	}
	// A lock or access denial leaves the current mode and launcher unchanged.
	// The stock executable ignores the beta switch even after interrupted cleanup.
	if e = fixedWrite(exe, stockBrowser, shippedExe); e != nil {
		return e
	}
	if e = writeSmall(root, modeFile, "stable"); e != nil {
		return e
	}
	return verifyHash(exe, shippedExe)
}
func finishReturn(root string, again bool) {
	if e := switchStable(root, again); e != nil {
		reason := "blocked"
		for _, known := range []string{"browser busy", "CEF busy", "stable session changed", "stale channel", "unexpected browser", "bad stock recovery pin", "stale stable browser", "missing signed bridge receipt", "unexpected agent", "invalid opt-in signature"} {
			if e.Error() == known {
				reason = "blocked: " + known
			}
		}
		_ = writeSmall(root, "return-result.txt", reason)
		alert("복귀 또는 선택 화면 전환을 완료하지 못했습니다. 브라우저가 닫혔는지, 파일 상태와 쓰기 권한이 정상인지 확인하세요. 프로필은 그대로 보존됩니다.")
		return
	}
	if e := relaunchUpgradeBrowser(); e != nil {
		_ = writeSmall(root, "return-result.txt", "launch deferred")
		alert("전환은 저장되었습니다. 기존 휘고트 바로가기로 다시 시작하세요.")
		return
	}
	status := "returned"
	if again {
		status = "selection"
	}
	_ = writeSmall(root, "return-result.txt", status)
}
func externalReturn(root string, again bool) {
	if recordedVersion(root) != deploymentID || activeNext(root) == again || anchor(root, false) != nil {
		alert("이 설치에서는 현재 사용할 수 없는 작업입니다. 설치 버전과 서명을 확인하세요.")
		return
	}
	if confirm(again) {
		finishReturn(root, again)
	}
}

// Only the original protocol can start an install. Block accidental manual
// invocation, stale queues and a mismatched origin before modifying files.
func verifiedDelivery(root string) bool {
	v := recordedVersion(root)
	if v == "261214_1.2.6" {
		mode, err := boundedUpdateRead(filepath.Join(root, modeFile), 200)
		if err != nil || string(mode) != "stable" {
			return false
		}
	} else if v != stockID && v != compatible125d && v != canonical125d {
		return false
	}
	key, e := trustedKey()
	if e != nil || checkSignature() != nil || plain(root, true) != nil || plain(filepath.Join(root, "pending-update"), true) != nil {
		return false
	}
	m, path, e := pending(root, key, v)
	if e != nil || m.Version != deploymentID || plain(path, false) != nil {
		return false
	}
	self, e := os.Executable()
	return e == nil && strings.EqualFold(self, path)
}
