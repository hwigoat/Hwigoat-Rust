# 변경 기록 · Changelog

공개 베타 버전별 주요 변경 사항을 최신순으로 기록합니다.

## [1.2.4](release-notes/v1.2.4.md) — Stability, Security & Efficiency (Release Candidate)
- 유휴 상태의 메모리 타이머 제거, 공유 상태가 변경된 경우에만 창 간 동기화, 다운로드 및 설정 상태 조회 빈도 조절.
- 종료 전 내구성 있는 세션 저장을 확인하고 실패 시 창 유지, 세션 크기 제한 및 고유 임시 파일.
- 위험한 주소 및 내부 UI 호스트 차단, OAuth 코드/토큰 기록·자동완성 제외 및 세션 주소 정리, UI 보안 헤더 강화.
- HTTP 경고, Ctrl+K / Alt+D, Ctrl+PgUp/PgDn, 검색 결과별 탭 복제 및 기록·북마크 가운데 클릭 새 탭 열기.
- 업데이트 URL/로컬 메타데이터 검증 강화, 지원되는 Go 1.26.11, RustSec 검사 배포 게이트.

## [1.2.3](release-notes/v1.2.3.md) — Seamless Upgrade (Release Candidate)
- 실행 직후와 마지막 창 종료 시 최신 공식 릴리스 확인, 30분 간격 확인 제거.
- 서명 검증 완료 후 브라우저 내 업데이트 선택 배너와 업그레이드 센터.
- 지금 업데이트: 세션 저장 후 무창 설치 및 재실행. 나중에: 브라우징 지속 후 정상 종료 시 자동 적용.
- 설치 중 재실행 보호, 기존 다운로드 보호 및 실패 시 검증된 이전 실행 파일 재실행.

## [1.2.2](release-notes/v1.2.2.md) — Downloads & Smart Address (Release Candidate)
- WebView2 다운로드 진행 상태, 일시정지·재개·취소, 완료 파일 폴더 보기, Ctrl+J.
- 로컬 방문 기록/북마크 기반 주소 추천 및 접두사 자동완성, 키보드 탐색.
- 시크릿 범위 격리, 다운로드 진행 중 탭 해제/종료 보호.

## [1.2.1](release-notes/v1.2.1.md) — Tab Audio Control (Release Candidate)
- 각 탭의 독립적인 WebView2 음소거 전환 및 오디오 재생 상태 표시.
- 비활성 탭을 전환하지 않고 제어, 탭 검색의 개별 음소거, 시크릿/창 이동 및 절약 후 로딩 시 상태 유지.
- 오디오 상태 갱신 시 탭 DOM 유지, 버튼 포커스 및 드래그 보호, 지원하지 않는 런타임 안내.

## [1.2.0](release-notes/v1.2.0.md) — Everyday Experience (Release Candidate)
- 콘텐츠 포커스에서 작동하는 네이티브 브라우저 단축키와 창별 이벤트 전달.
- 열린 탭 검색, 탭 복제, 가운데 버튼 닫기, 번호/순환 전환.
- 북마크 토글과 상태 표시, 방문 기록 개별 삭제, 설정 바로가기 및 단축키 안내.
- 정식 출시 검증 기준 추가.

## [1.1.2](release-notes/v1.1.2.md) — Fullscreen Experience
- WebView2 네이티브 전체화면 이벤트를 통한 동영상 전체화면.
- F11 브라우저 전체화면, Esc 복귀, 기존 창 상태 및 UI 복원.
- 창별 전체화면 상태 관리, 비활성 탭 요청 제한 및 도킹 보호.

## [1.1.1](release-notes/v1.1.1.md) — Fluid Motion
- 탭 바 내부에서 포인터에 고정된 탭 미리보기, 화면 프레임에 맞춘 transform.
- 네이티브 드래그 위치 갱신 목표 간격 8ms, 화면 가장자리에서 미리보기 기준점 유지.
- 도킹 표시의 연속 이동 및 경계 깜빡임 완화, 취소 시 잔상 제거 회귀 테스트.

## [1.1.0](release-notes/v1.1.0.md) — Precision & Stability
- 네이티브 DWM 드래그 미리보기 창의 실시간 마우스 추적.
- 넓어진 도킹 감지 영역, 강조 표시 및 원본 탭 보존.
- 네이티브 마우스 종료/취소 처리, 중복 IPC 방지, 다중 모니터 창 위치 보정.
- 블랙 테마 가독성 개선 및 빠른 CI 문법/회귀 테스트, 생성 소스 아티팩트.

## [1.0.8](release-notes/v1.0.8.md) — Tab Docking & Visual Clarity
- 기존 창의 탭 바에 놓아 탭 합치기, 같은 창의 탭 순서 변경.
- 드래그 중 삽입 위치 표시, 활성 탭 및 도구 모음 대비 개선.
- 마지막 탭 이동 후 빈 원래 창만 닫기, 기존 WebView 유지.

## [1.0.7](release-notes/v1.0.7.md) — Tab Tear-Off
- 탭 바 밖으로 드래그 후 놓아 독립 창으로 분리.
- 활성 WebView 재부착 및 프로세스 전체에서 고유한 탭 ID로 이벤트 라우팅.
- 분리 취소, 일반 클릭 구분, 단일 탭 창 이동.

## [1.0.6](release-notes/v1.0.6.md) — Multi-Window Experience
- 독립 창 열기, 창별 탭과 탐색 관리.
- 하나의 프로필 및 세션 기록 저장기로 로그인·북마크·설정 공유.
- 마지막 창 종료 시에만 자동 업데이트 적용.

## [1.0.5](release-notes/v1.0.5.md) — Browser Experience Update
- 마지막 탭 닫기 시 정상 종료.
- 설정 뒤로가기와 키보드 탐색 개선.
- 시크릿 탭 전용 표시 및 InPrivate 확인.
- 시작 시 및 30분 간격 업데이트 확인, 종료 시 다운로드 경쟁 조건 개선.
- 자동 서명 릴리스 초안 생성.

## [1.0.4](release-notes/v1.0.4.md) — Address Bar Experience
- 주소창 최초 클릭 전체 선택, 재클릭 편집.
- 주소 입력값 유지 및 UI 회귀 테스트.

## [1.0.3](release-notes/v1.0.3.md) — Auto Update & Login Compatibility
- 서명된 자동 업데이트 에이전트 및 설정 메뉴.
- 주요 OAuth 팝업·인증 사이트 처리 개선.
- 기본 브라우저에서 Claude 열기.

## 1.0.2 — Windows Experience & Distribution
- 상단 더블클릭 최대화·복원 및 드래그 구분.
- Windows 사전 컴파일 설치기와 GitHub Actions 기반 빌드.

각 버전의 실제 검증 상태와 제한 사항은 해당 릴리스 노트를 참조하세요.
