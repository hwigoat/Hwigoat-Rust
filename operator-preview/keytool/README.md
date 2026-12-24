# 휘고트 운영자 초기 등록 도구 (Windows)

일반 사용자는 이 도구를 설치하거나 키/계정을 입력하지 않습니다. 이 시제품은 오직 휘고트 소유자 측의 별도 로컬 등록과 키 보관을 실험합니다. 실제 서비스 인증기관 등록이나 운영 정책 게시 및 PC 제어는 수행하지 않습니다.

- Go 빌드(프로젝트 기존 Go 설정): `$env:GO111MODULE='off'`, `go build -o owner-key.exe ./operator-preview/keytool`.
- `owner-key.exe init C:\Users\사용자\HwigoatOwnerKeys`는 **존재하지 않는 새 개인 폴더**에서 고유 Ed25519 키를 만들며 기존 파일을 덮어쓰지 않습니다. Windows DPAPI의 현재 사용자 보호로 비밀키를 저장하고 공개 키 및 SHA-256 지문만 표시합니다.
- `owner-key.exe public C:\...\HwigoatOwnerKeys`는 공개 정보만 출력합니다. `owner-key.dpapi` 파일과 키 보관 폴더 전체를 채팅·공개 저장소·일반 사용자 설치본으로 보내지 않습니다.
- 별도로 인증된 등록 시스템에서 발급한 5분용 일회성 `challenge` 를 받아 `prove DIRECTORY CHALLENGE_JSON`으로 소유 증명을 생성합니다. `verify CHALLENGE_JSON PROOF_JSON`은 정확한 챌린지, 유효 기간 및 서명을 검증합니다. 이는 소유 증명만 검증하며 인증된 소유자와 지문을 연결하는 등록 절차가 별도로 필요합니다.
- `sign-grant DIRECTORY GRANT_JSON approve`는 독립된 운영 공개 키에 앱 전용 기간/순서 범위만 위임합니다. 정확한 JSON을 읽고 검토한 후에만 approve를 사용하세요.
- `sign-policy DIRECTORY POLICY_JSON approve`는 소유자 직통 앱 전용 정책의 정확한 서명 봉투를 생성합니다. 정책을 게시하거나 전송하지 않습니다.
- 정책 공개 키는 운영 배포 시 승인된 업데이터 빌드에 별도 고정합니다. 기존 제품 업데이트용 서명 키와 혼용하지 않습니다. 일반 사용자는 설치 중 정상 업데이트 선택만 합니다.

DPAPI는 로컬 Windows 계정 보호에 의존합니다. 계정/기기 이전 및 소유자 키의 안전한 백업·복구 절차를 먼저 수립하세요. 키 복구 후에도 일반 사용자 설치업데이트의 신뢰 고정은 별도 안전한 교체가 필요합니다. 운영자 Dot의 실제 비밀키 저장/서명 서비스는 아직 구현되지 않았습니다.
