# Hwigoat The Next · 휘고트 더 넥스트

**휘고트의 다음 장, 웹에서 파일까지.**

Windows x64용 휘고트 브라우저입니다. 1.3.0부터 제품 표시 이름을 Hwigoat The Next로 바꿉니다. 기존 휘고트 러스트 설치와 업데이트 경로는 유지합니다.

> **1.3.0 공개 베타 안내**
> H.264 재생은 지원하지 않습니다. 기존 업데이터는 `1.3.0_pb`를 인식하지 못하므로 직접 내려받아야 합니다.
> 베타 ZIP은 미서명입니다. Windows에서 알 수 없는 게시자 또는 SmartScreen 경고가 표시될 수 있습니다. 운영체제 보호 기능을 유지하고 공식 릴리스의 SHA-256을 확인하세요.

## 다운로드

> **1.3.1d WebView2 정식판 · 독립 업데이터 초기 연결**
>
> [업데이터 + 1.3.1d 설치 ZIP (권장)](https://github.com/hwigoat/Hwigoat-Rust/releases/download/1.3.1d/Hwigoat-Updater-Setup-1.3.1d-Windows-x64.zip) · [릴리스 및 설치 안내](https://github.com/hwigoat/Hwigoat-Rust/releases/tag/1.3.1d) · [SHA-256](https://github.com/hwigoat/Hwigoat-Rust/releases/download/1.3.1d/SHA256SUMS.txt)
>
> 이 ZIP 하나에 브라우저가 포함되어 있습니다. 전체 압축을 풀고 `Hwigoat-Updater-Setup.exe`를 실행하세요. 포함된 브라우저 설치 질문에 **예**를 선택하면 설치됩니다(기본값 아니요). 자동 설치는 별도 선택이며, 동의한 관리형 설치본에만 서명된 필수 업데이트가 정상 종료 후 적용됩니다. 시작 메뉴의 **Hwigoat Updater → Hwigoat Browser (managed)**로 실행하세요.
>
> [공식 관리형 업데이트 채널](https://github.com/hwigoat/Hwigoat-Rust/releases/tag/next-channel-control-v1)의 서명된 정책과 1.3.1d 원본 다운로드를 [Windows 실서버 검증](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/52194558390)에서 확인했습니다. 현재 1.3.1d는 선택 업데이트이며, 기존 비관리 설치본은 자동 전환되지 않습니다. 일반 브라우저 ZIP은 별도 수동 실행용입니다. Windows 게시자 서명은 없으므로 운영체제 보호 기능을 유지하고 제공된 해시와 출처를 확인하세요.


| 선택 | 정식판 1.2.6 | 공개 베타 1.3.0 |
| --- | --- | --- |
| 제품명 | Hwigoat Rust | Hwigoat The Next |
| 엔진 | Microsoft Edge WebView2 | Chromium Embedded Framework |
| 실행 방식 | 기존 설치기와 정식 자동 업데이트 | 새 폴더에서 ZIP 압축 해제 후 직접 실행 |
| 사용자 데이터 | 기존 프로필 유지 | 전용 프로필로 시작, 기존 데이터 자동 가져오기 없음 |
| 받는 곳 | [1.2.6 크리스마스 정식판](https://github.com/hwigoat/Hwigoat-Rust/releases/tag/v261211_1.2.6) | [1.3.0 Public Beta 및 패치노트](https://github.com/hwigoat/Hwigoat-Rust/releases/tag/1.3.0_pb) |

[Windows x64 베타 ZIP](https://github.com/hwigoat/Hwigoat-Rust/releases/download/1.3.0_pb/Hwigoat-The-Next-1.3.0-pb-Windows-x64.zip) · [SHA-256 파일](https://github.com/hwigoat/Hwigoat-Rust/releases/download/1.3.0_pb/SHA256.txt) · [Windows 실행 결과](https://github.com/hwigoat/Hwigoat-Rust/releases/download/1.3.0_pb/Windows-evidence.json) · [검증한 소스 7b02bbb7d6ae](https://github.com/hwigoat/Hwigoat-Rust/commit/7b02bbb7d6ae1785774426b99b84d51bee6f6d3d) · [CI](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/49155423975)

**베타 ZIP SHA-256** `8c5c274518194979cf8d772f8396811a798b29ea9c1bb052ce57eb27ec767a39`

## 1.3.0에서 먼저 만날 것들

- **휘고트 더 퓨처글래스 / Hwigoat The Future Glass**　설정 → 모양 및 브라우저에서 켜세요. 새 탭의 풍경과 유리 검색창, 왼쪽 도구 모음을 선택할 수 있습니다. 끄면 원래 테마로 돌아갑니다.
- **선택한 폴더 탐색**　퓨처글래스의 일반 새 탭에서 탐색기 → 폴더 선택을 누르세요. Rust가 현재 폴더를 나누어 읽고 보이는 목록부터 표시합니다.
- **검색과 정렬**　Ctrl+F로 현재 폴더에서 이름을 검색합니다. 열 머리글로 정렬하고 Enter로 폴더를 열며 Alt+←로 상위 폴더에 돌아갑니다. 실행·편집·삭제·이동은 지원하지 않습니다.
- **접근 범위**　외부 웹페이지와 시크릿 탭에는 탐색기를 제공하지 않습니다. 패널을 닫거나 탭을 바꾸면 폴더 선택을 해제합니다.

## 베타 시작하기

1. 베타 릴리스의 Assets에서 `Hwigoat-The-Next-1.3.0-pb-Windows-x64.zip`과 `SHA256.txt`를 받습니다.
2. PowerShell에서 다음 명령을 실행해 해시를 대조합니다. 일치하지 않으면 실행하지 마세요.

```powershell
Get-FileHash .\Hwigoat-The-Next-1.3.0-pb-Windows-x64.zip -Algorithm SHA256
```

3. 기존 설치 폴더를 피해서 빈 폴더에 **ZIP 전체**를 풉니다. `HwigoatRustCef.exe`와 동봉된 DLL 및 리소스를 함께 두세요.
4. `HwigoatRustCef.exe`를 실행합니다. 베타 프로필은 `%LOCALAPPDATA%\HwigoatRust-Cef-1.3.0-PublicBeta`에 저장됩니다. 정식판은 이전처럼 별도로 실행할 수 있습니다.

시크릿 탭은 익명 접속을 보장하지 않으며 베타에서는 시크릿 다운로드를 지원하지 않습니다. 실제 장치의 한글 입력과 로그인, PiP, 최소화 중 오디오는 추가 확인이 필요합니다. 통합판의 RAM 절감 폭은 아직 확정되지 않았습니다.

## 정식판 1.2.6을 계속 사용하려면

이미 휘고트 러스트를 사용 중이면 베타를 설치할 필요가 없습니다. 크리스마스 테마와 눈 효과는 1.2.6의 모양 설정에서 선택할 수 있습니다.

새로 설치할 때는 [1.2.6 정식 릴리스](https://github.com/hwigoat/Hwigoat-Rust/releases/tag/v261211_1.2.6)에서 `Hwigoat_Rust_Setup_v261211_1.2.6_x64.exe`를 받으세요. Windows x64와 Microsoft Edge WebView2 Runtime이 필요합니다. 기존 정식판은 설정의 업그레이드 센터에서 업데이트 상태를 확인할 수 있습니다. 서명된 업데이트 정보와 파일 무결성을 확인하는 기존 절차는 그대로 유지합니다.

## 기록과 피드백

[변경 기록](CHANGELOG.md) · [보안 안내](SECURITY.md) · [피드백 Discord](https://discord.com/channels/1213126669385338920/1575778721946796062) · [GitHub Issues](https://github.com/hwigoat/Hwigoat-Rust/issues)

문제를 제보할 때는 제품 버전과 Windows 버전, 재현 순서를 알려 주세요. 로그인 정보, 쿠키, 토큰, 개인 파일명과 경로는 가려 주세요.

## 버전 기록

| 버전 | 핵심 변경 사항 |
| --- | --- |
| [1.3.0 Public Beta](https://github.com/hwigoat/Hwigoat-Rust/releases/tag/1.3.0_pb) | 휘고트 더 넥스트, 퓨처글래스와 선택 폴더 탐색기 · 수동 체험판 |
| [1.2.6](https://github.com/hwigoat/Hwigoat-Rust/releases/tag/v261211_1.2.6) | 휘고트 러스트 크리스마스 정식판 · 기존 업데이트 채널 유지 |
| [1.2.5](release-notes/v1.2.5.md) | 실사용 중심 설정 개편·최근 다운로드·주소창 및 UI 최적화 (RC 후보) |
| [1.2.4](release-notes/v1.2.4.md) | 안정화·경량화·탐색 편의성·보안 강화 |
| [1.2.3](release-notes/v1.2.3.md) | 백그라운드 업데이트, 시작 시 선택, 업그레이드 센터 |
| [1.2.2](release-notes/v1.2.2.md) | 다운로드 관리자, 방문 기록 기반 주소 자동완성 |
| [1.2.1](release-notes/v1.2.1.md) | 탭별 음소거, 오디오 재생 표시, 탭 검색 오디오 제어 |
| [1.2.0](release-notes/v1.2.0.md) | 네이티브 단축키, 탭 검색, 북마크 및 설정 편의성 |
| [1.1.2](release-notes/v1.1.2.md) | 동영상 및 F11 전체화면, 원래 창 복귀 |
| [1.1.1](release-notes/v1.1.1.md) | 부드러운 탭 추적, 고정 커서 기준점, 도킹 표시 개선 |
| [1.1.0](release-notes/v1.1.0.md) | 실시간 네이티브 탭 드래그 미리보기, 도킹 범위 확장, 블랙 테마, 안정화 |
| [1.0.8](release-notes/v1.0.8.md) | 창 간 탭 합치기, 순서 조정 및 가시성 개선 |
| [1.0.7](release-notes/v1.0.7.md) | 탭 드래그로 독립 창 분리 |
| [1.0.6](release-notes/v1.0.6.md) | 독립 창, 창별 탭 및 공통 프로필 관리 |
| [1.0.5](release-notes/v1.0.5.md) | 마지막 탭 종료, 설정 뒤로가기, 시크릿 탭, 업데이트 개선 |
| [1.0.4](release-notes/v1.0.4.md) | 주소창 클릭 전체 선택 |
| [1.0.3](release-notes/v1.0.3.md) | 서명된 자동 업데이트, 로그인 호환성 |
