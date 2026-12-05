# Hwigoat Rust

**일상의 브라우징을 더 가볍고 편리하게.**

Rust 기반 Windows x64용 브라우저 · Chromium(WebView2) 렌더링 엔진 · Release Candidate

[최신 공개 베타](https://github.com/hwigoat/Hwigoat-Rust/releases) · [변경 기록](CHANGELOG.md) · [피드백 Discord](https://discord.com/channels/1213126669385338920/1575778721946796062)

## 주요 기능

| 기능 | 설명 |
| --- | --- |
| 브라우징 | 탭, 독립 창(최대 12개), 주소창 검색, 북마크, 방문 기록 |
| 인터페이스 | 흑백 테마, Chrome 스타일 창 조작, 주소창 첫 클릭 전체 선택 |
| 메모리 관리 | 성능 모드와 비활성 탭 관리 |
| 시크릿 탭 | WebView2 InPrivate 확인 후 별도 세션 사용 |
| 자동 업데이트 | 시작 직후와 마지막 창 종료 시에만 확인, 서명 검증 후 백그라운드 적용 |

## 다운로드

1. [Releases](https://github.com/hwigoat/Hwigoat-Rust/releases)에서 가장 최근 공개된 베타 버전을 선택합니다.
2. Assets에서 `Hwigoat_Rust_Setup_v버전_x64.exe`를 다운로드합니다.
3. 설치기를 실행합니다. 별도의 Rust 및 C++ 개발 도구 설치는 필요하지 않습니다.

Windows x64 및 Microsoft Edge WebView2 Runtime이 필요합니다. 설치기는 Authenticode 미서명이며 공식 업데이트 매니페스트는 Ed25519로 서명합니다.

## 업데이트

자동 업데이트 기능을 이용하려면 공개키가 포함된 1.0.3 이상을 설치해야 합니다. 1.2.3부터 시작 직후 백그라운드에서 새 버전을 확인하고 서명된 설치 파일을 준비합니다. 업데이트 준비가 끝나면 브라우저 안에서 지금 업데이트 후 재시작하거나 계속 사용하도록 선택할 수 있습니다. 마지막 창의 정상 종료 시 최신 릴리스를 다시 확인하여 자동 적용합니다. 설정의 업그레이드 센터에서 상태를 볼 수 있으며 실행 중 주기적 네트워크 확인은 하지 않습니다. 문제가 있으면 최신 공식 설치기로 수동 업데이트할 수 있습니다.

## 버전 기록

| 버전 | 핵심 변경 사항 |
| --- | --- |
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

## 베타 안내

Windows CI 빌드와 테스트는 통과했지만 실제 Windows에서 자동 업데이트, 시크릿 세션 격리 및 외부 인증 서비스 호환성은 추가 검증이 필요합니다. WebView2 기반이므로 Google OAuth 등 임베디드 브라우저 로그인 제한이 있을 수 있습니다. 시크릿 모드는 익명 접속 기능이 아닙니다.

## 개발 및 기여

[개발·배포 관리 가이드](docs/RELEASING.md) · [보안 안내](SECURITY.md) · [GitHub Issues](https://github.com/hwigoat/Hwigoat-Rust/issues)

문의 시 브라우저 버전, Windows 버전, 재현 순서 및 오류 메시지를 공유해 주세요. 쿠키, 비밀번호, 인증 토큰 또는 개인 정보는 포함하지 마세요.

## 정식 출시 준비

[정식 출시 검증 기준](docs/STABLE_RELEASE.md)을 통과하기 전에는 Release Candidate를 안정 버전으로 표시하지 않습니다. [성능 비교 절차](docs/PERFORMANCE.md)와 [보안 안내](SECURITY.md)를 함께 확인하세요. 1.2.4부터 Windows 대상 RustSec 취약점 검사가 배포의 필수 조건입니다. 1.2.5부터 1.2.x RC는 빌드·테스트·보안 검사·서명 및 업로드 파일 검증을 통과하면 별도 수동 승인 없이 자동 공개됩니다. 정식 출시에는 별도 승인이 필요합니다.
