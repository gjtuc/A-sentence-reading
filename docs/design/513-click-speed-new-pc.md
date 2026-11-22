# design/513 — 새 PC에서 클릭 작업 빠르게 (Python 테스트 나눠 돌리기, 앱 빌드 멈춤)

## 확인한 것

- 새 PC: 메모리 32 GB, 코어 18개. 메모리 신호등(design/404)이 Flutter 테스트(18개)와 Gradle 힙(8 GB 상한)은 이미 남은 메모리에 맞춰 키운다.
- Python 테스트만 한 프로세스로 돌았다. 2026-10-16 01 에서 2,134개에 28분.
- `pytest -n 12 --dist loadfile` 은 4분 29초, `-n 16` 은 3분 58초. 실패는 이미 알던 것만 나왔다. 16개일 때 Python 프로세스 메모리 합이 최대 4.0 GB.
- 0.3.521 02 에서 `build_release_apk.ps1 -SkipInstall` 이 `Copied:` 를 찍은 뒤 `exit 0` 에서 끝나지 않았다. 강제 종료도 "실행 중인 인스턴스 없음" 으로 실패하고 출력 파이프가 닫히지 않아 `Job.run` 이 계속 기다렸다.
- `test_evidence_bus.py::test_pull_script_help` 는 새 PC 의 기본 인코딩 cp949 가 도움말의 `—` 를 못 읽어 실패했다.

## 결정

- 01 의 Python 테스트는 `-n <workers> --dist loadfile` 로 돈다. workers = min(코어, 16, 쓸 수 있는 메모리 / 0.3 GB). 파일 하나는 한 worker 에서 돈다.
- pytest-xdist 가 없으면 예전처럼 하나씩 돌고 결과에 그 사실을 적는다. `pyproject.toml` dev 의존성에 `pytest-xdist>=3.6`.
- `Job.run(done_line=..., done_grace_s=60)`: 끝 줄을 찍고 60초 안에 끝나지 않으면 프로세스 나무를 끊고 exit 0 으로 본다. 앱 빌드는 `^Copied: ` 를 끝 줄로 쓴다. 성공 판단은 원래대로 새 APK 파일 시각이다.
- `test_pull_script_help` 는 자식 출력을 UTF-8 로 읽는다.
- 이제 통과하는 `test_progressive_writer.py`, `test_design_316_github_cd_pair.py` 를 `click/known_failures.txt` 에서 뺐다.

## 시험

- `tests/test_design_402_click_runner.py`: 끝 줄 뒤 멈춘 단계는 끊고 exit 0, 보통 단계는 원래 종료 코드. 앱 빌드가 `Copied:` 를 기다림.
- `tests/test_design_404_memory_light.py`: worker 수가 메모리·코어·상한을 따름, 파일 단위 분배.