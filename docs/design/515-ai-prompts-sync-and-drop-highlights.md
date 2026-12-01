# design/515 — AI 프롬프트 PC·모바일 공유 + 하이라이트 UI·동기화 제거 (0.3.523)

## 배경

- AI 묻기 프롬프트와 핀 고정 상태(design/514)가 기기별 `SharedPreferences` 에만 저장돼 PC 웹과 폰이 따로 놀았다.
- 문장 하이라이트는 실제로 쓰지 않았고, 서버 공유도 design/187 이후 이미 꺼져 있었는데 앱 시작 시 안 쓰는 동기화 호출과 길게 누르기 시트의 하이라이트 칸이 남아 있었다.

## 결정

- **프롬프트 + 핀 상태 계정별 공유:**
  - `src/sentence_reading/llm/ai_prompts.py`: 계정당 JSON 하나(`users/{uid}/ai_prompts/prompts.json`)에 `{prompts, pinned_id, updated_at}` 를 generation-match CAS 로 저장. `updated_at` 이 더 최신인 쪽이 이긴다.
  - `src/sentence_reading/api/routes/ai_prompts.py`: `GET /api/ai-prompts`, `PUT /api/ai-prompts`.
  - `mobile/lib/api/ai_ask_prompt_store.dart`: `AiAskPromptSync` 싱글톤을 `app.dart` 로그인·로그아웃에 연결. 폴링 없이 **로그인 시 1회, AI 묻기 열 때 1회, 편집·핀 변경 시 1회**만 주고받는다.
  - 새 기기에서 처음 기본 시드를 넣을 때는 `updated_at` 을 찍지 않아, 서버에 이미 있는 다른 기기의 프롬프트·핀을 덮어쓰지 않고 그대로 받아온다.
- **하이라이트 UI·동기화 제거:**
  - 문장 길게 누르기 시트(`annotation_toolbar_sheet.dart`)에서 하이라이트 색칠·메모 칸을 모두 빼고 `AI로 묻기` 전용으로 단순화.
  - 리더(`reader_screen.dart`)의 `AnnotatedSentenceText` 에 빈 주석과 `paintMode: false` 를 넘겨 문장 하이라이트 표시·색칠 차단. (그림 잉크 기능은 유지.)
  - `app.dart` 에서 `_annotations.pullFromServer()` 호출 제거, `annotation_controller.dart` 의 전송 묶음(`exportPaperPackBytes`)도 그림 잉크만 남기고 문장 하이라이트는 내보내지 않는다.
  - 서버 쪽 옛 하이라이트 코드와 증거 키는 `evidence_floor.py` 계약 유지를 위해 그대로 둔다.

## 시험

- `tests/test_design_515_ai_prompts_sync.py`: 빈 초기 상태, PUT/GET 및 핀 해제, 오래된 `updated_at` 거절, 없는 `pinned_id` 정리, 계정 격리, 미인증 401.
- `mobile/test/annotation_182_test.dart`: 시트에 하이라이트·메모 칸이 없음, 새 폰 시드 뒤 서버의 PC 프롬프트·핀 받아오기 및 폰에서 핀 해제 시 서버 반영.
- `mobile/test/reader_wheel_471_test.dart`: 시트에 하이라이트가 없고 AI 묻기 순서 유지.