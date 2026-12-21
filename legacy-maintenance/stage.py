"""Prepare a genuine legacy maintenance successor. No signing or publication."""
from pathlib import Path
import os
import hashlib
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BASE = "ca4eb58ff76f4893758b5427ddc0fd9b3c1438a3"
PREVIOUS = "1.2.7"
SUCCESSOR = "1.2.8"  # Isolated compatibility candidate, not a publication.
PAYLOAD_NAMES = (
    "Hwigoat-Next-Setup.exe",
    "next-webview2-update.json",
    "next-webview2-update.sig",
    "Hwigoat-The-Next-1.3.1d-Windows-x64.zip",
)


def replace(path, a, b, expected=1):
    data = path.read_text(encoding="utf-8")
    if data.count(a) != expected:
        raise RuntimeError(f"unexpected historical source in {path.name}: {a!r}")
    path.write_text(data.replace(a, b), encoding="utf-8")


def main():
    if len(sys.argv) != 5:
        raise SystemExit("stage.py EXACT_STOCK_CHECKOUT OUTPUT_DIR NEXT_SETUP_PACKAGE EXPECTED_SETUP_SHA256")
    stock, work, package = (Path(p).resolve() for p in sys.argv[1:4])
    setup_sha = sys.argv[4]
    if subprocess.check_output(["git", "-C", str(stock), "rev-parse", "HEAD"], text=True).strip() != BASE:
        raise RuntimeError("require exact public v1.2.7 source")
    subprocess.run(["git", "-C", str(stock), "diff", "--exit-code", "HEAD", "--", "hwigoat-source.zip", "opt-in", "ci"], check=True)
    if subprocess.check_output(["git", "-C", str(stock), "status", "--porcelain", "--untracked-files=all"], text=True).strip():
        raise RuntimeError("historical source checkout must be clean")
    if work.exists():
        raise RuntimeError("must stage in a new folder")
    inputs = [package / PAYLOAD_NAMES[0], *(package / "bundle" / x for x in PAYLOAD_NAMES[1:])]
    fixed = [package / "bundle" / name for name in ("dispatcher.exe", "worker.exe")]
    fixed_present = [os.path.lexists(path) for path in fixed]
    if any(fixed_present):
        if not all(fixed_present):
            raise RuntimeError("incomplete fixed-entry reviewed package")
        inputs.extend(fixed)
    size_limits = [32 << 20, 8192, 88, 32 << 20] + ([32 << 20] * 2 if all(fixed_present) else [])
    for path, maximum in zip(inputs, size_limits):
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= maximum:
            raise RuntimeError("required bounded managed package asset is missing")
    if not re.fullmatch(r'[0-9a-f]{64}', setup_sha) or hashlib.sha256(inputs[0].read_bytes()).hexdigest() != setup_sha:
        raise RuntimeError('managed Setup differs from the previously audited bytes')
    if inputs[2].stat().st_size != 88:
        raise RuntimeError("unexpected managed signature encoding")
    if all(fixed_present):
        setup, dispatcher, worker = (path.read_bytes() for path in (inputs[0], *fixed))
        dispatch_pin = hashlib.sha256(dispatcher).hexdigest().encode("ascii")
        worker_pin = hashlib.sha256(worker).hexdigest().encode("ascii")
        if dispatch_pin == worker_pin or any(asset[:2] != b"MZ" for asset in (dispatcher, worker)):
            raise RuntimeError("invalid fixed-entry package family")
        if dispatch_pin not in setup or worker_pin not in setup or worker_pin not in dispatcher:
            raise RuntimeError("fixed-entry payload differs from reviewed Setup or dispatcher pins")
    env = dict(os.environ)
    # Source preparation only. This does not bypass any running install check.
    # The historical builder's optional CEF artifact is not used to build Go/Rust source.
    env.pop("GITHUB_ACTIONS", None)
    subprocess.run([sys.executable, "opt-in/build.py", str(work)], cwd=stock, env=env, check=True)
    replace(work / "setup.go", f'const deploymentID = "{PREVIOUS}"', f'const deploymentID = "{SUCCESSOR}"')
    replace(work / "choice.go", 'deploymentID, tagNext, nextID, sourceNext', f'"{PREVIOUS}", tagNext, nextID, sourceNext')
    replace(work / "choice.go", 'switch os.Args[1] {', 'switch os.Args[1] {\n\tcase "--setup-managed-next":\n\t\trunManagedTransition(root)\n\t\treturn true')
    replace(work / "return.go", 'if v == "261214_1.2.6" {', 'if v == "1.2.7" || v == "261214_1.2.6" {')
    new_browser = work / "project/src/main.rs"
    text = new_browser.read_text(encoding="utf-8")
    assert text.count(f"update-agent-{PREVIOUS}.exe") >= 2
    new_browser.write_text(text.replace(f"update-agent-{PREVIOUS}.exe", f"update-agent-{SUCCESSOR}.exe"), encoding="utf-8")
    replace(new_browser, f'receipt.trim()!="{PREVIOUS}"', f'receipt.trim()!="{SUCCESSOR}"')
    replace(new_browser, '["--optin-next", &std::process::id().to_string(), &request]', '["--setup-managed-next", &std::process::id().to_string(), &request]')
    replace(new_browser, 'format!("1.3.0b_pb {request}")', 'format!("1.3.1d {request}")')
    replace(new_browser, 'const INVITE_VERSION: &str = "1.3.0b_pb";', 'const INVITE_VERSION: &str = "1.3.1d";')
    # The signed bridge notice itself is explicit confirmation. Go performs
    # the same parent, close, anchor, mode and independent package checks.
    old_invite_action = '''                                            if c.action=="invite_try" && NextInvite::available(app) {
                                                app.panel=true;
                                                app.panel_page="about";
                                                app.show();
                                                let _=app.chrome.focus();
                                                let _=app.chrome.evaluate_script("openChoice()");
                                            } else {app.hide_invite();}'''
    new_invite_action = '''                                            if c.action=="invite_try" && NextInvite::available(app) &&
                                                startup_agent.is_none() && upgrade.phase!="ready" {
                                                explicit_beta=true;
                                                restart_upgrade=Some(id);
                                            } else {app.hide_invite();}'''
    replace(new_browser, old_invite_action, new_invite_action)
    replace(new_browser, 'v.trim() == "1.2.7"', 'v.trim() == "1.2.8"')
    replace(new_browser, 'matches!(root.join("next-130b/installed").try_exists(), Ok(false))', 'root.parent().is_some_and(|p| matches!(p.join("HwigoatTheNextUpdater/next-active-v1.json").try_exists(), Ok(false)))')
    ui = work / "project/src/ui.html"
    replace(ui, '휘고트 더 넥스트 1.3.0b 공개 베타</strong>', '휘고트 더 넥스트 1.3.1d 설치</strong>')
    replace(ui, '<button type="button" id="betaChoose" aria-pressed="false">베타로 업데이트</button>', '<button type="button" id="betaChoose" aria-pressed="false">더 넥스트 설치</button>')
    replace(ui, '자동 업데이트와 별도입니다. 처음 전환할 때 일반 탭과 북마크, 일부 설정을 복사합니다. 다시 선택하면 기존 베타 프로필을 사용합니다. 로그인·쿠키·비밀번호는 이전하지 않습니다.', '기존 브라우저와 프로필을 보존합니다. 설치가 끝나면 변경하지 않은 휘고트 바로가기로 더 넥스트를 열 수 있습니다. 이전 데이터 가져오기는 별도 선택입니다.')
    replace(ui, '작성 중인 내용을 먼저 저장하세요. 확인하면 모든 창을 닫고 약 241 MiB를 내려받아 검증 후 다시 엽니다. H.264와 베타 자동 업데이트는 지원하지 않습니다. 설정 또는 시작 메뉴에서 1.2.6으로 돌아갈 수 있습니다. 베타의 변경 내역은 안정판으로 합쳐지지 않습니다. 미서명 앱으로 Windows 경고가 표시될 수 있습니다.', '작성 중인 내용을 먼저 저장하세요. 현재 브라우저를 정상 종료한 뒤 검증된 설치 프로그램을 열고, 그 안에서 업데이트 선택을 확인합니다.')
    replace(ui, '확인하고 베타로 재시작</button>', '확인하고 설치 시작</button>')
    replace(ui, '<span>THE NEXT</span><span>1.3.0b</span>', '<span>THE NEXT</span><span>1.3.1d</span>')
    replace(ui, 'aria-label="베타 안내 닫기"', 'aria-label="더 넥스트 안내 닫기"')
    replace(ui, '1.3.0b 공개 베타에서 새 테마와 파일 탐색기를 만나보세요. <br>언제든 1.2.6으로 돌아갈 수 있습니다.', '1.3.1d를 설치하려면 열어둔 작업을 저장하세요. <br>확인하면 이 브라우저가 정상 종료됩니다. 기존 데이터는 보존됩니다.')
    replace(ui, '>베타 체험하기</button>', '>확인하고 1.3.1d 설치</button>')
    payload = work / "managed_payload"
    payload.mkdir()
    for path in inputs:
        shutil.copyfile(path, payload / path.name)
    if hashlib.sha256((payload / PAYLOAD_NAMES[0]).read_bytes()).hexdigest() != setup_sha:
        raise RuntimeError("managed Setup changed during staging")
    shutil.copyfile(HERE / "managed_transition_windows.go.txt", work / "managed_transition_windows.go")
    print("Staged a separate Windows legacy maintenance successor source; no executable or release was signed or published.")


if __name__ == "__main__":
    main()
