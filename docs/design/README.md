# Design index — 구현용 쪼개진 설계

상위 제품·UX는 [PRODUCT.md](../PRODUCT.md) · [UX.md](../UX.md) · [ARCHITECTURE.md](../ARCHITECTURE.md).  
아래는 **코드를 쓰기 직전에 필요한 계약·알고리즘·상태·한계**다.

| # | 문서 | 채운 빈틈 |
|---|------|-----------|
| 00 | [00-milestones.md](00-milestones.md) | 무엇을 언제 구현할지 · 합격 기준 |
| 01 | [01-data-model.md](01-data-model.md) | 필드·ID·직렬화·불변조건 디테일 |
| 02 | [02-pdf-extract.md](02-pdf-extract.md) | PyMuPDF 전략·그림 필터·다단·실패 |
| 03 | [03-sentence-split.md](03-sentence-split.md) | 경계 규칙·약어·픽스처 |
| 04 | [04-api-contract.md](04-api-contract.md) | HTTP 스키마·에러 코드 |
| 05 | [05-session-store.md](05-session-store.md) | 세션 수명·디스크 레이아웃 |
| 06 | [06-ui-states.md](06-ui-states.md) | UI 상태머신·빈/로딩/에러 |
| 07 | [07-typography-tokens.md](07-typography-tokens.md) | CSS 토큰 수치·변경 규칙 |
| 08 | [08-errors.md](08-errors.md) | 에러 분류·사용자 메시지 |
| 09 | [09-testing.md](09-testing.md) | 단위/계약 테스트·픽스처 |
| 10 | [10-security-limits.md](10-security-limits.md) | 업로드·경로·리소스 한도 |
| 11 | [11-figure-collapse.md](11-figure-collapse.md) | 스플리터 드래그로 그림 접기·문장 상단화 |
| 12 | [12-gemini-debone.md](12-gemini-debone.md) | Gemini로 저자·인용 가시 제거 · Title/Abstract/Body |
| 13 | [13-rich-text-two-pass.md](13-rich-text-two-pass.md) | 전역 survey + 청크 debone · sub/sup/이탤릭 HTML |
| 14 | [14-vision-ocr-router.md](14-vision-ocr-router.md) | PyMuPDF 품질 판정 + 선택적 Gemini vision OCR |
| 15 | [15-tts-and-gestures.md](15-tts-and-gestures.md) | Cloud TTS · 접기 제스처 제거 · 크롭 유지 |
| 16 | [16-sentence-notes.md](16-sentence-notes.md) | 문장별 성찰 노트 · Enter×3 닫기 · localStorage |
| 17 | [17-rumination-revisions.md](17-rumination-revisions.md) | append-only 리비전 · 섹션 분기 리뷰 |
| 18 | [18-paper-library.md](18-paper-library.md) | 보관 목록 UI · cache open |
| 19 | [19-pipeline-cache.md](19-pipeline-cache.md) | stale 보관본 정책 · 재분석 |
| 20 | [20-source-backup.md](20-source-backup.md) | 원본 PDF/DOCX 백업 · 재분석 |
| 21 | [21-progress-restore.md](21-progress-restore.md) | 문장·그림 진행 localStorage |
| 22 | [22-google-auth-gcs.md](22-google-auth-gcs.md) | Google 로그인 · UID별 GCS 칸 |
| 23 | [23-multi-auth-link.md](23-multi-auth-link.md) | 카카오·이메일 · 계정 연결 |
| 24 | [24-gcs-bucket-enable.md](24-gcs-bucket-enable.md) | GCS 버킷 실연결 (운영) |
| 25 | [25-cloud-run.md](25-cloud-run.md) | Cloud Run 문지기 (PC 꺼도) |
| 26 | [26-cloud-run-oauth-origin.md](26-cloud-run-oauth-origin.md) | Run URL · Google OAuth 원본 |
| 27 | [27-usage-metering.md](27-usage-metering.md) | 유저별 사용량 · 추정 비용 |
| 28 | [28-fig-ref-jump.md](28-fig-ref-jump.md) | Fig. N → 그림 점프 칩 |
| 29 | [29-compound-figures.md](29-compound-figures.md) | 복합 그림 1a/1b · rich-v4 |
| 30 | (삭제) | 음절 보조 — **하지 않음** · 0.2.30 원복 |
| 31 | [31-reading-order.md](31-reading-order.md) | 다단 좌→우 순서 · 기하+vision |
| 32 | [32-github-cd.md](32-github-cd.md) | GitHub CI · Cloud Run CD 게이트 |
| 33 | [33-mobile-flutter.md](33-mobile-flutter.md) | Android Flutter 「문장 읽기」 · API 재사용 · APK |
| 34 | [34-tab-close.md](34-tab-close.md) | 논문 탭 × 닫기 · 탭 범위 저장 |
| 35 | [35-translate-simple.md](35-translate-simple.md) | 영→한 단순 번역 · on/off |
| 36 | [36-translate-pipeline.md](36-translate-pipeline.md) | draft→sense→polish |
| 37 | [37-stt-browser.md](37-stt-browser.md) | 브라우저 STT · 단어 diff |
| 38 | [38-stt-server.md](38-stt-server.md) | 서버 STT · MediaRecorder |
| 39 | [39-translate-side-by-side.md](39-translate-side-by-side.md) | EN\|KO 좌우 동형 |
| 40 | [40-ingest-section-translate.md](40-ingest-section-translate.md) | ingest 섹션 번역 · 요지 · 캡션 |
| 41 | [41-cite-ref-open.md](41-cite-ref-open.md) | 각주 → References → DOI/Crossref |
| 42 | [42-translate-ingest-only.md](42-translate-ingest-only.md) | live 번역 제거 · 보관본 백필 |
| 58 | [58-header-overflow.md](58-header-overflow.md) | 헤더 파일 열기 + `⋯` · Live Enable/IPS 밖 |
| 59 | [59-guide-header.md](59-guide-header.md) | Guide 밖/`⋯` 안 · 안내 dialog |
| 60 | [60-panel-hints.md](60-panel-hints.md) | 패널 단축키 줄 기본 숨김 · Guide 옵션 |
| 61 | [61-mobile-email-auth.md](61-mobile-email-auth.md) | Flutter 이메일 로그인 · asr_session |
| 62 | [62-mobile-library.md](62-mobile-library.md) | Flutter 보관 목록 · open |
| 63 | [63-mobile-reader.md](63-mobile-reader.md) | Flutter reader independent cursors |
| 64 | [64-mobile-tts.md](64-mobile-tts.md) | Flutter TTS · POST /api/tts 재생 |
| 65 | [65-mobile-oauth.md](65-mobile-oauth.md) | Flutter Google·카카오 OAuth |
| 66 | [66-mobile-theme.md](66-mobile-theme.md) | Flutter 테마 system/light/dark |
| 67 | [67-access-gate.md](67-access-gate.md) | OTP 초대 코드 · admin allow/deny |
| 68 | [68-mobile-shell-nav.md](68-mobile-shell-nav.md) | 로그인 게이트 · 탭 3개 · 설정에 계정/서버 |
| 69 | [69-access-gate-gcs.md](69-access-gate-gcs.md) | 액세스 게이트 초대·이벤트·redeem → GCS 공유 |
| 70 | [70-mobile-upload.md](70-mobile-upload.md) | Flutter 단일 PDF 업로드 · 클라우드 |
| 71 | [71-mobile-upload-resume.md](71-mobile-upload-resume.md) | 이어올리기 · GCS job · 앱 재접속 |
| 72 | [72-chunked-upload.md](72-chunked-upload.md) | 조각 업로드 · prefix 무결성 이어보내기 |
| 73 | [73-ingest-rate-limit.md](73-ingest-rate-limit.md) | 업로드·ingest 호출 횟수 한도 |
| 74 | [74-bg-upload-notify.md](74-bg-upload-notify.md) | 백그라운드 업로드 알림 · FG · 완료 탭 열기 |
| 75 | [75-upload-interrupt-resume.md](75-upload-interrupt-resume.md) | 전화·중단 후 업로드 자동 재개 |
| 76 | [76-upload-workmanager.md](76-upload-workmanager.md) | 프로세스 종료 후 WorkManager 이어올리기 |
| 77 | [77-email-magic-link.md](77-email-magic-link.md) | 이메일 매직링크 로그인 · 앱 딥링크 |
| 78 | [78-no-email-password-signup.md](78-no-email-password-signup.md) | 이메일 비밀번호 가입/로그인 제거 · OAuth+매직링크 |
| 79 | [79-shadowing-opt-in.md](79-shadowing-opt-in.md) | 쉐도잉 연습 옵트인 · 킬·설정 토글 |
| 80 | [80-shadowing-chunks.md](80-shadowing-chunks.md) | 쉐도잉 청크 계획 · 유저별 ingest/백필 |
| 81 | [81-header-more-overflow.md](81-header-more-overflow.md) | 헤더 ⋯ overflow · CD 쉐도잉 킬 |
| 82 | [82-shadowing-practice-loop.md](82-shadowing-practice-loop.md) | 쉐도잉 연습 모드 · 루프·takes |
| 83 | [83-login-required-gate.md](83-login-required-gate.md) | 로그인 강제 게이트 · 웹·API·앱 |
| 84 | [84-access-waiting-ux.md](84-access-waiting-ux.md) | 로그인 후 초대 대기 전용 셸 |
| 85 | [85-web-magic-link-only.md](85-web-magic-link-only.md) | 웹 이메일 매직링크만 · 비밀번호 UI 제거 |
| 86 | [86-live-smtp-wiring.md](86-live-smtp-wiring.md) | 라이브 SMTP 배선 · status · CD 전달 |
| 87 | [87-device-apk-magic-invite-e2e.md](87-device-apk-magic-invite-e2e.md) | 실기 APK 0.3.3 · 매직→대기→초대 입력 |
| 88 | [88-rich-display-tts-polish.md](88-rich-display-tts-polish.md) | 웹·앱 첨자 표시 · TTS 단위 손질 |
| 89 | [89-device-rich-display-e2e.md](89-device-rich-display-e2e.md) | 실기 보관 논문 · 첨자 표시+TTS E2E |
| 90 | [90-tts-unit-lexicon.md](90-tts-unit-lexicon.md) | TTS 단위 사전 · Wh/L≠텅스텐 |
| 91 | [91-device-tts-unit-lexicon-e2e.md](91-device-tts-unit-lexicon-e2e.md) | 실기 Wh/L TTS 청취 확인 |
| 92 | [92-figure-caption-order.md](92-figure-caption-order.md) | 그림·표 캡션 번호 순 · GA 예외 |
| 93 | [93-remove-live-enable-footer.md](93-remove-live-enable-footer.md) | 앱 Live Enable/IPS 푸터 제거 |
| 94 | [94-figure-zoom-fill-frame.md](94-figure-zoom-fill-frame.md) | 그림 줌이 프레임 전체 사용 |
| 95 | [95-reader-swipe-nav.md](95-reader-swipe-nav.md) | 문장·그림 가로 스와이프 이전/다음 |
| 96 | [96-tts-settings-tab.md](96-tts-settings-tab.md) | TTS 배속을 설정 탭으로 |
| 97 | [97-reader-panel-expand.md](97-reader-panel-expand.md) | 문장/그림 더블탭 전체 화면 |
| 98 | [98-reader-split-drag.md](98-reader-split-drag.md) | 분할 바 드래그 · 자석 · 엣지 스냅 |
| 99 | [99-mobile-translate-opt-in.md](99-mobile-translate-opt-in.md) | 모바일 번역 설정 옵트인 |
| 100 | [100-reader-chrome-toggle.md](100-reader-chrome-toggle.md) | 읽기 프레임 헤더 탭 토글 |
| 101 | [101-library-reorder.md](101-library-reorder.md) | 보관 목록 드래그 순서 |
| 102 | [102-library-delete.md](102-library-delete.md) | 보관 휴지통 삭제 · 기록 정리 |
| 103 | [103-mobile-tts-voice-random.md](103-mobile-tts-voice-random.md) | 모바일 TTS 목소리·랜덤 난이도 |
| 104 | [104-hide-settings-invite-when-allowed.md](104-hide-settings-invite-when-allowed.md) | 설정 초대 코드 승인·관리자 숨김 |
| 105 | [105-upload-fail-notify.md](105-upload-fail-notify.md) | 업로드 실패 알림 · 폴링 20분 |
| 106 | [106-ingest-quality-timeout.md](106-ingest-quality-timeout.md) | 품질 단계 Gemini 타임아웃 · GCS 진행률 |
| 107 | [107-ingest-job-reclaim.md](107-ingest-job-reclaim.md) | Cloud Run 인스턴스 간 ingest job 재개 |
| 108 | [108-fail-closed-no-cache.md](108-fail-closed-no-cache.md) | 보관 cache 없이 완료 금지 |
| 109 | [109-dismiss-library-ingest-error.md](109-dismiss-library-ingest-error.md) | 보관함 인제스트 에러 닫기 · terminal 초안 정리 |
| 110 | [110-ingest-checkpoint-envelope.md](110-ingest-checkpoint-envelope.md) | ingest checkpoint 봉투 · reclaim 수락/폐기 |
| 111 | [111-fix-want-chunks-nameerror.md](111-fix-want-chunks-nameerror.md) | want_chunks NameError 복구 · open JSON 실패 |
| 112 | [112-ingest-resume-skip.md](112-ingest-resume-skip.md) | ingest mid-stage resume skip (payload 소비) |
| 113 | [113-shadowing-chunk-budget.md](113-shadowing-chunk-budget.md) | shadowing chunk build 시간 예산·이어하기 |
| 114 | [114-library-open-empty-session.md](114-library-open-empty-session.md) | 보관 열기 빈 세션 거절 · GCS 재pull |
| 115 | [115-reader-clip-without-decoration.md](115-reader-clip-without-decoration.md) | 읽기 패널 clipBehavior null crash · ClipRect |
| 116 | [116-figure-pinch-vs-swipe.md](116-figure-pinch-vs-swipe.md) | 그림 핀치 vs 스와이프 제스처 충돌 완화 |
| 117 | [117-figure-swipe-one-finger.md](117-figure-swipe-one-finger.md) | 그림 넘기기 = 한 손가락만 |
| 118 | [118-figure-pinch-sensitivity.md](118-figure-pinch-sensitivity.md) | 그림 핀치 줌 민감도 (확실히 체감) |
| 119 | [119-shadowing-chunks-build-failclosed.md](119-shadowing-chunks-build-failclosed.md) | shadowing chunks/build 500·pending 이어받기 |
| 120 | [120-shadowing-retry-replay.md](120-shadowing-retry-replay.md) | 쉐도잉 「다시」·「다시 듣기」 |
| 121 | [121-library-open-gcs-first.md](121-library-open-gcs-first.md) | 보관 열기 GCS-first · pull 실패 시 로컬 금지 |
| 122 | [122-library-reorder-no-white-flash.md](122-library-reorder-no-white-flash.md) | 보관 드래그 흰 섬광 제거 |
| 123 | [123-progress-restore-precise.md](123-progress-restore-precise.md) | 진행 복원 문장+그림 정밀 · fail-closed |
| 124 | [124-missing-figures.md](124-missing-figures.md) | 빠진 그림 정직한 빈 슬롯 · 앱 Fig. 점프 |
| 125 | [125-caption-anchored-figures.md](125-caption-anchored-figures.md) | 캡션 우선 Fig/Table/Scheme 추출 |
| 126 | [126-soft-caption-labels.md](126-soft-caption-labels.md) | 소프트 캡션 라벨 |
| 127 | [127-caption-word-join.md](127-caption-word-join.md) | Elsevier 단어 줄바꿈 캡션 이어붙이기 |
| 128 | [128-clip-column-width.md](128-clip-column-width.md) | 표/그림 단 폭 클립 |
| 129 | [129-lazy-figure-open.md](129-lazy-figure-open.md) | 문장 먼저 열기 · 그림 ±1 창 |
| 130 | [130-cloud-error-logs.md](130-cloud-error-logs.md) | 오류 탐지 · 클라우드 로그 · 관리자 배지 |
| 131 | [131-caption-full-text.md](131-caption-full-text.md) | 캡션 전문(줄바꿈·스크롤) · normalize 상한 |
| 132 | [132-ingest-cancel.md](132-ingest-cancel.md) | 업로드·정제 중 취소 (조기 discard · ready+ 거절) |
| 133 | [133-logout-session-isolation.md](133-logout-session-isolation.md) | 로그아웃·계정전환 로컬 세션/보관함 격리 |
| 134 | [134-ingest-upload-hang.md](134-ingest-upload-hang.md) | 업로드·정제 진전 없음 hang · 오류 로그 |
| 135 | [135-cover-as-figure.md](135-cover-as-figure.md) | 표지(제목 페이지) → 그림 캐러셀 1번 |
| 136 | [136-strip-adjacent-articles.md](136-strip-adjacent-articles.md) | 옆 논문 페이지 제거 (첫 논문만) |
| 137 | [137-split-caption-lumps.md](137-split-caption-lumps.md) | 캡션 덩어리 쪼개기 (다중 라벨 분리) |
| 138 | [138-no-local-server-traces.md](138-no-local-server-traces.md) | 로컬 서버 흔적 제거 (Live+폰만) |
| 139 | [139-fig-ref-chip-formal.md](139-fig-ref-chip-formal.md) | Fig. 점프 칩 정식화 (앱+웹 · 문장 아래) |
| 140 | [140-mobile-mvp-backlog-split.md](140-mobile-mvp-backlog-split.md) | Flutter MVP 백로그 쪼개기 (33) |
| 141 | [141-mobile-sentence-notes.md](141-mobile-sentence-notes.md) | ~~모바일 문장 노트~~ (**취소**) |
| 142 | [142-no-keyboard-sentence-notes.md](142-no-keyboard-sentence-notes.md) | 키보드 문장 노트 제거 (녹음 연습 유지) |
| 143 | [143-swipe-direction-flip.md](143-swipe-direction-flip.md) | 스와이프 방향 관례 정정 (왼쪽=다음) |
| 144 | [144-paper-retention-ttl.md](144-paper-retention-ttl.md) | 보관 TTL · ⚠️ · 연장 · purge |
| 145 | [145-mobile-library-reanalyze.md](145-mobile-library-reanalyze.md) | 보관 재분석 앱 UI |
| 146a | [146a-mobile-account-link.md](146a-mobile-account-link.md) | 앱 계정 연결/해제 (Settings) |
| 146c | [146c-mobile-kakao-oauth-scheme.md](146c-mobile-kakao-oauth-scheme.md) | 카카오 OAuth scheme (flutter_web_auth_2) |
| 146b | [146b-account-warehouse-merge.md](146b-account-warehouse-merge.md) | 계정 창고 병합 (**후보**) |
| 160 | [160-mobile-library-reader-polish.md](160-mobile-library-reader-polish.md) | 보관 메타 · Title Page · shadowing GCS · 북마크 배지 |
| 161 | [161-mobile-apk-download.md](161-mobile-apk-download.md) | 설정 APK 다운로드 |
| 162 | [162-practice-camera-mirror.md](162-practice-camera-mirror.md) | 연습 카메라 미러 · 만료 날짜 |
| 163 | [163-figure-layout-edit-v2.md](163-figure-layout-edit-v2.md) | Figure layout edit v2 · slot_plan · commit |
| 164 | [164-fig-ref-panel-fallback.md](164-fig-ref-panel-fallback.md) | Fig-ref 패널 폴백 |
| 166 | [166-reader-annotations.md](166-reader-annotations.md) | 모바일 주석 MVP · GCS sidecar · 하이라이트·메모 |
| 167 | [167-debone-quality-guards.md](167-debone-quality-guards.md) | debone 품질 가드 · warnings 영속 · Body 진단 |
| 168 | [168-ingest-observability.md](168-ingest-observability.md) | ingest·open·figures 과잉 계측 · phase · T1–T10 · [체크리스트](168-audit-checklist.md) |
| 169 | [169-agent-evidence-bus.md](169-agent-evidence-bus.md) | 전역 증거 버스 · UI 없음 · 에이전트 pull · [체크리스트](169-audit-checklist.md) |
| 169c | [169c-dense-translate-open-auth.md](169c-dense-translate-open-auth.md) | 번역·open·auth 촘촘 evidence (0.3.124) |
| 169d | [169d-full-product-evidence.md](169d-full-product-evidence.md) | 전 제품 P0/P1 evidence (0.3.125) |
| 169e | [169e-google-batch-evidence.md](169e-google-batch-evidence.md) | Google batch/chunk call evidence (0.3.126) |
| 169g | [169g-causal-handoff-evidence.md](169g-causal-handoff-evidence.md) | 인과 handoff 설계 + evidence floor 가드 (7d retention 목표) |
| 169h | [169h-interior-checkpoint-evidence.md](169h-interior-checkpoint-evidence.md) | 단계 **안쪽** checkpoint / `blocked_on` densify (title→next 스톨) |
| 169i | [169i-artifact-transfer-ledger.md](169i-artifact-transfer-ledger.md) | 조각 source→sink 장부 (hash·locator·transfer; **0.3.134** I0–I2) |
| 169j | [169j-translate-on-item-off-critical-path.md](169j-translate-on-item-off-critical-path.md) | 번역 `on_item` cold path 분리 · writer/DropOldest (**0.3.135**) |
| 169k | [169k-observability-pull-verdicts.md](169k-observability-pull-verdicts.md) | pull/track verdict 규칙 · I3 figure · I4/K3–K4 로드맵 |
| 169o | [169o-harmonize-residual.md](169o-harmonize-residual.md) | ingest 후 harmonize residual · 배너 honesty |
| 169p | [169p-shadowing-practice-evidence.md](169p-shadowing-practice-evidence.md) | 쉐도잉 prep 증거·verdict (제품 수정 전) |
| 171 | [171-device-figure-cache.md](171-device-figure-cache.md) | 폰 그림·표 영구 캐시 · 삭제 시 purge |
| 172 | [172-access-sticky-on-timeout.md](172-access-sticky-on-timeout.md) | access/status 타임아웃 시 sticky unlock · 승인대기 튕김 방지 |
| 173 | [173-capacity-isolation-roadmap.md](173-capacity-isolation-roadmap.md) | 용량·격리 로드맵 (access TTL → Run bump → worker) |
| 174 | [174-worker-gcs-uid-library-list.md](174-worker-gcs-uid-library-list.md) | worker GCS uid 바인딩 · 목록 miss · papers_upload_fail (**0.3.156**) |
| 175 | [175-papers-gcs-orphan-invariant.md](175-papers-gcs-orphan-invariant.md) | papers GCS orphan 불변식 · prefix wipe · supersede GC (**0.3.157**) |
| 176 | [176-focus-practice-pomodoro.md](176-focus-practice-pomodoro.md) | 따라 말하기 10분 집중 시계 · 일일 성공 · tomato chrome (**0.3.159**) |
| 177 | [177-paper-delete-causal-evidence.md](177-paper-delete-causal-evidence.md) | 보관 삭제 인과 증거 densify · timeout honesty (**0.3.160**) |
| 182 | [182-ai-ask-partial-highlight.md](182-ai-ask-partial-highlight.md) | AI ask · 부분 하이라이트 (→0.3.172) |
| 183 | [183-reader-layout-by-first-fig-chip.md](183-reader-layout-by-first-fig-chip.md) | 첫 Fig/Table 칩 기준 리더 레이아웃 (**0.3.175**) |
| 184 | [184-ingest-artifact-ttl.md](184-ingest-artifact-ttl.md) | ingest 중간물 TTL 폐기 (**0.3.177**) |
| 185 | [185-local-paper-sot.md](185-local-paper-sot.md) | 분석 논문 로컬 SoT · handoff + abandon/bulk/polish (**0.3.181**) |
| 186 | [186-device-transfer-pack.md](186-device-transfer-pack.md) | 7일 기기 이전 팩 · papers와 분리 (**0.3.180**) |

**구현 순서 (강제):** 00 → 01 → 04/05 뼈대 → 02 → 03 → 06/07 UI 연결 → 08/09/10 보강.  
스플리터(11)는 UI 스켈레톤과 함께 구현 가능 (PDF와 무관).  
13은 12 위에 이어서 구현.  
14는 PDF ingest에서 12/13 직전(텍스트 복구)에 붙는다.  
15는 UI·TTS (레이아웃 접기보다 크롭·읽기 우선; 배속은 Signalsmith vendored + 폴백).  
16은 UI만 (서버 없음 · TTS Enter와 충돌 주의).  
17은 16 위에 리비전·분기 리뷰 (TTS·노트·voice·논문캐시 GCS 0.2.12 — 원본 PDF는 미동기).  
18은 17 캐시 위에 보관 목록·즉시 열기·목록 삭제 (0.2.14).  
19는 stale `pipeline_version` 표시·ingest 재분석·open 허용 (0.2.15).  
20은 원본 PDF/DOCX 백업·GCS sync·보관 「재분석」 (0.2.16).  
21은 M5 진행 복원 — `asr.progress.v1` · `content_hash` (0.2.17).  
22는 Google 로그인 · `users/{uid}/` GCS 칸 (0.2.18).  
23은 카카오·이메일 로그인 + 계정 연결 (0.2.19).  
24는 GCS 버킷 실연결 (0.2.20).  
25는 Cloud Run 문지기 (0.2.21–0.2.22 배포).  
26은 Run URL Google OAuth 원본 + 로컬 「클라우드」링크 (0.2.23).  
27은 유저별 사용량·추정 비용 (0.2.24 · **관리자 전용 UI** 0.2.37).  
28은 Fig./Scheme/Table 참조 → 그림 점프 칩 (0.2.25).  
29는 compound figure 1a/1b 균등 분해 · `rich-v4` (0.2.26).  
31은 다단 읽는 순서 — 기하 재정렬 + vision 강제 (0.2.32 · `rich-v5`).  
그림 클립 zoom **8** · `rich-v6` (0.2.41).  
32는 GitHub pytest CI + Cloud Run CD (0.2.33–0.2.35 · Secrets 동기화·CD 켜짐).
33은 Android Flutter 앱 「문장 읽기」 — Cloud Run API 재사용 · APK 사이드로드 (문서; 구현 후속).  
34는 논문 탭 × 닫기 — 진행·노트 저장 후 탭만 닫기 (0.2.42).  
35는 영→한 단순 번역 + 표시 on/off (0.2.43) — 다단계 번역은 후속.  
36는 영→한 다단계 번역 draft→sense→polish (0.2.44) — 기본 pipeline · simple 호환.  
37는 브라우저 STT 발음 연습 — 원문 vs 인식 diff · 점수 없음 (0.2.45).  
38는 서버 STT — MediaRecorder 업로드 · Gemini 전사 · 브라우저 폴백 (0.2.46).  
39는 번역 표시 EN|KO 좌우 동형 — 전체·축소 공통 (0.2.47).  
40는 첨부 시 섹션 번역 + 요지 재감수 + 캡션 (0.2.48).  
41는 본문 각주 → References → DOI/Crossref 원문 열기 (0.2.49).  
42는 읽기 live 번역 제거 · 보관본 KO 백필 (0.2.50).
43는 섹션 번역 stage 진행 문구 세분화 (0.2.51).  
44는 compound 자동 분리 ingest 끊기 · rich-v7 (0.2.52).
45는 progressive 읽기 열기 · 단계 KO (0.2.53).
46는 섹션 번역 문장 병렬 · ASR_TRANSLATE_WORKERS (0.2.54).  
47는 Flutter `mobile/` 스캐폴드 · status 클라이언트 (0.2.55).  
48는 Flutter `android/` 플랫폼 · applicationId (0.2.56).  
49는 각주 표시 정리 · 박스 [n] 숨김 · FS 칩 hover (0.2.57).  
50는 한글 번역 어절 줄바꿈 · keep-all (0.2.58).  
51는 되새김질 이어 보기 · 한 박스 (0.2.59).
52는 되새김질 목소리 이어 듣기 (0.2.60).
53는 되새김질 on/off 옵션 (0.2.61).
54는 되새김질 일시 정지 클립 다시 듣기/재녹음 (0.2.62).
55는 되새김질 flow 콕 수정 (0.2.63).
56는 되새김질 키보드 패리티 (0.2.64).
57는 되새김질 흰 십자 (0.2.65).  
58는 헤더 「파일 열기」+ `⋯` overflow (0.2.66).  
59는 Guide 헤더 배치 · `⋯` 안 옵션 (0.2.67).  
60는 패널 단축키 안내 줄 기본 숨김 (0.2.68).
61는 Flutter 이메일 로그인·세션 (0.2.69).
62는 Flutter 보관 목록·open (0.2.70).
63는 Flutter 읽기·독립 커서 (0.2.71).
64는 Flutter TTS 현재 문장 재생 (0.2.72).
65는 Flutter Google·카카오 로그인 (0.2.73).
66는 Flutter 테마 3종 (0.2.74).
67는 액세스 게이트 OTP·Allow/Deny (0.2.82).  
68는 모바일 셸 · 로그인 게이트 · 탭 3개 (0.2.84).  
69는 액세스 게이트 GCS 공유 진실 (0.2.86).  
70는 Flutter 단일 PDF 업로드 · 클라우드 (0.2.87).  
71는 이어올리기 · GCS ingest job · 앱 재접속 (0.2.88).  
72는 조각 업로드 · prefix 무결성 이어보내기 (0.2.89).  
73는 업로드·ingest 호출 횟수 한도 (0.3.3).  
76은 프로세스 종료 후 WorkManager 이어올리기 (0.3.3).  
77은 이메일 매직링크 로그인 · 앱 딥링크 (0.3.3).
78은 이메일 비밀번호 가입/로그인 제거 (0.3.3).
79는 쉐도잉 연습 옵트인 킬·설정 토글 (0.3.3).
80 — 쉐도잉 청크 계획(유저별·ingest/백필) (0.3.3).
81 — 헤더 ⋯ overflow · CD 쉐도잉 킬 (0.3.3).
82 — 쉐도잉 연습 모드(루프·유저별 takes) (0.3.3).

음절(30)은 **하지 않음** (원복).
83은 로그인 강제 게이트(웹·API·앱) (0.3.3).
84은 로그인 후 초대 대기 전용 셸 (0.3.3).
87은 실기 APK 0.3.3 · 매직 딥링크 → 대기 → 초대 입력 (0.3.3).
88은 웹·앱 rich 첨자 표시 · TTS 단위·기호 손질 (0.3.4).
89은 실기 보관 논문에서 첨자 표시+TTS 확인 (0.3.4).
90은 TTS 단위 사전 · Wh/L → watt hour per liter (0.3.5).
91은 실기 Wh/L TTS 청취 확인 (0.3.5).
92는 그림·표 캡션 번호 순 정렬 · 초록 옆 GA (0.3.6 · rich-v8).
93은 앱 읽기/쉐도잉 Live Enable·IPS 푸터 제거 (0.3.7).
94는 그림 줌이 프레임 전체(검은 여백 포함)를 사용 (0.3.8).
95는 문장·그림 가로 스와이프 이전/다음 · 그림은 1×만 (0.3.9).
96은 TTS 배속을 설정 탭으로 이동 · prefs 저장 (0.3.10).
97은 문장/그림 더블탭으로 전체 화면 · 다시 더블탭 원복 (0.3.11).
98은 분할 바 드래그 · 기본 자석 · 끝 텐션 스냅 (0.3.12).
99는 모바일 번역 설정 옵트인 · ingest/open `?translate=` (0.3.13).
100은 읽기 프레임 헤더 탭 토글 · 분할 시 양쪽 동기 (0.3.14).
101은 보관 목록 길게 눌러 드래그 순서 변경 (0.3.15).
102는 보관 휴지통 삭제 · GCS·노트·쉐도잉 기록 정리 (0.3.16).
103은 모바일 TTS 목소리·랜덤 난이도 · 읽기·연습 공유 (0.3.17).
104는 설정 초대 코드 칸을 승인·관리자에게 숨김 · Deny 재입력 (0.3.18).
105는 업로드 실패 알림 · 인제스트 폴링 20분 (0.3.19).
106은 품질 단계 Gemini 타임아웃 · GCS +1% 진행률 반영 (0.3.20).
107은 Cloud Run 인스턴스 간 ingest job lease·재시작 (0.3.21).
108은 보관 cache 없이「완료」금지 · 실패 시 blob 유지 (0.3.22).
109는 보관함 인제스트 에러 닫기 · terminal 시 초안 정리 (0.3.23).
110은 ingest checkpoint 봉투 · TTL/버전 폐기 (0.3.24).
111은 ingest `want_chunks` NameError 복구 · open JSON 실패 (0.3.25).
112는 ingest checkpoint payload를 소비해 mid-stage skip (0.3.26).
113은 shadowing chunk build 시간 예산·이어하기로 HTTP 504 회피 (0.3.27).
114는 보관 열기 시 빈 세션 거절 · 로컬 빈 session이면 GCS 재pull (0.3.28).
115는 읽기 AnimatedContainer clipBehavior+decoration 없음 crash → ClipRect (0.3.29).
116는 그림 핀치가 부모 스와이프 드래그에 안 지게 제스처 분리 (0.3.30).
117는 그림 넘기기를 한 손가락 제스처만 허용 (핀치→1× 오인 스와이프 금지) (0.3.31).
118는 그림 핀치 스케일을 증폭해 같은 손가락 이동이 확실히 체감되게 (0.3.32).
119는 shadowing chunks/build raw 500 차단 · pending 이어받기 · 빈 성공 배너 금지 (0.3.33).
120은 쉐도잉 「다시」(말하기만) · 「다시 듣기」(내 녹음) · 횟수 제한 없음 (0.3.34).
121은 보관 열기 시 소유자 GCS를 항상 pull · 실패 시 로컬 폴백 금지 (0.3.35).
122는 보관 목록 드래그 시 Material 흰 섬광 제거 · proxyDecorator (0.3.36).
123은 진행 복원 문장+그림 정밀 · 이상값 fail-closed · 앱 prefs (0.3.37).
124는 빠진 그림 정직한 빈 슬롯 · 앱 Fig.N 점프 칩 (0.3.38).
125 — 캡션 우선 그림 추출 (0.3.39).
126–129 — soft caption · Elsevier join · column clip · lazy figure open (→0.3.45).
130 — 클라우드 오류 로그 · 관리자 배지 · hang/repeat 탐지 (0.3.47).
131 — 캡션 전문 표시 · server normalize ceiling (0.3.47).
135–137 — cover · strip adjacent · caption lumps (→0.3.55).
138 — 로컬 서버 흔적 제거 · Live+폰만 (0.3.56).
139 — Fig. 점프 칩 정식화 · 앱+웹 문장 아래 (0.3.57).
142 — 키보드 문장 노트 제거 · 녹음 연습 유지 (0.3.58).
143 — 스와이프 방향 관례 정정 · 왼쪽=다음 (0.3.59).
144 — 보관 TTL 90일 · ⚠️ 경고 · +90일 연장 · lazy purge (0.3.60).
145 — 보관 재분석 앱 UI · translate 설정 연동 (0.3.61).
146 — 보관 연장 +90일 (0.3.62 · design/144 tweak).
146a — 앱 계정 연결/해제 · Settings (0.3.63).
146c — 카카오 OAuth scheme hyphen fix (0.3.64).
146b — 계정 창고 병합 (후보 · 미구현).
140 — Flutter MVP 백로그 쪼개기 · next=141 노트 (docs).
141 — 모바일 문장 노트 설계 잠금 (구현 전).
160 — 보관 메타 줄 · Title Page 네비 · 연습 GCS/auto-off · 설정 3스위치 · 북마크 배지 (0.3.94).
161 — 설정 APK 다운로드 행 · 북마크 문구 (→0.3.95).
162 — 연습 카메라 미러 · 보관 만료 날짜 · 설정 TTS 여백 (0.3.96).
163 — Figure layout edit v2 · page_preview · commit (0.3.99).
164 — Fig-ref 패널 폴백 (0.3.99).
167 — debone 품질 가드 · chunk split fallback · warnings·ingest_quality 영속 · Body 진단 (→0.3.100).
166 — 모바일 주석 MVP · annotations/sync · 문장 long-press · 4색 하이라이트 (→0.3.100, 167 이후 reanchor).
168 — ingest·open·figures **과잉 계측** · phase machine · T1–T10 불변식 · silent catch 제거 · sweeper (→0.3.112, **버그 수정 전 필수**). 체크리스트: [168-audit-checklist.md](168-audit-checklist.md).
169 — **Agent Evidence Bus** 전역 증거 수집 · 오류 개선 전용 · 관리자/사용자 UI 없음 · `asr/evidence/` + `pull_evidence.py` (168/130과 분리). 체크리스트: [169-audit-checklist.md](169-audit-checklist.md).
172 — access/status 타임아웃 시 sticky unlock · 승인대기 튕김 방지 (0.3.147).
173 — 용량·격리 로드맵: access TTL(173a) → Run bump(173b) → worker(173c). **순서 강제.**
175 — papers GCS orphan 불변식 (0.3.157).
176 — 따라 말하기 10분 집중 시계 · 일일 성공 · tomato UI (0.3.159).
177 — 보관 삭제 인과 증거 densify · timeout honesty (0.3.160).
182 — AI ask + in-sentence partial highlight (→0.3.172).
183 — 첫 Fig/Table 칩 기준 리더 레이아웃 auto · Intro collapse · cite 접기 (0.3.175).
184 — ingest uploads/jobs/payloads TTL 폐기 (0.3.177).
185 — 분석 논문 로컬 SoT · ACK wipe + abandon/bulk/polish (**0.3.181**).
186 — 7일 device-transfer pack (**0.3.180**).

| 255 | [255-architecture-refactoring-roadmap.md](255-architecture-refactoring-roadmap.md) | Architecture refactoring roadmap (0.3.254) |
| 256 | [256-ingest-poll-oversized-causal-evidence.md](256-ingest-poll-oversized-causal-evidence.md) | Poll oversized + translate/practice mismatch causal evidence (0.3.256) |
| 257 | [257-ingest-poll-slim-practice-cap.md](257-ingest-poll-slim-practice-cap.md) | Slim job poll payload · practice cap 2000 · translate hydrate honesty (0.3.257) |
| 263 | [263-si-merge-integrity.md](263-si-merge-integrity.md) | SI bibliography cut + local merge refs/figures (0.3.261) |
| 265 | [265-import-title-pair-green.md](265-import-title-pair-green.md) | Import title/pair/green border (0.3.262) |
| 265c | [265c-cancel-disk-purge.md](265c-cancel-disk-purge.md) | Cancel → disk purge policy B (0.3.264) |
| 266 | [266-progressive-practice-readiness.md](266-progressive-practice-readiness.md) | Progressive practice unlock (0.3.263) |
| 267 | [267-density-rate-bias.md](267-density-rate-bias.md) | Fine difficulty × in-tier rate bias (0.3.263) |
| 271 | [271-find-watch-pick-race.md](271-find-watch-pick-race.md) | Find-watch vs pick race (0.3.264) |
| 272 | [272-copy-partial-second-fail.md](272-copy-partial-second-fail.md) | copy_partial 2nd-fail honesty (0.3.264) |
| 273 | [273-transitional-pair-connector.md](273-transitional-pair-connector.md) | Transitional pair rows (0.3.264) |
| 274 | [274-practice-blank-rest-soft-entry.md](274-practice-blank-rest-soft-entry.md) | Blank rest · soft entry · adapt wire (0.3.266–267) |
| 275 | [275-import-green-set-evidence-honesty.md](275-import-green-set-evidence-honesty.md) | Import green honesty · set ingest evidence (0.3.268) |
| 276 | [276-advisory-title-si-chrome-author.md](276-advisory-title-si-chrome-author.md) | Advisory title SI strip · ACS chrome · author · mate borrow (0.3.269) |
| 277 | [277-advisory-title-wrap-join.md](277-advisory-title-wrap-join.md) | Advisory title font-similarity wrap join + style evidence (0.3.270) |
| 278 | [278-soft-hide-undo-mate.md](278-soft-hide-undo-mate.md) | Soft-hide undo restores expanded mate (0.3.271) |
| 279 | [279-mate-merge-pair-causal-evidence.md](279-mate-merge-pair-causal-evidence.md) | Mate/merge/pairing causal evidence + soft-hide allowlist (0.3.272) |
| 280 | [280-filename-si-role.md](280-filename-si-role.md) | Filename SI hint alone → advisory supplementary (0.3.275) |
| 281 | [281-si-filename-supported-abstract-veto.md](281-si-filename-supported-abstract-veto.md) | No `supported` filename SI; late SI phrase after ABSTRACT → main (0.3.276) |
| 282 | [282-merge-reader-honesty-evidence.md](282-merge-reader-honesty-evidence.md) | Merge/reader honesty evidence + postcheck/notify/mirror (0.3.277) |
| 283 | [283-translate-stage-loop-evidence.md](283-translate-stage-loop-evidence.md) | Translate/ingest stage loop & regress evidence overkill (0.3.278) |
| 284 | [284-ingest-dual-handoff-notify-evidence.md](284-ingest-dual-handoff-notify-evidence.md) | Dual-lease · cache fork · handoff/notify gate densify (0.3.279) |
| 285 | [285-honest-handoff-notify-open.md](285-honest-handoff-notify-open.md) | Honest handoff→notify gate · openByCacheId resolve (0.3.281) |
| 286 | [286-false-worker-lost-live-lease-guard.md](286-false-worker-lost-live-lease-guard.md) | False worker_lost live-lease kill guard + sensors (0.3.282) |
| 287 | [287-deploy-apk-wallclock-guards.md](287-deploy-apk-wallclock-guards.md) | Deploy conflict retry · APK Kotlin incremental pin (ops) |
| 288 | [288-main-si-index-pairing-evidence.md](288-main-si-index-pairing-evidence.md) | Main+SI index/pairing evidence densify (0.3.283) |
| 289 | [289-ship-path-hardening.md](289-ship-path-hardening.md) | Ship path hardening (0.3.284 ops) |
| 290 | [290-ship-orchestrator-pair-finish.md](290-ship-orchestrator-pair-finish.md) | Pair must finish worker · ship orchestrator (0.3.285) |
| 291 | [291-ship-staged-source-bash-apk.md](291-ship-staged-source-bash-apk.md) | Staged upload · bash ship_release · APK fallback (0.3.286) |
| 292 | [292-api-worker-role-gates.md](292-api-worker-role-gates.md) | API/worker role gates (0.3.287) |
| 293 | [293-ship-preflight-checklist.md](293-ship-preflight-checklist.md) | ship_release preflight checklist (0.3.288) |
| 294 | [294-si-extract-diagnosis.md](294-si-extract-diagnosis.md) | SI extract census + split stub sensor (0.3.289) |
| 295 | [295-docx-vml-caption-split.md](295-docx-vml-caption-split.md) | VML figures + caption label stays on the card (0.3.289) |
| 296 | [296-windows-commit-shell.md](296-windows-commit-shell.md) | Windows commit via git_commit.ps1, not bash heredoc (0.3.290) |
| 297 | [297-session-title-from-info-or-head.md](297-session-title-from-info-or-head.md) | Session title from Info.Title or SI head paragraph (0.3.290) |
| 298 | [298-apk-commit-launch.md](298-apk-commit-launch.md) | git_commit.cmd + APK snapshot retry (0.3.291) |
| 299 | [299-flutter-test-launch.md](299-flutter-test-launch.md) | flutter_test.cmd sets ProgramFiles(x86) (0.3.292) |
| 300 | [300-apk-hang-release.md](300-apk-hang-release.md) | stop hung flutter; wait for GradleDaemon (0.3.293) |
| 301 | [301-section-order-probe.md](301-section-order-probe.md) | ASCII section-order probe; content-desc UI (0.3.293) |
| 302 | [302-azure-box-gate.md](302-azure-box-gate.md) | Azure box gate before reading-order edits (0.3.293) |
| 303 | [303-smooth-ship-launch.md](303-smooth-ship-launch.md) | line-buffered ship logs; verify-only after a silent worker exit (0.3.297) |
| 313 | [313-practice-follow-light-launch-dest.md](313-practice-follow-light-launch-dest.md) | 말하는 단어 따라 불 켜기 · 실행 시 열 목적지 (0.3.310) |
| 314 | [314-practice-miss-review.md](314-practice-miss-review.md) | 리플레이 뒤 놓친 내용어 하나씩 복습 (0.3.311) |
| 315 | [315-title-card-skip-evidence.md](315-title-card-skip-evidence.md) | 제목 카드 정렬 생략을 증거로 드러냄 — 관측 전용 (0.3.312) |
| 316 | [316-github-cd-pair.md](316-github-cd-pair.md) | GitHub CD uses pair orchestrator; solo worker CD retired (ops) |
| 317 | [317-azure-layout-failed-copy.md](317-azure-layout-failed-copy.md) | Azure fail-closed user copy + 재분석 (0.3.314) |
| 318 | [318-jsonl-store.md](318-jsonl-store.md) | Shared JSONL append/rotate/GCS for observability buses (ops) |
| 319 | [319-auth-access-routers.md](319-auth-access-routers.md) | Auth/access route tables + deps.py (255 Phase 2 start) |
| 320 | [320-practice-rest-watchdog.md](320-practice-rest-watchdog.md) | Rest-cover watchdog; paint review word before TTS (0.3.315) |
| 321 | [321-extraction-boundary-census.md](321-extraction-boundary-census.md) | 추출 경계 인구조사 — 문장·그림 손실을 셈 (0.3.316) |
| 322 | [322-sentence-order-is-the-paper-order.md](322-sentence-order-is-the-paper-order.md) | 문장 순서 = 논문 순서 · 섹션 순위 정렬 폐기 (0.3.317) |
| 323 | [323-extract-audit-harness.md](323-extract-audit-harness.md) | 논문 1편당 추출 감사 하네스 + 잉크 클리핑 탐침 (ops) |
| 324 | [324-unnumbered-rescued-figures.md](324-unnumbered-rescued-figures.md) | 구조된 그림은 번호를 빌리지 않는다 (0.3.318) |
| 325 | [325-title-sink-and-abstract-heading.md](325-title-sink-and-abstract-heading.md) | title 통이 본문을 삼키던 것·초록 머리글 인식 (0.3.319) |
| 326 | [326-practice-speech-tokens.md](326-practice-speech-tokens.md) | 연습 발화 토큰 결정 — 약어·화합물 이름·정의 살리기 (0.3.320 · speak_norm v7) |
| 327 | [327-docx-table-grid-not-prose.md](327-docx-table-grid-not-prose.md) | Word 표 격자는 문장이 아니다 · 건너뛴 수를 셈 (0.3.322) |
| 328 | [328-variable-exponent-and-spelled-run.md](328-variable-exponent-and-spelled-run.md) | 변수 지수를 인용으로 지우던 것·철자 런이 화학식을 쪼개던 것 (0.3.322) |
| 329 | [329-table-png-row-cap.md](329-table-png-row-cap.md) | 표 그림이 45행에서 끊기던 것 · 넘치면 알림 (0.3.323) |
| 330 | [330-coverage-denominator.md](330-coverage-denominator.md) | 재현율 분모에서 참고문헌 제외 · 분모를 증거로 보고 (0.3.324) |
| 331 | [331-azure-references-in-denominator.md](331-azure-references-in-denominator.md) | Azure가 분리한 참고문헌을 분모까지 배선 (0.3.325) |
| 332 | [332-headingless-reference-list.md](332-headingless-reference-list.md) | 머리글 없는 참고문헌 목록이 연습 문장이 되던 것 (0.3.326) |
| 333 | [333-coverage-denominator-correction.md](333-coverage-denominator-correction.md) | 재현율 분모 교정 · 331 토큰 차집합 철회 · 분모 하한 (0.3.327) |
| 334 | [334-chunk-yield-floor.md](334-chunk-yield-floor.md) | 청크가 산문의 일부만 돌려주면 실패 · 수율 하한 (0.3.328) |
| 335 | [335-references-pin-is-not-evidence.md](335-references-pin-is-not-evidence.md) | `references` 고정은 증거가 아니다 · 본문 삭제 복구 · 신호 밀도 · 10편 32청크 감사 (0.3.328–0.3.330) |
| 336 | [336-delete-only-what-you-can-name.md](336-delete-only-what-you-can-name.md) | 이름 붙일 수 있는 것만 지운다 · chunk_kind 자체 판정·삭제량 경고·죽은 분모 가드·section_flow 인구조사 (0.3.331) |
| 337 | [337-per-job-geometry-and-figure-pairing.md](337-per-job-geometry-and-figure-pairing.md) | 기하는 한 작업 것이다 (동시 ingest 교차 차단) · 그림 캡션·본문 짝짓기 계수 (0.3.332) |
| 338 | [338-panel-pairing-and-page-graphics.md](338-panel-pairing-and-page-graphics.md) | 패널은 자기 캡션 것이다 (중심거리→겹침) · 패널 누적·합집합 렌더 · 반복 로고는 그림이 아니다 (0.3.333) |
| 339 | [339-speech-defects-from-the-linter.md](339-speech-defects-from-the-linter.md) | 린터가 찾은 발화 결함 수정 — 아래첨자 단어·이탤릭 변수·보충 라벨·부등호·단위 (224→83, 0.3.334 · speak_norm v8) |
| 340 | [340-back-matter-is-not-practice.md](340-back-matter-is-not-practice.md) | 저널 부속물은 논문이 아니다 — 라이선스·DOI·마스트헤드를 문장 스트림에서 제외·계수 (0.3.335) |
| 341 | [341-unit-grammar-and-the-ratio-slash.md](341-unit-grammar-and-the-ratio-slash.md) | 단위 런은 문법이다 — 지워지던 양의 지수 복구·`·`는 구분자·기호 사이 슬래시는 비율 (224→45, 0.3.336 · speak_norm v9) |
| 342 | [342-a-code-hyphen-is-not-a-minus.md](342-a-code-hyphen-is-not-a-minus.md) | 시료 코드·과제번호의 하이픈은 마이너스도 범위도 아니다 (린터가 못 본 66문장, 0.3.337 · speak_norm v10) |
| 343 | [343-the-papers-own-compound-names.md](343-the-papers-own-compound-names.md) | 논문 자신의 화합물 이름 — 원소 정산 게이트로 검증 후 사용 (CoFe2O4→cobalt ferrite, BSCF, 0.3.338) |
| 344 | [344-measure-lost-text-not-lost-words.md](344-measure-lost-text-not-lost-words.md) | 잃은 텍스트를 센다 — 단어 목록 자는 문단 손실에 눈이 멀었다 · 10편 전부 실제 문장 손실 (0.3.340) |
| 345 | [345-characters-the-paper-never-printed.md](345-characters-the-paper-never-printed.md) | 논문에 없는 글자가 독자에게 간다 — 같은 PDF가 실행마다 다름(o→2글자 1,483회) · 검출만 · 청크 텍스트 하한은 철회 (0.3.341) |
| 346 | [346-the-service-boxes-the-papers-letters.md](346-the-service-boxes-the-papers-letters.md) | 순서는 Azure 상자, 글자는 논문 자신 — 변질 27.67→0.066 · 전달률 0.956 · 순서 역행 46.8%→23.4% (0.3.342) |
| 347 | [347-the-ruler-was-wrong-more-often-than-the-pipeline.md](347-the-ruler-was-wrong-more-often-than-the-pipeline.md) | 자가 파이프라인보다 더 자주 틀렸다 — 「빠졌다」 33건 중 18건이 오판 · 청크 하한은 근거 소멸 (0.3.343) |
| 348 | [348-the-voice-read-the-escape.md](348-the-voice-read-the-escape.md) | 목소리가 글자 대신 이스케이프를 읽었다 — sanitize가 멱등이 아니어서 한 겹씩 묻힘 · 읽을 때 복구되니 재수집 불필요 (0.3.344) |
| 349 | [349-the-cut-that-split-a-sentence.md](349-the-cut-that-split-a-sentence.md) | 문장을 반으로 가른 절단 — 고정 경로만 5,000자에서 무작정 끊음 · 섹션 내 절단 76번 중 75번이 문장 분할 → 0 (0.3.345) |
| 350 | [350-apparatus-is-not-loss.md](350-apparatus-is-not-loss.md) | 장치성 글은 손실이 아니다 — 저자 약력·소속·총서 인용·보충 파일·축 라벨을 보고에서 제외, 진짜 본문은 그대로 (0.3.346) |
| 351 | [351-order-measured-in-its-own-text.md](351-order-measured-in-its-own-text.md) | 순서는 제 텍스트에서 재야 한다 — 원시 페이지 순서에 대고 재서 44%가 실제 0.9% · 최장 정렬 구간으로 교체 (0.3.347) |
| 352 | [352-keep-the-coordinates-we-were-given.md](352-keep-the-coordinates-we-were-given.md) | 받아둔 좌표를 버리지 않는다 — 상자 첫 문장을 표지로 · 표지 91.6% 회수 · 문장마다 페이지·좌표 (0.3.348) |
| 353 | [353-one-marker-was-one-chance.md](353-one-marker-was-one-chance.md) | 표지 한 개는 기회 한 번 — 둘째·셋째 문장까지 시도 + 한 줄 장치성 신호 · 91.6%→99.2% · 미검출 31→3 (0.3.349) |
| 354 | [354-the-boundary-from-the-other-side.md](354-the-boundary-from-the-other-side.md) | 경계를 반대쪽에서 짚는다 — 앞 상자 닫는 문장으로 보정 · 18건 중 17건 일치 · 문장 16개를 옳은 상자로 (0.3.350) |
| 355 | [355-a-resumed-paper-reported-nothing.md](355-a-resumed-paper-reported-nothing.md) | 재개한 논문은 아무것도 보고하지 않았다 — 품질 보고가 재개 분기 밖으로 · `except: pass`가 측정 불가와 무결함을 같게 보이게 함 (0.3.351) |
| 356 | [356-same-size-is-furniture.md](356-same-size-is-furniture.md) | 저자 얼굴 사진 6장이 그림 6개였다 — 캡션 없는 같은 크기 무리를 제외 · 13→7, 진짜 그림 27개 무변화 (0.3.352) |
| 357 | [357-the-caption-list-is-the-paper.md](357-the-caption-list-is-the-paper.md) | 캡션 목록이 논문이다 — 번호가 1..N이면 캡션 없는 이미지는 넣지 않음 · 번호 없음 15→0, 짝지어진 그림 무변화 (0.3.353) |
| 358 | [358-look-where-the-caption-says.md](358-look-where-the-caption-says.md) | 캡션이 가리키는 쪽을 본다 — 그림은 위·표는 아래 · 몸통만으로 표 1을 만들지 않음 (0.3.354) |
| 359 | [359-the-caption-is-the-column.md](359-the-caption-is-the-column.md) | 캡션의 x축이 곧 단이다 — 겹침 분모를 좁은 상자로(한 줄 캡션이 전폭 표를 되찾음) · 나란한 두 캡션 아래 합쳐진 상자를 단 경계에서 나눔 (0.3.355) |
| 360 | [360-stop-guessing-what-a-picture-is.md](360-stop-guessing-what-a-picture-is.md) | 그림이 무엇인지 추정하지 않는다 — 모양으로 판단하던 검출기 둘(338·356) 삭제 · 캡션이 부르는 종류를 같은 페이지 사방에서 찾는 마지막 단계 · 그림 없는 캡션 64→3 (0.3.356) |
| 361 | [361-the-page-says-which-way-up.md](361-the-page-says-which-way-up.md) | 페이지가 방향을 말한다 — 글줄 진행 벡터로 눕혀진 쪽 시계방향 교정(`/Rotate`는 0) · 논문이 `(Continued)`라 쓴 표를 한 칸에 이어붙여 6페이지 전부 렌더 · 화소 예산은 낮은 배율로 (0.3.357) |
| 362 | [362-two-label-styles.md](362-two-label-styles.md) | 라벨 두 표기법 · Scheme은 Figure가 아니다 — `Supplementary Fig. 1`도 `Figure S1`과 같은 칸으로 읽음(Nature 보충 52칸이 전부 빔) · 본문의 `Supplementary Fig. 13`이 만들던 허깨비 본문 칸 13개 제거 · `Scheme N`에 독립 칸 · 감사 도구가 `role`을 넘기지 않아 보충 13편을 본 논문으로 재던 것 수정 · 빈 칸 56→0 (0.3.358) |
| 363 | [363-cover-above-title.md](363-cover-above-title.md) | 표지는 제목 위에 있다 — SI는 제목보다 위의 표지 문구이거나 파일 이름의 SI 토큰. 본문에서 supplementary를 찾는 규칙은 폐기 (0.3.359) |
| 371 | [371-sound-reference.md](371-sound-reference.md) | 목소리를 SSML 표식으로 단어마다 잘라 기준 소리를 우리가 만들어 저장 · 경계는 표식만 정한다(소리로 경계를 정하지 않는다) · 최솟값이 이웃 오독을 잡는 것 증명, 통과선은 전사 라벨에 맞추지 않는다 |
| 372 | [372-mirror-nomedia.md](372-mirror-nomedia.md) | 반사 그림이 갤러리에 보이는 것을 `.nomedia` 표시로 막는다 · 공용 폴더는 design/262가 재설치를 버터기 위해 선택한 것이라 오혈 아니다 · MediaStore 행을 지우면 파일이 지워진다 |
| 373 | [373-one-reader-only.md](373-one-reader-only.md) | 기준 소리가 옛 eSpeak 읽기면 어떻게 읽어도 전부 틀린다 · 소리가 **있는지**가 아니라 **누가 읽었는지**로 재요청한다 · 판독기에 `nothing_passed`·`stale_ref_kept` 추가 (0.3.414) |
| 374 | [374-the-server-says-when-to-ask-again.md](374-the-server-says-when-to-ask-again.md) | 기준 제작을 기다리는 동안 다시 물을지는 `sound_ref_code` 가 정한다 · design/371 의 「실행당 한 번」은 design/373 이 옛 행을 버리는 데 그 한 번을 써서 뒤 문장이 전부 채점 안 됐다 (0.3.415) |
| 375 | [375-the-first-forty-words.md](375-the-first-forty-words.md) | 시작선을 계정선과 같은 공식으로 뽑는다 (모수 평균 0.747 − 0.75×0.230 = 0.57) · 고정 0.72 는 제대로 읽은 단어의 38%를 떨어뜨렸다 · 복습도 같은 선 · 소리 단위는 바꾸지 않는다(재보니 손해) (0.3.415) |
| 376 | [376-the-drill-is-a-choice.md](376-the-drill-is-a-choice.md) | 틀린 단어 다시 읽기를 설정에서 끈다 · 끄기는 채점 뒤에 읽히므로 점수·등급은 그대로 · `asr.practice.miss_review`, 기본 켜짐 · 앱으로 돌아올 때 다시 읽는다 (0.3.416) |
| 377 | [377-how-close-was-it.md](377-how-close-was-it.md) | `slot_scores` — 칸마다 겹침을 100분율로 적는다 (아깝게 떨어진 것과 한참 모자란 것이 같은 `0` 이었다) · 판독기가 `line_inside_spread` 를 올린다 · 반만 읽은 문장은 앞 0.641 / 뒤 0.374, 선 0.603 — 턱걸이였다 · `electrochemical` 은 0.003 차로 떨어졌다 (0.3.417) |
| 378 | [378-warm-the-paper-not-the-reader.md](378-warm-the-paper-not-the-reader.md) | 기준 소리를 논문 분석할 때 미리 짓는다 (읽는 사람은 최대 한 개 뒤에 선다, 논문 뒤가 아니다) |
| 379 | [379-the-ceiling-was-my-ruler.md](379-the-ceiling-was-my-ruler.md) | design/377 의 「채점 제한」은 측정 오류였다 (기준만 자르고 낭독은 안 자름) · 천장은 1.000, 다른 원어민 낭독은 0.92–0.97 · 통과 못 하는 단어는 없다 |
| 380 | [380-the-model-says-when-it-is-unsure.md](380-the-model-says-when-it-is-unsure.md) | 낭독 둘이 소리를 다르게 보는 자리는 모델이 헷갈리는 자리다 (같게 본 자리 0.90 vs 다르게 본 자리 0.43, 0.70 넘는 불일치 0/16) · phone_frames 가 확률을 버려서 0.35 찍은 소리가 0.97 소리와 같은 무게다 |
| 388 | [388-two-spreads-overlap.md](388-two-spreads-overlap.md) | 1단계는 원어민 기호 중 (20+난이도)% 이상인 것을 사용자도 그만큼 냈는지, 없거나 못 넘기면 2단계로 · 2단계는 공백 뺀 두 분포의 겹침 대 계정 선 · 공백뿐인 소리는 겹침 0 · 선은 소리마다의 겹침으로 배운다, 시작선 0.403 → 바닥 0.45 · 난이도 막대는 정확히 (20+n)% (0.3.428) |
| 389 | [389-chunk-borrows-the-sentence.md](389-chunk-borrows-the-sentence.md) | 미리 짓기는 문장 전체만 지었고 연습은 문장 앞부분 덩어리를 읽어서 덩어리마다 그 자리에서 지었다 · 덩어리는 문장의 기준 소리를 잘라 쓴다, 없으면 문장을 짓는다 · 실측 겹침 0.977, 끝 단어 0.964 (0.3.429) |
| 390 | [390-review-word-read-alone.md](390-review-word-read-alone.md) | 틀린 단어 다시 읽기는 단어 혼자 읽은 소리를 들려주면서 문장 안 소리로 채점했다 (onto: 들려준 ɑː n t uː, 정답 ʌ n d ə) · 다시 읽기의 정답을 단어 혼자 읽은 기준으로 · 기록에 소리별 점수, slot_each·slot_top 400자 잘림 2000자로 (0.3.430) |
| 391 | [391-speak-guide-silent-on-earphones.md](391-speak-guide-silent-on-earphones.md) | 말하기 단계 원어민 소리는 이어폰을 껴도 0 (폰 스피커와 같게) · 소리는 꺼진 채로 재생되어 따라가기 불빛은 그대로 (0.3.431) |
| 392 | [392-spoken-word-nobody-printed.md](392-spoken-word-nobody-printed.md) | `Pt/CNT` 를 "platinum on C N T" 로 읽어 끼어든 "on" 때문에 뒤 단어 발음기호가 한 칸씩 밀림 · 맞지 않는 단어는 두 단어 앞까지 찾기, `<sub>` 같은 태그 이름은 단어 아님 · 폰 캐시 키 `a392` · 끝까지 맞는 줄 1239→1846/2157 (0.3.432) |
| 393 | [393-weakest-sound-ladder.md](393-weakest-sound-ladder.md) | 틀린 단어 연습: 파란색은 가장 낮은 탈락 기호 하나 · 단어 1번 틀리면 바로 발음 연습, 통과할 때까지 가장 낮은 기호로 반복, 통과하면 단어로 · 단어당 총 7번 (0.3.432) |
| 394 | [394-follow-the-line.md](394-follow-the-line.md) | 연습 문장 스크롤: 시간 비례 대신 지금 읽는 줄 따라가기 (줄이 바뀔 때 위에서 1/3 자리로) · 손가락으로 끌면 그 단계 동안 멈춤, 다음 단계는 처음부터 · 길이 이벤트가 늦으면 직접 물어봄, `follow_clock` 로그 (0.3.433) |
| 395 | [395-scale-api-to-zero.md](395-scale-api-to-zero.md) | 서버 비용: API 최소 대수 1→0 (30일 중 요청 있는 시간 340/720) · 메모리 8→6Gi (최대 5.0Gi) · 발음 모델은 서버가 켜질 때 미리 불러옴 (`boot_warm`, 21초) (0.3.434) · GitHub CD 설정의 `INLINE=0` 을 로컬과 같은 1로 (0.3.435) |
| 396 | [396-nothing-wakes-the-server.md](396-nothing-wakes-the-server.md) | 사람이 안 쓸 때 서버 깨우지 않기: 앱이 화면 밖이면 분석 상태 확인은 1분에 한 번, 30분 뒤엔 멈춤 · 화면 갱신용 반복과 로그 전송도 쉼 · `robots.txt` 전부 거부 · 새 채팅 버전 확인은 Cloud Run 설정에서 읽음 (0.3.436) |
| 397 | [397-paired-si-survives-the-sweep.md](397-paired-si-survives-the-sweep.md) | 메인 밑에 접힌 보충자료를 잔여물 청소가 지우던 문제 · Wiley 인용 `[ 5f, 7 ]` `[1a,e]` 를 인용으로 읽기, `[001]` 은 인용 아님 · 다른 서버가 이미 끝낸 작업을 worker_lost 로 표시하지 않기 (0.3.437) |
| 398 | [398-acknowledgements-and-headingless-body.md](398-acknowledgements-and-headingless-body.md) | 원문에 Acknowledgements 제목이 있을 때만 감사의 글 문장을 빼기 (12문장·10% 이하) · 본문 소제목이 하나도 없는 논문(Communication)은 `Body ⚠` 를 띄우지 않기 — Azure `sectionHeading` 로 셈 (0.3.438) |
| 399 | [399-chrome-inside-long-lines.md](399-chrome-inside-long-lines.md) | PyMuPDF 긴 줄 안의 바닥글 문구가 쪽 전체를 분모에서 지우던 문제 — 300자 넘는 줄은 그 문장만 지움 · 원문 쪽 검사에서 그림 설명 제외 · 원문 쪽 빠진 조각 검사 `source_text_coverage_low` (0.3.439) |
| 400 | [400-archive-needs-same-build.md](400-archive-needs-same-build.md) | 보관본은 그 분석을 만든 앱 버전에서만 다시 쓰기 (`analyzed_build`) · 0.3.51 무렵부터 멈춰 있던 `rich-v24` 를 `rich-v25` 로, 테스트는 정확한 문자열 대신 "v24 이상" (0.3.440) |
| 401 | [401-scan-keeps-read-titles.md](401-scan-keeps-read-titles.md) | 같은 폴더를 다시 훑어도 이번 실행에서 읽은 제목·읽는 중인 제목은 그대로 둔다 (SI 찾아보기 뒤 4초 감시가 제목을 매번 지우고 추출을 취소하던 문제) · 디스크 저장은 여전히 없음 (0.3.441) |
| 402 | [402-click-jobs.md](402-click-jobs.md) | 오래 걸리는 작업(테스트 전체·배포+폰 설치)은 click 폴더의 .bat 를 더블클릭해 PC에서 돌리고, 에이전트는 click/out 결과 파일만 읽는다 · 주식 click 폴더와 분리 |
| 403 | [403-web-build-step-1.md](403-web-build-step-1.md) | 웹 버전 1단계: 폰 앱을 웹으로 빌드하고 오류 없이 로그인 화면까지 열기 (`mobile/web/` 추가, 로그아웃 정리의 path_provider 두 곳·딥링크 채널을 웹에서만 건너뜀) · `scripts/flutter_any.cmd`, `scripts/web_probe.py`, `click/03_web_build.bat` (0.3.442) |
| 404 | [404-click-memory-light.md](404-click-memory-light.md) | 클릭 작업 메모리 신호등: 단계마다 필요한 메모리가 빌 때까지 기다리고, 실제로 쓴 양을 기록해 다음 필요량으로 쓴다. Flutter 테스트 동시 개수와 Gradle 최대 메모리는 남은 메모리에 맞춘다 |
| 405 | [405-web-app-hosting-and-login.md](405-web-app-hosting-and-login.md) | 웹 버전 2단계: 서버가 `/app/` 에서 웹 화면을 내보내고, 웹에서 이메일 링크로 로그인한다 (`/app` 공개, `land=app` 링크, 웹은 페이지 주소로 API 호출·Cookie 헤더 안 씀) · `scripts/build_web_app.py`, `web_probe.py --app`, 02 는 웹 버전이 다르면 배포 거부 (0.3.443) |
| 406 | [406-click-pause-resume.md](406-click-pause-resume.md) | 클릭 작업 신호등을 단계 도중에도 본다: 주식 작업 중 메모리가 바닥나면 그 단계를 멈추고, 다시 비면 이어서 한다 (몇 번이든). 창이 메모리 부족으로 꺼지면 15초 뒤 처음부터 다시 시작 (배포 단계부터는 안 함) |
| 407 | [407-web-oauth-same-tab.md](407-web-oauth-same-tab.md) | 웹 앱 Google·카카오 로그인: 같은 탭으로 로그인 페이지에 갔다가 `/app/` 으로 돌아온다 (`land=app`, 쿠키 세션). 폰은 그대로. 03 이 빌드 전에 `web_*_test.dart` 를 돌린다 (0.3.444) |
| 408 | [408-web-no-local-disk.md](408-web-no-local-disk.md) | 웹 보관함이 로컬 디스크에 아무것도 남기지 않는다. 웹에는 앱 폴더가 없어 path_provider 가 MissingPluginException 을 던졌다. `localDiskAvailable` 스위치를 폴더를 묻는 모든 곳 앞에 두고, 웹에서는 목록과 열기를 서버에서 받는다 (0.3.445) |
| 409 | [409-browser-paper-store.md](409-browser-paper-store.md) | 웹이 논문을 브라우저 저장소(IndexedDB)에 둔다. 논문 저장소는 `disk_fs` 를 거쳐 읽고 쓰고, 웹은 받기(handoff) 사본만 받고 ACK 하지 않는다. 폰이 여전히 주인이다. 동기화 계획: 1 브라우저 저장, 2 QR 직접 연결, 3 USB (0.3.445) |
| 410 | [410-near-sync.md](410-near-sync.md) | 폰과 웹이 논문과 읽던 위치를 직접 주고받는다 (WebRTC). 서버는 연결 쪽지 두 개만 3분 보관하고, 같은 계정이라 QR 없이 폰이 열린 연결을 찾는다. 없는 것만 받고 아무것도 지우지 않으며, 읽던 위치는 더 최근 것이 이긴다. 10초 안에 직접 연결이 안 되면(와이파이 없는 회사) 같은 내용을 서버 경유로 옮기고, 읽힌 묶음은 바로 지운다 (0.3.446). 쉐도잉 녹음·테이크·나눔 계획도 웹 브라우저 저장소에 두고 상대에게 없는 것만 합친다. 속도 원인을 가릴 시간·경로 기록 추가 (0.3.447) |
| 411 | [411-web-reading-and-live-spots.md](411-web-reading-and-live-spots.md) | 웹 읽기 화면을 워드 몰입형 리더처럼 바꾼다. 넓은 모니터에서 글자를 크게, 줄을 가운데 폭에 모은다(설정에서 크기·폭 선택). ←/→ 문장, Shift+←/→ 그림. 넘길 때마다 이 기기에 먼저 저장한다. 읽던 위치(논문 번호와 문장·그림 숫자만)를 서버를 거쳐 3초마다 맞추고, 같은 논문을 연 다른 기기는 바로 따라간다 (0.3.449) |
| 412 | [412-practice-rung-history.md](412-practice-rung-history.md) | 연습 난이도가 바뀔 때마다 이유·평균·기준을 한 줄씩 남기고 서버에 보관한다 (연습 캘린더 「난이도 기록 보기」, `scripts/skill_history.py`). 서버가 표본 고정·돌아갈 난이도·계정 통과선을 버려서, 꺼진 발음 표본의 난이도가 계정 난이도로 남고 통과선이 매번 처음부터 시작하던 버그를 고친다. 한 번 13/50 으로 되돌린다. 틀린 단어 연습 3번, 난이도 기준 75%/85% (0.3.450) |
| 413 | [413-a-failed-list-keeps-everything.md](413-a-failed-list-keeps-everything.md) | 논문 목록을 서버에서 못 받았을 때(느림·오류) 빈 목록을 기준으로 정리 단계가 돌아 웹에 저장된 논문을 전부 지웠다. 목록을 받았을 때만 정리하고, 이 기기 색인에 내용까지 있는 논문은 정리 대상이 아니다. 폰도 같은 위험이 있었다 (0.3.451) |
| 414 | [414-web-reading-look.md](414-web-reading-look.md) | 웹 읽기 화면을 요즘 읽기 앱처럼: 문장을 화면 가운데(조금 위)에 두고, 배경(앱 그대로·어두운 회색·종이색·흰색), 글자 간격 넓게, 책 글꼴(Source Serif 4)을 고른다. 마우스가 3초 멈추면 버튼과 포인터가 사라지고, 같은 장의 앞뒤 문장을 옅게 보여 준다. 브라우저 뒤로 가기는 이미 폰과 같게 동작함을 확인 (0.3.452) |
| 415 | [415-figure-window.md](415-figure-window.md) | 모니터 두 대: 문장 창 제목줄의 「그림 창 따로 열기」로 그림만 보이는 창을 따로 띄운다. 두 창은 같은 브라우저 안에서 BroadcastChannel 로 바로 이어져, 문장 창에서 넘기면 그림 창이 따라오고 반대도 같다. 그림 창이 열려 있는 동안 문장 창은 문장만 보인다 (0.3.452) |
| 416 | [416-web-paper-folder.md](416-web-paper-folder.md) | 웹에서도 「논문 폴더 연결」이 된다. 크롬의 폴더 열기로 PC 폴더의 PDF·Word 목록을 보고, 「이미 보관」 초록 테두리와 대기열 추가는 폰과 같다. 폴더는 다시 열어도 기억하고, 브라우저가 다시 물으면 「다시 연결」 한 번이면 된다. 추정 제목 미리보기와 삭제는 웹에 없다 (0.3.452) |
| 417 | [417-resume-label-from-other-device.md](417-resume-label-from-other-device.md) | 다른 기기에서 읽은 자리가 아직 이 기기에서 열지 않은 논문의 「이어 읽기」 장 이름에도 바로 보인다. 자리는 숫자만 오므로 이름은 이 기기에 저장된 논문에서 만든다 (0.3.452) |
| 418 | [418-web-practice.md](418-web-practice.md) | 웹에서도 연습 모드가 된다. 브라우저 마이크로 녹음해 폰과 같은 채점·저장·내 녹음 듣기로 간다. 연습 화면이 열려 있는 동안 마이크를 열어 둔다. 다른 창을 눌러도 연습은 멈추지 않고, 탭을 가리면 멈춘다 (0.3.453) |
| 419 | [419-ask-ai-in-the-address.md](419-ask-ai-in-the-address.md) | 「AI로 묻기」가 붙여넣기 없이 바로 답을 연다. 문장과 질문을 Google AI 모드 주소에 담아 열고, 너무 길면 예전처럼 복사한다. 메뉴에서 질문을 직접 쳐도 되고, 웹에서는 읽다가 글자나 Enter를 누르면 질문 칸이 뜬다 (0.3.453) |
| 420 | [420-figure-window-on-its-own.md](420-figure-window-on-its-own.md) | 「그림 창 자동으로 열기」를 켜면 논문을 열 때 그림 창이 다른 모니터에 뜬다. 팝업이 막히면 화면을 한 번 누를 때 열린다. 웹은 「테마」와 「배경」을 「화면 색」 하나로 합쳐 앱 전체에 칠한다 (0.3.454) |
| 421 | [421-back-button-and-figure-window-default.md](421-back-button-and-figure-window-default.md) | 웹 읽기 화면 제목 왼쪽에 서재로 가는 버튼(Esc 도 같음). 설치한 웹 앱은 브라우저 뒤로 버튼이 없기 때문. 「그림 창 자동으로 열기」는 처음부터 켜짐 (0.3.455) |
| 422 | [422-full-screen.md](422-full-screen.md) | 웹 「전체 화면으로 보기」: 제목 줄과 작업 표시줄을 숨긴다. 켜 두면 창마다 처음 누를 때 전체 화면, 그림 창이 먼저 열린 뒤. 제목 옆 전체 화면 버튼. 전체 화면을 푸는 Esc 는 서재로 가지 않는다 (0.3.455) |
| 423 | [423-cursor-and-figure-window-close.md](423-cursor-and-figure-window-close.md) | 3초 뒤 숨기기가 클릭할 수 있는 곳 위에서도 마우스를 숨긴다. 문장 창을 닫으면 그림 창도 닫힌다 (0.3.455) |
| 424 | [424-figure-window-from-the-start.md](424-figure-window-from-the-start.md) | 그림 창이 자동으로 열리게 되어 있으면 문장 창은 처음부터 문장만 보인다. 그림 창은 다른 모니터를 꽉 채운다. 창 관리 허락은 첫 클릭에 묻는다 (0.3.456) |
| 425 | [425-full-screen-both-windows.md](425-full-screen-both-windows.md) | 한 창을 전체 화면으로 하면 다른 창도 같이 (클릭 권한 넘기기). 안 되는 브라우저는 그 창을 한 번 누를 때. 풀 때도 같이 풀린다 (0.3.456) |
| 426 | [426-figure-blink-and-pair-hello.md](426-figure-blink-and-pair-hello.md) | 다른 것이 로딩될 때 그림이 깜빡이던 것: 같은 그림은 같은 바이트를 다시 쓴다. 그림 창이 문장 창에 인사해서 문장 창 → 그림 창 전체 화면도 따라간다 (0.3.457) |
| 427 | [427-one-click-one-window.md](427-one-click-one-window.md) | 크롬에서 재 보니 클릭 한 번은 창 하나만 전체 화면으로 만든다. 다른 창은 안내를 띄우고 아무 데나 한 번 누르면 전체 화면 (그 클릭은 앱에 안 감). 풀기는 바로 같이 (0.3.458) |
| 517 | [517-archive-reuse-by-analysis-code.md](517-archive-reuse-by-analysis-code.md) | 보관본은 앱 버전 대신 분석 코드의 지문이 같을 때 다시 쓰기: 프롬프트·연습만 바꾼 배포가 모든 논문을 다시 분석(Azure 쪽수 요금)하던 것. 분석 파일을 고치면 지문이 바뀌어 design/400 의 목적은 그대로 |
| 515 | [515-ai-prompts-sync-and-drop-highlights.md](515-ai-prompts-sync-and-drop-highlights.md) | AI 프롬프트 목록과 핀 고정 상태를 PC·모바일 계정에 공유. 문장 하이라이트 UI·동기화·전송 묶음 공유 제거 (0.3.523) |
| 514 | [514-ai-ask-pinned-prompt.md](514-ai-ask-pinned-prompt.md) | AI 묻기 프롬프트 핀 고정: 원문 1줄 인용, 입력칸 위 핀 박스, 음성 듣기 화면 배너. 비우고 보내면 질문, 말을 붙이면 프롬프트+내 말로 전송 (0.3.522) |
| 513 | [513-click-speed-new-pc.md](513-click-speed-new-pc.md) | 01 의 Python 테스트를 코어 수만큼 나눠 돌린다 (28분 → 4분). 앱 빌드가 끝 줄 뒤 멈추면 02 가 60초 뒤 끊고 설치로 넘어간다 |
| 512 | [512-housekeeping-on-short-instances.md](512-housekeeping-on-short-instances.md) | 정리 작업(분석 임시 파일·로그·TTS 캐시)이 서버가 켜지고 2분 뒤 처음 돈다. 1~6시간을 먼저 자서 15분 만에 꺼지는 서버에서 한 번도 안 돌았다. 14일 넘게 멈춘 분석은 원본째 지운다 (0.3.521) |
| 511 | [511-spot-idle-and-single-api.md](511-spot-idle-and-single-api.md) | 5분 동안 손대지 않으면 읽기 위치 묻기를 멈춘다. 3초마다 물어서 서버가 하루 종일 켜져 있었다. API 서버는 최대 1대 (0.3.520) |
| 510 | [510-azure-single-analyze.md](510-azure-single-analyze.md) | Azure 레이아웃 분석을 논문마다 한 번만: 읽기 순서와 그림 찾기가 같은 결과를 쓴다. 쪽수 요금이 절반 (0.3.519) |
| 509 | [509-practice-sync-across-devices.md](509-practice-sync-across-devices.md) | 폰·웹 연습 기록 동기화: 같은 날 블록은 기기별로 더하고, 논문별 연습 위치도 따라간다 (0.3.519) |
| 508 | [508-sound-warm-window.md](508-sound-warm-window.md) | 발음 기준 소리는 논문 전체 대신 연습 중인 문장 앞 5개만 미리 만든다. TTS 호출의 91%였다 (0.3.518) |
| 507 | [507-cloud-cost-trim.md](507-cloud-cost-trim.md) | 클라우드 비용: API·워커 최대 2대, 읽어주기 음성 60일 보관 (0.3.518) |
| 506 | [506-practice-calendar-minutes.md](506-practice-calendar-minutes.md) | 연습 캘린더: 읽은 문장 수 대신 고른 날의 연습 시간(분), 날짜를 누르면 그날로 바뀐다 (0.3.518) |
| 505 | [505-practice-block-one-minute.md](505-practice-block-one-minute.md) | 연습 모드 한 블록 3분 → 1분 (0.3.517) |
| 504 | [504-cable-sync-no-phone-note.md](504-cable-sync-no-phone-note.md) | 휴대폰 없이 뜨던 자동 맞추기 실패 알림: PC에서 돈 앱 시험이 휴대폰 행세, 케이블(adb) 없으면 조용히 멈춤, 웹 창 여러 개면 하나만 맞추기 (0.3.516) |
| 503 | [503-auto-read-settings-tidy.md](503-auto-read-settings-tidy.md) | 문장 넘기면 0.7초 뒤 자동으로 읽기, TTS 버튼·버튼 숨기기 스위치 삭제, 설정 묶음 정리 (0.3.515) |
| 502 | [502-esc-closes-ask-first.md](502-esc-closes-ask-first.md) | 웹 전체 화면에서 Esc 는 AI에게 묻기 창부터 닫고, 문장 시작 표시 절반 밝기 (0.3.514) |
| 501 | [501-mic-trouble.md](501-mic-trouble.md) | 마이크가 안 열린 까닭(막힘·없음·사용 중)을 나눠 안내 (0.3.513) |
| 500 | [500-live-caption.md](500-live-caption.md) | 말로 묻는 동안 브라우저 무료 음성 인식으로 흐린 자막, 끝나면 정확한 글자로 (0.3.513) |
| 499 | [499-space-voice-ask.md](499-space-voice-ask.md) | 웹: 스페이스 바를 누르면 곧바로 말로 AI에게 묻기, 듣기 화면도 스페이스로 끝 (0.3.512) |
| 498 | [498-ai-ask-voice-and-card.md](498-ai-ask-voice-and-card.md) | AI 묻기: 말로 한 질문 앞 "틀릴 수 있어요" 줄 빼기, 문장 카드 어디서나 길게 누르기, 마이크·보내기 단추 키우기 (0.3.510) |
| 497 | [497-store-helper.md](497-store-helper.md) | 도우미를 Microsoft Store 포장(MSIX)으로: 자기 설치·자동 실행 등록 없음, 작은 창, adb는 누를 때만, 개인정보 처리방침 페이지 (0.3.510) |
| 496 | [496-cable-auto-sync.md](496-cable-auto-sync.md) | 도우미가 있으면 선을 꽂을 때 웹과 휴대폰이 알아서 동기화, 설치 안내 ②를 크롬 차단 화면에 맞춤 (0.3.509) |
| 495 | [495-helper-kit.md](495-helper-kit.md) | 논문 전송 도우미: 파이썬 없이 두 번 눌러 설치, 웹 논문을 PC 폴더에 한 벌 더 보관하고 되살리기, 설정에만 조용히 두는 안내 (0.3.508) |
| 494 | [494-unclaimed-server-papers.md](494-unclaimed-server-papers.md) | 휴대폰이 받아 가지 않은 서버 논문은 30일 뒤 사용자마다 지운다. 앱의 만기 표시와 연장을 없앤다 (0.3.507) |
| 493 | [493-server-upload-queue.md](493-server-upload-queue.md) | 업로드 대기열을 서버가 들고, 앱을 닫아도 한 건씩 순서대로 분석한다. 앱은 뒤의 파일을 미리 보낸다 (0.3.506) |
| 492 | [492-attach-documents-behind-a-paper.md](492-attach-documents-behind-a-paper.md) | 논문 뒤에 보충·심사 기록·다른 문서를 여러 개 붙인다. 파일 이름 번호로 짝을 찾고, 합칠 카드를 미리 밝혀 보여 준다 (0.3.505) |
| 491 | [491-library-usable-during-analysis.md](491-library-usable-during-analysis.md) | 분석 중에도 다른 카드는 열기·길게 누르기 메뉴를 쓸 수 있다. 분석 중인 카드만 막고, 읽는 중이면 끝난 문서를 자동으로 열지 않는다 (0.3.504) |
| 490 | [490-title-and-kind-by-the-reader.md](490-title-and-kind-by-the-reader.md) | 카드를 길게 눌러 제목 고치기(글자 또는 말로)와 종류 바꾸기. 원래 제목은 그대로 두고 계정별 표시 이름표로 저장해 기기끼리 맞춘다 (0.3.503) |
| 489 | [489-document-kind.md](489-document-kind.md) | 올린 문서를 논문·심사 기록·일반 글로 나눈다. 심사 기록은 ESM 파일 이름이어도 보충 자료가 아니고, 논문 표시가 하나도 없으면 일반 글. 카드에 표시하고 보충 짝짓기에서 뺀다 (0.3.502) |
| 488 | [488-title-pick-for-any-document.md](488-title-pick-for-any-document.md) | 워드·파워포인트가 넣은 제목과 파일 이름을 버리고, 한글 제목을 잡동사니로 보지 않고, 가장 큰 글씨는 본문보다 1.15배 클 때만 제목으로 쓴다 (0.3.501) |
| 487 | [487-ingest-hang-asks-server.md](487-ingest-hang-asks-server.md) | 숨은 탭에서 앱이 서버는 멀쩡한 분석을 포기하던 문제. 화면 밖에서는 포기하지 않고, 화면에서는 포기 전에 서버에 묻는다. 화면 숨김과 대기열 건너뜀 이유를 기록 (0.3.500) |
| 486 | [486-short-title-saved-by-file.md](486-short-title-saved-by-file.md) | 24글자보다 짧은 제목도 보관함에 넣는다. 짧은 제목은 같은 문서인지 파일 내용(SHA-256)으로 가리고, 짝 찾기·제목 삭제에 쓰지 않는다 (0.3.499) |
| 485 | [485-header-fold-half-line.md](485-header-fold-half-line.md) | 폰에서 헤더를 숨기면 문장은 1.5줄 대신 반 줄만 올라감, 헤더 높이는 누를 때 잼 (0.3.498) |
| 484 | [484-phone-start-near-top.md](484-phone-start-near-top.md) | 폰 첫 줄은 어느 화면에서나 칸 맨 위 바로 아래(섹션 이름 한 줄만큼)에서 시작 (0.3.497) |
| 483 | [483-start-mark-web-only.md](483-start-mark-web-only.md) | 시작 표시는 웹에만(폰은 손으로 넘김), 밝아짐 55%→30% (0.3.496) |
| 482 | [482-start-mark-fades-away.md](482-start-mark-fades-away.md) | 첫 줄 시작 표시가 한 번 밝아진 뒤 머물지 않고 3초에 걸쳐 사라짐 (0.3.495) |
| 481 | [481-display-equations-as-pictures.md](481-display-equations-as-pictures.md) | 따로 선 수식을 PDF 그림으로 잘라 앞 문장 아래에 보여 줌, 테마 색으로 물들임, 읽어 주기·번역은 그대로 (0.3.494) |
| 480 | [480-still-sentence-fixed-start.md](480-still-sentence-fixed-start.md) | 문장 넘김에 움직임 없음(흐렸다 바꾸기), 첫 줄은 늘 같은 높이·같은 왼쪽 끝, 첫 줄 왼쪽 옅은 시작 표시 (0.3.494) |
| 479 | [479-settings-switch-shows-at-once.md](479-settings-switch-shows-at-once.md) | 끊어 보기 스위치와 글꼴 고르기가 누르자마자 바뀌어 보이게 (0.3.493) |
| 478 | [478-faint-crossfade-no-blink.md](478-faint-crossfade-no-blink.md) | 문장 넘김 깜빡임 없애기: 두 문장이 옅게 겹치며 바뀌고 글자 밝기가 60% 아래로 안 떨어짐, 0.3초 (0.3.492) |
| 477 | [477-calmer-sentence-step.md](477-calmer-sentence-step.md) | 문장 넘김 0.26초 → 0.35초, 거리는 그대로 (0.3.491) |
| 476 | [476-gentle-sentence-step.md](476-gentle-sentence-step.md) | 문장 넘김을 짧고 차분하게: 새 문장은 40px 아래에서, 이전 문장이 먼저 사라진 뒤 나타남 (0.3.490) |
| 475 | [475-voice-ask-one-theme-slide-length.md](475-voice-ask-one-theme-slide-length.md) | 말로 AI에게 묻기(전체 화면 일렁임, 누르면 끝, Gemini 받아쓰기, 칸에 넣고 보냄), 테마 하나(시스템/밝음/어두움/종이), 애니메이션 꺼짐에서도 미끄러짐 (0.3.489) |
| 474 | [474-sentence-slide-scroll-feel.md](474-sentence-slide-scroll-feel.md) | 휠·화살표로 넘길 때 이전 문장은 위로 빠지고 새 문장은 아래에서 올라오게, 첫 장면을 그린 뒤 0.28초 (0.3.488) |
| 473 | [473-near-sync-library-order.md](473-near-sync-library-order.md) | 동기화할 때 보관함 순서도 맞춤: 더 나중에 끌어서 바꾼 쪽 순서를 따르고, 한쪽에만 있는 논문은 원래 이웃 뒤에 (0.3.487) |
| 472 | [472-web-hangul-font-slide-thin-box.md](472-web-hangul-font-slide-thin-box.md) | 웹 한글이 ⊠로 깨지던 것: 한글 글꼴을 앱에 넣음, 애니메이션 꺼진 PC에서도 문장이 미끄러짐, 웹 질문 칸은 예전처럼 얇게 두 줄까지 (0.3.486) |
| 471 | [471-wheel-turn-slide-ai-ask-box.md](471-wheel-turn-slide-ai-ask-box.md) | 마우스 휠로 이전·다음 문장과 그림 넘기기(그림 확대는 Ctrl+휠), 휠·화살표로 넘길 때 세로로 부드럽게, AI로 묻기 칸을 창 맨 위로 크게 (0.3.485) |
| 470 | [470-headings-backfill-mouse-wheel.md](470-headings-backfill-mouse-wheel.md) | 옛 앱이 저장한 기기 사본엔 소제목 목록이 없어 안 보임: 서버에서 소제목만 한 번 받아 채움 · 이동 창을 마우스 끌기로도 돌림 (0.3.484) |
| 469 | [469-paper-headings.md](469-paper-headings.md) | 논문 소제목을 논문마다 목록 하나(`headings` [{text, from}])로 저장: 문장으로 이동·구분선에 실제 소제목, 이동 창은 읽는 순서대로 묶음, 책갈피 키 그대로 (0.3.483) |
| 468 | [468-merge-finds-gcs-papers.md](468-merge-finds-gcs-papers.md) | 서버 합치기가 인스턴스 로컬 index만 읽어 새 인스턴스에서 404: GCS index도 보고 두 논문을 내려받은 뒤 합침 (0.3.482) |
| 467 | [467-merge-reaches-server.md](467-merge-reaches-server.md) | 짝과 합치기가 기기에만 남아 새로고침 때 서버 목록이 되돌림: 기기 합치기 뒤 서버 합치기도 호출, 이미 합친 메인은 옛 SI를 빼고 다시 붙임 (0.3.481) |
| 466 | [466-chemical-title-card-and-queue-file-names.md](466-chemical-title-card-and-queue-file-names.md) | 화학물질 이름 제목이 반만 나오고 제목 카드가 없음: 숫자 쉼표를 저자 목록으로 오인. 첫 문장에 붙은 제목을 카드로 떼고, 대기열에서 빠진 파일 이름을 기록 (0.3.480) |
| 465 | [465-lost-uploads-title-cache-and-boot-wipe.md](465-lost-uploads-title-cache-and-boot-wipe.md) | 파일 3개 중 2개가 사라짐: 잘못 잡힌 제목 때문에 다른 논문을 보관본으로 착각, 새 창이 시작하며 대기열 삭제. 본문 앞 문장 확인 + 로그인 확인 전엔 지우지 않음 (0.3.480) |
| 464 | [464-web-app-scope-folder-permission.md](464-web-app-scope-folder-permission.md) | 설치한 웹 앱 범위가 /app/ 뿐이라 크롬이 설치 앱으로 보지 않아 폴더 허용을 매번 묻던 문제. 범위를 사이트 전체(/)로. |
| 463 | [463-web-upload-cookie-session.md](463-web-upload-cookie-session.md) | 웹은 로그인을 쿠키로 들고 있어 앱이 열쇠를 볼 수 없는데, 업로드가 열쇠부터 확인해 「로그인이 필요합니다」로 멈추던 문제. |
| 462 | [462-web-queue-store-and-downloads.md](462-web-queue-store-and-downloads.md) | 웹에서 파일을 대기열에 넣지 못하던 문제(브라우저 저장소로 해결)와, 크롬이 다운로드 폴더 자체를 막아 가져오기가 비던 문제(다운로드에서 파일 고르기). |
| 460 | [460-word-drop-and-100mb.md](460-word-drop-and-100mb.md) | 웹 끌어다 놓기와 「파일에서 추가」가 Word(.docx)도 받는다. 파일 한도 50MB → 100MB (앱·웹·안드로이드·서버·원본 보관 모두, `kMaxUploadBytes`). 조각 업로드 횟수 한도 600 → 1200 / 10분. 옛 Word(.doc)를 놓으면 「다른 이름으로 저장 → .docx」 안내 (design/461) (0.3.476) |
| 459 | [459-fold-and-swipe-park.md](459-fold-and-swipe-park.md) | 문장 창을 더블 클릭해 그림 창을 접어 두면 「Fig. 2」 같은 그림 표시가 있는 문장에서만 올라오고, 다음 문장에서 다시 접힌다. 밀어서 넘길 때 이전 문장이 0.1초 다시 비치던 것: 다음 문장이 준비될 때까지 화면 밖에서 기다린다 (그림도) (0.3.476) |
| 458 | [458-web-file-drop.md](458-web-file-drop.md) | 웹: 탐색기에서 PDF 를 끌어다 웹 앱 위에 놓으면 대기열에 넣는다 (브라우저가 PDF 를 탭에서 열던 것). 끄는 동안 안내를 띄운다. PDF 만, 50MB 까지 (0.3.475) |
| 457 | [457-account-marks.md](457-account-marks.md) | 다 읽음·보관함 표시를 계정에 두고 웹에서도 보인다. 논문 제목으로도 알아봐서 파일을 다시 받아도 「읽었던 논문」. 보관함 표시는 보관함에서 빠지면 없어진다 (`/api/library-keys`) (0.3.475) |
| 456 | [456-web-import-head.md](456-web-import-head.md) | 웹 논문 가져오기: pdf.js 로 첫 쪽을 읽어 제목·추정 메인/SI·SI 찾아보기가 된다. 「폴더 변경」이 정말 다른 폴더를 고르게. DOI 가 같은 메인 + SI 도 세트로 (0.3.475) |
| 455 | [455-near-inventory-wait.md](455-near-inventory-wait.md) | 동기화: 상대 목록이 내 목록보다 먼저 오면 기다렸다 비교. USB 가 빨라 웹이 빈 목록으로 비교해서 폰에서 지운 논문이 웹에 남고, 가진 논문을 다시 받던 것 (0.3.475) |
| 454 | [454-usb-or-server.md](454-usb-or-server.md) | 동기화: 폰은 도우미에서 기다리면서 서버 연결도 계속 찾고, 웹은 USB 와 서버를 같이 기다려 먼저 오는 쪽으로. 옛 웹 창이면 새로고침 권함 (둘이 다른 길에서 3분 기다리던 것) (0.3.474) |
| 453 | [453-soft-delete-20s.md](453-soft-delete-20s.md) | 보관함에서 숨긴 논문은 20초 뒤 영구 삭제 (60초에서 줄임, `kSoftDeleteGrace`) (0.3.474) |
| 452 | [452-read-done-stripe.md](452-read-done-stripe.md) | 논문 가져오기: 다 읽은 줄 왼쪽에 굵은 파란 띠, '다 읽음' 배지를 진한 파랑으로 크게. 초록 테두리(보관함)는 그대로 (0.3.473) |
| 451 | [451-usb-near-sync.md](451-usb-near-sync.md) | 동기화: USB 선으로. PC 도우미(`scripts/usb_sync_bridge.py`)가 웹(WebSocket 47815)과 폰(adb reverse TCP 47816)을 잇는다. 둘 다 도우미를 먼저 보고, 없으면 지금까지처럼 서버 길. 앱 아이콘이 도우미를 같이 켬 (0.3.473) |
| 450 | [450-near-sync-deletes.md](450-near-sync-deletes.md) | 동기화: 한쪽에서 지운 논문은 다른 쪽에서도 지운다. 지운 기록(id→시각)과 들어온 시각(`added_at`)을 비교해, 지운 뒤 다시 가져온 논문만 다시 퍼진다. 휴지통 논문은 주고받지 않음 (0.3.473) |
| 449 | [449-hidden-figure-window.md](449-hidden-figure-window.md) | 웹: 최소화·가려진 그림 창은 열린 것으로 세지 않음 (몇 분마다 그림 칸이 사라졌다 나타나던 것) · 다시 보이면 바로 넘겨받음 (0.3.472) |
| 448 | [448-zoom-left-behind.md](448-zoom-left-behind.md) | 확대한 채 전체 화면을 풀면 그림이 칸 밖으로 사라지던 것 · 두 번 누르기와 큰 크기 변화에서 확대 풀기 (0.3.472) |
| 447 | [447-printed-signs-in-rich-text.md](447-printed-signs-in-rich-text.md) | 아래첨자 문장의 `&gt;` `&lt;` `&amp;` 를 글자로 되돌리기 · 형광펜·끊어 보기 위치도 한 글자로 (0.3.472) |
| 446 | [446-import-search-and-parent-folder.md](446-import-search-and-parent-folder.md) | 논문 가져오기 검색 (파일 이름 + 인식한 제목, 단어 모두, 검색어는 기억 안 함, 가려진 선택도 유지) · '폴더 변경'이 현재 폴더 한 단계 위에서 열림 (0.3.471) |
| 445 | [445-import-filters.md](445-import-filters.md) | 논문 가져오기 필터: '전체' 없애고 '미보관만'·'안 읽음만'을 켜고 끄는 필터로 · 둘 다 켜면 두 조건 모두 · 고른 상태를 기억 · 묶음은 본문 파일 기준 (0.3.470) |
| 444 | [444-sentence-in-pieces.md](444-sentence-in-pieces.md) | 긴 문장 끊어 보기 (시험 스위치, 웹·앱 공통) · 쉼표 뒤 which·including, 세미콜론, (i)(ii) 나열 앞에서 줄 바꿈 · 표시 위치는 그대로 (0.3.469) |
| 443 | [443-head-on-the-caption.md](443-head-on-the-caption.md) | 쪽 머리글이 붙은 캡션을 떼어 읽기 (Table S1 missing) · '(Continued)' 없이 다음 쪽으로 이어진 표를 한 표로 (0.3.468) |
| 442 | [442-read-to-the-end.md](442-read-to-the-end.md) | 마지막 문장에서 다음을 누르면 '다 읽은 논문으로 표시할까요?' · 보관함과 논문 가져오기 목록에 '다 읽음' 표시 (계정별 서버 저장, 웹·앱 공유) (0.3.467) |
| 441 | [441-folds-that-stay.md](441-folds-that-stay.md) | 참고문헌 접기 상태를 모든 논문·재시작에 걸쳐 기억 (웹·앱) · 웹에서 마우스 3초 멈춤으로 버튼 줄이 사라질 때 자리도 함께 접힘 (빈 띠 없음) (0.3.466) |
| 440 | [440-turn-as-shown.md](440-turn-as-shown.md) | '90도 돌려 보여 주기' 표시(/Rotate)가 있는 페이지: 글자 방향을 화면에 보이는 대로 읽음 · Fig. 10 이 거꾸로(180도) 나오던 것 해결 · acsaem.9b01599 27쪽 잘못 눕히던 것도 해결 (0.3.466) |
| 439 | [439-every-figure-in-a-list.md](439-every-figure-in-a-list.md) | 그림 참조 목록 전부 칩: 'Figs. 5, 7 and 8' → 5·7·8 칩 · 'Figs. 5–7' → 5·6·7 · 'Tables 2 and 3' · 'Figs. S1 and S2' · 'Fig. 3, 4 samples' 같은 숫자는 그림 아님 · 서버 fig_refs.py 도 같은 규칙 (0.3.466) |
| 438 | [438-turn-the-edit-page.md](438-turn-the-edit-page.md) | 그림 레이아웃 편집: '< p.1 >' 지우고 제목 아래 '3 / 12쪽' · Pan·Select 모드에서 옆으로 밀어 페이지 넘김 (Crop 은 그대로) · ←/→ 키로도 넘김 · 첫·끝 쪽에서 멈춤 (0.3.465) |
| 437 | [437-sentence-off-the-top.md](437-sentence-off-the-top.md) | 폰 문장을 문장 창 위에 붙이지 않고 웹처럼 조금 위 가운데(창 높이 약 40%)에 둠, 길면 위부터 스크롤 · 새 섹션 표시 선을 폰에도 (헤더를 숨겨도 보임) (0.3.464) |
| 436 | [436-reading-look-on-the-phone.md](436-reading-look-on-the-phone.md) | 폰 설정 '읽기 화면'에 웹처럼 줄 간격·글자 간격·줄 폭·글꼴·화면 색 · 줄 간격을 따로 분리 (보통/넓게/아주 넓게, 웹도) · 글꼴 Inter·Atkinson·Literata 추가 (웹·폰 공통, OFL) (0.3.463) |
| 435 | [435-bigger-phone-sentence.md](435-bigger-phone-sentence.md) | 폰 문장 창: 설정의 '문장 글자 크기'(16~40) · 가로 바는 한 번 옮기면 그 자리 유지 (가이드 선은 처음 자리) · 탭으로 버튼을 숨기면 맨 위 제목·연습 줄과 접힌 참고문헌 줄도 숨김 · 다음 문장은 맨 위부터 (0.3.462) |
| 434 | [434-ask-ai-about-the-figure.md](434-ask-ai-about-the-figure.md) | 그림 창에서 키를 누르면 '이 그림을 AI에게 묻기'. 그림과 글을 같이 붙이면 그림만 들어가서, 질문 글을 먼저 복사하고 그림을 뒤에 복사해 Ctrl+V 로 그림, Win+V 로 질문을 넣음. 컴퓨터 앱만 (0.3.461) |
| 433 | [433-letters-the-pdf-never-named.md](433-letters-the-pdf-never-named.md) | 글꼴이 뜻을 적지 않은 글자(빼기 등)는 논문마다 모양을 한 장에 모아 Gemini 에게 한 번 묻고, 위·아래 첨자는 PDF 의 글자 크기와 높이로 정해 문장에 다시 입힘. 흐린 이웃 문장도 첨자 표시 (0.3.460) |
| 432 | [432-ai-window-and-back-to-full-screen.md](432-ai-window-and-back-to-full-screen.md) | 크롬은 전체 화면 페이지가 다른 페이지를 열면 전체 화면을 끝낸다(탭·창 같음). AI는 앱 위 작은 창으로 열고, 돌아와 한 번 누르면 다시 전체 화면. 그림 창에는 나가라고 안 함 (0.3.460) |
| 431 | [431-pc-launcher-and-web-icon.md](431-pc-launcher-and-web-icon.md) | 포커스 없는 창은 크롬이 마우스를 다시 그리지 않아 웹으로는 못 숨긴다. AutoHotkey 바로가기가 앱을 켜고 마우스를 숨기고 앱이 닫히면 꺼진다. 웹 아이콘을 폰 아이콘으로 (0.3.459) |
| 430 | [430-section-name-between-sentences.md](430-section-name-between-sentences.md) | 새 섹션이 시작되는 곳에 작은 섹션 이름을 문장 사이에 넣는다. 다른 섹션의 흐린 문장도 보인다. 마우스가 멈춰도 사라지지 않는다 (0.3.459) |
| 429 | [429-folded-references-fade-when-idle.md](429-folded-references-fade-when-idle.md) | 참고문헌이 접혀 있으면 마우스가 3초 멈출 때 제목 줄과 같이 사라진다. 펼쳐져 있으면 그대로 (0.3.459) |
| 428 | [428-f11-like-the-button.md](428-f11-like-the-button.md) | F11 을 앱이 받아 전체 화면 버튼과 똑같이 한다. 다른 창을 누르고 5초 안에 F11 이면 두 창 다 전체 화면 (0.3.458) |
| 387 | [387-the-rung-then-the-line.md](387-the-rung-then-the-line.md) | 소리 확률을 먼저 (20+난이도)%로 보고, 못 넘기면 계정 선으로 한 번 더 본다 · 선이 배우는 점수는 난이도 적용 전 30% 일치 · 더 말한 소리는 분모에 남긴다 · 기호 목록은 30% 고정 (0.3.427) |
| 386 | [386-thirty-percent-of-each-sound.md](386-thirty-percent-of-each-sound.md) | 소리 하나의 일치는 원어민이 30% 넘긴 기호를 사용자도 전부 30% 넘긴 것 · 공백은 세지 않음 · 분모는 그대로 · 619개에서 기호가 둘인 칸은 3.1%, 그 중 또렷한 읽기가 떨어지는 경우는 소리 1000개 중 9개 (0.3.426) |
| 385 | [385-warm-from-the-cursor.md](385-warm-from-the-cursor.md) | 미리 짓기는 지금 읽는 자리부터 한 바퀴 돈다 · 연습 커서가 있으면 그쪽 · `/open` 의 1번부터 걷기는 폰 요청을 `_WARMING` 으로 버려서 뺐다 (0.3.425) |
| 384 | [384-which-sound-was-missing.md](384-which-sound-was-missing.md) | 틀린 단어 점수는 어느 소리가 빠졌는지 말하지 못 한다 · `slot_each` 로 소리별 확신도를 보내고, 틀린 단어 화면이 첫 시도부터 통과선 아래 기호를 강조한다 · 개수가 안 맞으면 안 칠한다 · 사다리·0.5배는 2차 |
| 383 | [383-the-paper-the-server-never-saw.md](383-the-paper-the-server-never-saw.md) | 폰에 이미 내려와 있는 논문은 design/185 로 폰 디스크에서 열려서 `/open` 을 안 부른다 — design/378 미리 짓기가 가장 필요한 열 논문에서만 정확하게 안 걸렸다 · 얇은 `sound-warm` 주소를 폰이 쏘고 걷는다 · `load_cached_session` 이 빈 때 아무 말 없이 돌아가는 것이 진단을 하루 막았다 |
| 382 | [382-the-longer-of-the-two-sides.md](382-the-longer-of-the-two-sides.md) | 분모를 기준과 읽은 것 중 긴 쪽으로 (사장님 식) · 619개 녹음에서 같은 keep 90%로 186 → 242개, 문턱 0.0005 얹으면 254개 · 창을 다음 단어 시작까지 넓혀야 뒤에 더 붙은 소리가 보인다 (15.4% → 30.7%) · 부분 점수는 오히려 나빠진다 (242 → 224 → 207) · 1% 문턱은 합성 음성에서만 되던 것 |
| 381 | [381-the-model-says-how-sure-it-is.md](381-the-model-says-how-sure-it-is.md) | 모델이 어느 정도 확실한가를 점수로 삼는 2단계 (사장님 설계) · CTC 강제 정렬을 직접 구현해 torchaudio 와 1e-5 어긋남 없이 같다 · 한 번의 추론에서 확률표를 꺼낸다 · 평균만으로는 loss→lost 가 거꾸로 나온다 (0.785 vs 0.822), 최저 1% 문턱이 3/5 잡고 오판 0개 · 지금은 재서 적기만 한다 |
| 370 | [370-a-transcript-is-not-a-pronunciation.md](370-a-transcript-is-not-a-pronunciation.md) | 전사문 채점 제거 — 단어는 원어민 목소리의 소리로만 판정. 기준 소리 없으면 `sound_ref_missing`(채점 안 됨). design/365 철자 보정층 전부 삭제 |
| 369 | [369-ask-the-build-not-the-guess.md](369-ask-the-build-not-the-guess.md) | 배포 가드 둘 정상화 — APK 락 파일·주석은 센서가 아니다 |
| 368 | [368-a-dictionary-is-not-a-voice.md](368-a-dictionary-is-not-a-voice.md) | eSpeak 사전 발음 전원 제거 — 목표 소리는 목소리에서 오게 한다 |
| 367 | [367-ask-google-for-the-speed.md](367-ask-google-for-the-speed.md) | 배속은 구글이 그 속도로 발음해서 준다 — 로컬 배속 제거 (0.3.404) |
| 366 | [366-hear-the-word-inside-the-run.md](366-hear-the-word-inside-the-run.md) | 단어를 소리 전자 안에서 찾는다 — 단어별 자르기 폐기 (0.3.403) |
| 365 | [365-score-the-sound-not-the-spelling.md](365-score-the-sound-not-the-spelling.md) | 철자가 아니라 소리를 채점한다 — vapour·Ni·2p (0.3.402) |
| 262 | [262-documents-mirror.md](262-documents-mirror.md) | Documents/문장읽기 mirror design lock (impl 264/268–270) |
| 264 | [264-documents-mirror-mes-channel.md](264-documents-mirror-mes-channel.md) | Documents mirror MES channel (0.3.265) |
| 268 | [268-documents-mirror-write.md](268-documents-mirror-write.md) | Mirror write triggers (0.3.265) |
| 269 | [269-documents-mirror-restore.md](269-documents-mirror-restore.md) | Empty-gate restore (0.3.265) |
| 270 | [270-documents-mirror-chunks-cursor.md](270-documents-mirror-chunks-cursor.md) | Chunks + cursor flush (0.3.265) |
| 261 | [261-cross-source-pair-set-row.md](261-cross-source-pair-set-row.md) | Cross-source pair + hybrid set row (0.3.260) |
| 260 | [260-speak-ui-post-beat-alive-gate.md](260-speak-ui-post-beat-alive-gate.md) | Speak UI post-beat alive gate (0.3.260) |
| 259 | [259-speak-ui-hold-listen-until-ready.md](259-speak-ui-hold-listen-until-ready.md) | Speak UI hold Listen until ready beat (0.3.259) |
| 258 | [258-soft-hide-snackbar-abandon-enrich.md](258-soft-hide-snackbar-abandon-enrich.md) | Soft-hide countdown SnackBar · abandon enrich/ensure banner (0.3.258) |
| 254 | [254-import-screen-tab-cta-separation.md](254-import-screen-tab-cta-separation.md) | Import screen tab CTA separation (0.3.247) |
| 253 | [253-downloads-open-document-direct.md](253-downloads-open-document-direct.md) | Resume Downloads via OPEN_DOCUMENT (0.3.246) |
| 252 | [252-find-return-causal-evidence.md](252-find-return-causal-evidence.md) | Find→browser→resume causal evidence (0.3.245) |
| 251 | [251-mate-direct-fetch.md](251-mate-direct-fetch.md) | Mate direct fetch device orchestrator (0.3.243+) |
| 250 | [250-practice-cloud-sync.md](250-practice-cloud-sync.md) | Practice focus+skill cloud sync (0.3.241) |
| 249 | [249-mobile-folder-docx.md](249-mobile-folder-docx.md) | Folder/downloads docx list + upload (0.3.240) |
| 248 | [248-pdf-import-downloads-inapp-browser.md](248-pdf-import-downloads-inapp-browser.md) | Downloads in-app list (reuse import UI) (0.3.239) |
| 247 | [247-pdf-import-downloads-bridge.md](247-pdf-import-downloads-bridge.md) | Downloads SAF hint + resume pick (0.3.238) |
| 246 | [246-practice-sentence-cursor.md](246-practice-sentence-cursor.md) | 연습 문장 위치 읽기와 분리 저장 (0.3.237) |
| 245 | [245-practice-speak-mic-prime.md](245-practice-speak-mic-prime.md) | Speak 마이크 prepare + 350ms 준비 비트 (0.3.237) |
| 244 | [244-practice-skill-ladder-calendar.md](244-practice-skill-ladder-calendar.md) | 연습 캘린더 난이도 사다리 n/30 (0.3.236) |
| 243 | [243-pdf-import-remaining-polish.md](243-pdf-import-remaining-polish.md) | PDF import post-234 polish (0.3.235) |
| 242 | [242-pdf-import-find-watch.md](242-pdf-import-find-watch.md) | 찾아보기 후 tree watch (0.3.235 polish) |
| 241 | [241-saf-tree-write-copy.md](241-saf-tree-write-copy.md) | SAF tree createFile/copy (0.3.235 polish) |
| 240 | [240-library-paired-set-row.md](240-library-paired-set-row.md) | 보관함 짝 행·합치기 유도 (0.3.235 polish) |
| 239 | [239-pdf-import-advisory-set-pairing.md](239-pdf-import-advisory-set-pairing.md) | PDF 가져오기 메인+SI 세트 1행 (0.3.235 polish) |
| 238 | [238-pdf-import-open-document-pick.md](238-pdf-import-open-document-pick.md) | 받은 PDF 고르기 + resume 재스캔 (0.3.235 polish) |
| 237 | [237-pdf-import-doi-find-cta.md](237-pdf-import-doi-find-cta.md) | SI/메인 찾아보기 DOI CTA (0.3.235 polish) |
| 236 | [236-pdf-advisory-title-rsc-li-chrome.md](236-pdf-advisory-title-rsc-li-chrome.md) | advisory 제목 rsc.li/ 숏링크 skip (0.3.233) |
| 235 | [235-doc-role-conspectus-esi-footnote-veto.md](235-doc-role-conspectus-esi-footnote-veto.md) | CONSPECTUS + RSC ESI footnote SI FP 수정 (0.3.232) |
| 234 | [234-advisory-title-dart-regexp-fix.md](234-advisory-title-dart-regexp-fix.md) | Dart RegExp `(?i)` crash → 제목/SI 소실 수정 (0.3.231) |
| 233 | [233-pdf-advisory-title-chrome-skip.md](233-pdf-advisory-title-chrome-skip.md) | advisory 제목 저널 크롬 skip (0.3.230) |
| 232 | [232-pdf-import-remove-recent-strip.md](232-pdf-import-remove-recent-strip.md) | PDF 가져오기 「최근」스트립 제거 (0.3.230) |
| 231 | [231-pdf-advisory-head-read-limit.md](231-pdf-advisory-head-read-limit.md) | advisory head 50MB too_large fix (0.3.229) |
| 230 | [230-pdf-advisory-evidence-densify.md](230-pdf-advisory-evidence-densify.md) | PDF folder advisory/hash evidence densify (0.3.228) |
| 229 | [229-acs-si-badge-chrome-veto.md](229-acs-si-badge-chrome-veto.md) | ACS 메인 SI 배지 chrome veto (0.3.227) |
| 228 | [228-pdf-folder-advisory-preview.md](228-pdf-folder-advisory-preview.md) | 폴더 목록 추정 제목·SI (0.3.226) |
| 227 | [227-pdf-import-recent-label.md](227-pdf-import-recent-label.md) | PDF 가져오기 「최근」라벨 (0.3.226) |
| 226 | [226-pdf-folder-import-browser.md](226-pdf-folder-import-browser.md) | 논문 폴더 연결 PDF 가져오기 (0.3.225) |
| 213 | [213-practice-skill-evidence.md](213-practice-skill-evidence.md) | practice skill dense evidence |
| 212 | [212-practice-skill-adapt.md](212-practice-skill-adapt.md) | practice skill adapt |
| 206 | [206-practice-speak-tts-volume.md](206-practice-speak-tts-volume.md) | 연습 speak 단계 TTS 볼륨 5% (0.3.255) |
