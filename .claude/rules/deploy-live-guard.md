---
description: ASR Cloud Run — stale 워크트리·다운그레이드 배포 금지 (design/155). 다른 채팅이 live를 덮지 않게.
---

# Deploy live guard (design/155) — 강제

## 문제

여러 채팅(예전 Cursor 포함)·옛 워크트리에서 **이미 live에 올라간 수정보다 낮은 버전**을 커밋·배포하면 Cloud Run live가 **회귀**한다.

## 새 채팅 / 의심 워크트리 — FIRST

```bash
python scripts/session_freshness_guard.py
```

- exit 1 (`must_pull`) → `git fetch && git pull --ff-only origin main` **먼저**. 제품 패치·배포 금지.
- `local_version` < `live_version` → **옛 채팅 잔재**. 덮어쓰기 배포 시도하지 말 것.

## 배포 전 필수 (에이전트·사람 공통)

0. `python scripts/session_freshness_guard.py` (또는 `pre_deploy_guard.py --allow-same-version`)
1. `git fetch origin && git pull --ff-only origin main`
2. `app.py` `version` / `/api/status` `version` / `mobile/pubspec.yaml` / `config.dart` **동시** bump (live **초과**)
3. `python scripts/pre_deploy_guard.py` — **exit 0**
4. 커밋은 **Windows** `scripts/git_commit.cmd -Message "..." -Body "..."` (design/296·298). `powershell -File scripts/git_commit.ps1` 는 실행 정책에 막힌다. 그 다음 `scripts/ship_cloud_pair.ps1` (Git Bash 경로가 고정됨). 래퍼가 Windows `git.exe`로 먼저 push 한다. bash 안에서 push 하지 말 것. `bash` / `bash -lc` + heredoc 으로 `git commit` 하지 말 것 — 이 PC의 `bash`는 WSL 스텁이고, heredoc 은 메시지가 빠져 `EDITOR unset` 으로 죽는다. 배포가 끝나기 전에 APK 빌드를 시작하지 말 것.
5. 모바일 테스트는 `scripts/flutter_test.cmd` (design/299). bare `flutter test` 와 `$env:ProgramFiles(x86)` 는 이 PC에서 테스트 전에 죽는다. 새 테스트는 파일 끝에 추가한다.
6. APK 멈춤은 `scripts/build_release_apk.ps1` 가 처리한다 (design/300·303·305). 배포 live 확인 뒤에만 시작한다. 기기가 하나면 `adb install -r` 까지 하고 `versionName`을 확인한다. 빌드 시작 전에 `ProgramFiles(x86)` 을 `SetEnvironmentVariable` 로 잡는다. `BUILD FAILED` 로그가 멈췄거나 APK 파일 크기가 안정되면 hung flutter 를 끊는다. 재시도 전에 `GradleDaemon` 이 사라진 뒤에만 다음 빌드를 시작한다.
7. Python 테스트는 `scripts/pytest.cmd` (design/303). bare `python -m pytest` 는 Desktop 옛 트리를 import 할 수 있다.

## 절대 하지 말 것

- live 버전 확인 없이 `gcloud run deploy` 직접 호출
- `ASR_SKIP_DEPLOY_GUARD=1` — 사용자가 **비상**이라고 명시한 경우만
- main보다 뒤처진 로컬에서 배포
- 다른 채팅의 낮은 버전으로 live 덮어쓰기

## 가드가 막는 것

| 조건 | 오류 |
|------|------|
| 로컬 버전 < live | `local_version_downgrade` |
| 로컬 버전 == live | `same_version_redeploy_blocked` |
| 169c/d/e 센서 삭제 | `evidence_floor:*` (design/169g) |
| `origin/main` 보다 N커밋 뒤 (**main**) | `git_behind_remote_by_N` |
| tracked 파일 uncommitted | `working_tree_dirty` |
| app.py ≠ pubspec ≠ config | version mismatch |
| live `deploy_git_sha` == HEAD | `already_deployed_sha` |

## 기계적 차단

- Claude Code hook: `.claude/settings.json` (PreToolUse Bash) → `.claude/hooks/cursor_hook_bridge.py` → `scripts/hook_block_stale_asr_deploy.py`
- fail closed: 훅이 답을 못 주면 배포 명령 자체 deny
- (Cursor 시절: 전역 `%USERPROFILE%\.cursor\hooks\block-stale-cloud-deploys.py`)

## 배포 후

```bash
python scripts/verify_live_status.py --require-azure-layout --min-pipeline rich-v20 --expect <new_version>
```

## 문서

`docs/design/155-deploy-live-guard.md` · `docs/design/173-capacity-isolation-roadmap.md` (**Implementation hazards** — 173a 착수 전 필독)
