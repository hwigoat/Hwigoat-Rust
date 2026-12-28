# Hwigoat AI (개발 실험, 배포 금지)
기본 OFF. 독립 개발 예제만 빌드하며 브라우저 시작·웹페이지 IPC에는 연결하지 않는다.
사용자 또는 신뢰 가능한 네이티브 UI가 선택한 본문/질문과 모델을 확인 후 1회 승인한다. 비공개 문맥, 2KiB 초과 입력은 거절한다. 매 요청마다 로컬 모델 워커 시작, 랜덤 인증 키, loopback 전용, 제한된 JSON 응답 및 토큰, 취소·타임아웃·실패 포함 종료 및 reap. 외부 도구 실행/웹페이지 명령/파일·계정 접근 기능 없음. 모든 응답은 비신뢰 데이터; 실행하지 않는다. 합성 테스트의 한국어 5개 사례는 요청 보존과 계약 테스트이며 언어 품질 평가가 아니다.

## 모델
- Hwigoat AI · OpenAI gpt-oss-20b, Apache-2.0 (OpenAI 기반 표시). [공식 자료](https://openai.com/index/introducing-gpt-oss/) · [Harmony 검증](https://developers.openai.com/cookbook/articles/gpt-oss/verifying-implementations) · [GGUF](https://huggingface.co/ggml-org/gpt-oss-20b-GGUF). MXFP4 파일 12.11 GB; 모델 실행 메모리 16 GB급, 8 GB VRAM 전체 탑재 불가. 실제 20B 추론/한국어 품질/가속 미검증.
- 실험용 SmolLM2-135M-Instruct, Apache-2.0, [원본](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct) · [GGUF 변환](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF). 영어 소형 모델로 통합 smoke에만 사용.
- [llama.cpp 서버](https://github.com/ggml-org/llama.cpp/tree/master/tools/server), MIT. 고정 릴리스/파일 SHA-256, 별도 모델 설치. 실행 때 다운로드하지 않는다. 재배포 시 모델 및 런타임 라이선스/NOTICE와 원저작자 표시 포함. 사용자 실제 데이터 투입 전 운영체제 수준 워커 제한(전용 읽기 제한/네트워크/프로세스 트리), 전체 DLL 포함 서명된 런타임 묶음, 포트 PID 인증, CPU/RAM/GPU 리소스 게이트, 한국어 실측과 안전 평가를 완료해야 한다. 현재는 개발자/CI 합성 입력만.

## 검증
`cargo run --manifest-path browser/Cargo.toml --locked --release --example hwigoat_ai_lab -- --self-check`
합성: 대기·비공개·거절·입력 초과 무실행, 5개 한국어 사례(요약, 번역, 존댓말, 형식 따르기, 확인불가 답변), Harmony 호환 계약, 인증 실패·악성 도구 출력·프로토콜 오류·과다 출력·워커 크래시·취소·시간 초과 후 프로세스 정리. 실제 작은 모델: Windows 고정 런타임/모델, 방화벽 제한 하 합성 입력만. 실제 20B와 품질은 별도 검증.
