# A-sentence-reading (문장 읽기) — Claude 작업 안내

논문 PDF를 위에는 문장 하나, 아래에는 그림 하나로 쪼개 화살표로 넘기며 읽는 리더.
제품 소개는 `README.md`, 의도는 `docs/PRODUCT.md`, 구조는 `docs/ARCHITECTURE.md`, 설계 색인은 `docs/design/README.md`.

## 먼저 알아둘 것

- **운영 경로는 하나:** Android 앱(APK) → Cloud Run.
  https://asr-sentence-reading-984608876300.asia-northeast3.run.app (`/api/status`)
  PC에서 로컬 서버(uvicorn)를 켜서 쓰는 경로는 없앴다 (design/138). 다시 만들지 않는다.
- **로컬 작업 폴더:** `D:\A-sentence-reading` (2026-12까지는 `D:\.cursor\repos\A-sentence-reading`).
- **주석:** 이유가 필요한 곳에 `# WHY:` (`docs/COMMENTING.md`).
- 스택: Python 3.11+ · FastAPI · Vanilla HTML/CSS/JS · Flutter(Android, `mobile/`) · PyMuPDF · Gemini · GCS

## 항상 지키는 규칙 (`.claude/rules/`)

| 파일 | 내용 |
|------|------|
| `deploy-live-guard.md` | 새 작업 시작 시 `python scripts/session_freshness_guard.py`, 배포 전 버전 bump·`pre_deploy_guard.py`, live보다 낮은 버전 배포 금지 |
| `evidence-floor-guard.md` | 169c/d/e 관측 센서(`FROZEN_KINDS`)를 지우지 않는다 |
| `click-jobs.md` | 오래 걸리는 작업(배포+설치, 전체 테스트, 웹 빌드)은 사용자가 `click\*.bat`를 더블클릭해서 돌린다. 에이전트 셸에서 기다리지 않는다 |
| `smooth-ship-launch.md` | 배포 `scripts/ship_cloud_pair.ps1`, APK `scripts/build_release_apk.ps1`, 파이썬 테스트 `scripts/pytest.cmd` |
| `windows-flutter-test.md` | Flutter 테스트는 `scripts/flutter_test.cmd`. `$env:ProgramFiles(x86)`을 직접 넣지 않는다 |
| `azure-box-gate.md` | Azure 읽기 순서 작업은 `scripts/azure_box_gate.py`부터 |
| `section-order-probe.md` | 섹션 문장이 논문과 다르면 `scripts/section_order_probe.py`부터 |
| `figure-pipeline-guard.md` | PDF 그림 파이프라인 파일을 만질 때만 읽힘. slot carousel(design/151)을 되돌리지 않는다 |

## 자동 가드 (hook)

`.claude/settings.json`: Bash로 `deploy_cloud_run.sh/.ps1`이나 `gcloud run deploy` / `gcloud run services replace`를 실행하려 하면
`.claude/hooks/cursor_hook_bridge.py`가 `scripts/hook_block_stale_asr_deploy.py`(→ `pre_deploy_guard.py`)를 먼저 돌린다.
live보다 낮거나 같은 버전, main보다 뒤처짐, 커밋 안 한 변경이 있으면 막는다. 가드가 답을 못 주면 막는 쪽으로 동작한다.
막히면 우회하지 말고 이유를 사용자에게 알린다. `ASR_SKIP_DEPLOY_GUARD=1`은 사용자가 비상이라고 말한 경우만.

## Windows에서 실행·테스트

- 파이썬 테스트: `scripts\pytest.cmd [args]` (bare `python -m pytest`는 다른 사본을 import할 수 있음)
- Flutter 테스트: `scripts\flutter_test.cmd`
- 커밋: `scripts\git_commit.cmd -Message "..." -Body "..."` (이 PC의 `bash`는 WSL 스텁이라 heredoc 커밋이 죽는다)
- 사용자 더블클릭용: `click\00_selftest.bat`, `01_tests.bat`, `02_ship_and_install.bat`, `03_web_build.bat`, `04_install.bat` (design/402·404)
- 배포 후 확인: `python scripts/verify_live_status.py --require-azure-layout --min-pipeline rich-v20 --expect <버전>`

## 차헌 님이 정한 방향 (설계 문서에 반영됨)

- **안 쓸 때는 돈이 나가지 않게:** 아무도 안 쓸 때 서버를 깨우지 않는다(design/396), 화면이 선택돼 있지 않으면 위치 묻기를 멈춘다.
  마우스 움직임은 활동으로 치지 않는다(design/511). 클라우드 비용 정리는 design/507.
- **AI 묻기 = 문장별 발표·토론 연습:** 원문 + 핀 프롬프트 + 내가 말한 설명을 묶어 보낸다. 핀 프롬프트가 늘 시작점,
  여러 프롬프트는 스와이프, 순서는 관리 화면에서(핀은 맨 위). PC와 폰이 프롬프트를 공유한다 (design/514·515·516).
- 설계 결정은 `docs/design/`에 번호 붙은 문서로 쌓여 있다 (색인 `docs/design/README.md`). 기능을 바꾸기 전에 관련 번호 문서를 먼저 읽는다.

## PC 환경 메모

- 예전 자료: `D:\.cursor\archive`. `E:`는 예전 컴퓨터의 C 드라이브다. 잃어버린 파일은 GCS, D:, E: 중에 있을 수 있다.
- 폰 화면은 scrcpy로 본다.

## 다른 저장소와의 연결

API 키를 `D:\GC-auto\data_pc\gc_automation.env`에서 읽는다 (옛 `D:\.cursor\repos\GC-auto\...`도 뒤 순서로 찾는다)
(`src/sentence_reading/llm/env.py`, `scripts/ship_release.sh`, `scripts/sync_github_cd_secrets.sh`, `scripts/upload_gcs_runtime_secrets.py`).
그 파일을 옮기지 않는다.
