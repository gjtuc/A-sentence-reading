# design/517 — 보관본은 분석 코드가 같을 때 다시 쓰기

## 확인한 것

- design/400 이후 `_try_cache_hit` 은 `analyzed_build == app.version` 일 때만 보관본을 다시 썼다.
- 앱 버전은 배포마다 오른다. 프롬프트·연습·폰 화면만 바꾼 배포도 마찬가지다. 그래서 배포 뒤 논문을 다시 열면
  보관본이 있어도 전체를 다시 분석했고, 그때마다 Azure 레이아웃 분석(쪽수 요금)이 다시 나갔다.
- 최근 24번의 배포(0.3.500 ~ 0.3.525)를 되짚어 보면, 분석 코드가 실제로 바뀐 배포는 8번이었다.
  0.3.520 ~ 0.3.525 의 다섯 배포는 분석 코드를 건드리지 않았는데도 모든 보관본을 버렸다.

## design/400 의 목적

`PIPELINE_VERSION` 은 사람이 올려야 바뀐다. 0.3.51 ~ 0.3.439 동안 `rich-v24` 그대로라서, 추출이 고쳐진 뒤에도
8월의 모자란 분석(실험 절이 빠진 120문장)을 최신처럼 내줄 수 있었다. 앱 버전 조건은 "올리는 걸 잊어도 옛 분석을 내주지 않기" 위한 것이다.

## 결정

- `sentence_reading/analysis_fingerprint.py` 가 **분석 코드 자체**의 지문(sha256 앞 16자)을 만든다. 사람이 올릴 필요가 없다.
  - `PIPELINE_VERSION` (손으로 올려도 여전히 무효화된다)
  - 분석 시작 모듈(`SEEDS`)과 `_run_ingest_job_body` 가 직접 import 하는 모듈, 그리고 거기서 import 로 닿는 모든 모듈의 소스.
    저장(`cache`, `*_gcs`), 로그인, 기록(`evidence_*`), 작업 관리(`ingest_*`), 연습(`practice_*`), 설정(`env`)에서는 멈춘다.
    이것들은 자주 바뀌지만 문장·그림을 바꾸지 않는다.
  - `api/app.py` 에서는 `_run_ingest_job_body` 와 그 함수가 이름으로 부르는 app.py 함수들의 소스만. 라우트와 버전 문자열은 빠진다.
- 분석 저장 두 곳이 `analysis_fingerprint` 를 함께 찍는다. 번역·병합 같은 다른 저장은 이전 값을 그대로 둔다(400 과 같은 규칙).
  `session.json`, 색인, GCS 왕복(`papers_gcs`)에 모두 남는다.
- `_try_cache_hit` 은 `analyzed_build` 대신 `analysis_fingerprint == 지금 지문` 을 본다.
  - 지문이 없는 보관본(이 변경 전)은 다시 쓰지 않는다.
  - 소스를 읽지 못하면 지문이 `""` 이고, 아무 보관본도 다시 쓰지 않는다(fail closed).
- `analyzed_build` 는 기록용으로 계속 찍는다.

## 지켜지는 것

- 분석에 쓰이는 파일을 한 글자라도 고치면 지문이 바뀌어 보관본을 버린다. `rich-v24` 같은 "올리는 걸 잊음" 이 생길 수 없다.
- 시험 `test_every_module_the_ingest_body_names_is_hashed_or_infrastructure` 이 ingest 코드가 쓰는 app.py 상단 import 가
  지문에 들어 있는지(또는 명시적으로 뺀 기반 모듈인지) 확인한다. 새 분석 모듈을 붙이고 지문에 안 넣으면 시험이 막는다.

## 비용

- 이 변경을 배포하면 기존 보관본에는 지문이 없어서 한 번은 모두 다시 분석한다. 그 뒤로는 분석 코드를 바꾼 배포에서만 다시 분석한다.
- 지나치게 넓게 잡은 쪽(번역·TTS 발음 모듈 포함)은 가끔 불필요한 재분석을 부를 뿐, 옛 분석을 내주지는 않는다.

## 시험

`tests/test_design_517_analysis_fingerprint.py` · `tests/test_design_400_archive_needs_same_build.py`
