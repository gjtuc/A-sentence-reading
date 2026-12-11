---
description: Long ASR jobs run from click files on the local PC (design/402, design/404)
---

# Click jobs (design/402, design/404)

The user wants to save tokens. Do not wait on long jobs in the agent shell.

- Deploy + phone install: ask the user to double-click `click\02_ship_and_install.bat`.
- Deploy already live but no phone or a failed APK build: `click\04_install.bat` (builds the APK first when it is not the app version, never deploys). Do not run 02 again for that; the deploy guard blocks a same-version redeploy.
- Full Python + Flutter suites: `click\01_tests.bat`. Web build + headless check: `click\03_web_build.bat`.
- When `src/sentence_reading/web_app/version.json` is not the app version, 02 runs the web build first and commits `web_app` itself before the guards (design/405). After a version bump, ask only for 02. 03 is for checking the web alone.
- Then end the turn. When the user says it finished, read only `click\out\<job>.result.txt` (first line `DONE` or `FAILED`). Open `click\out\<job>.log` only for a FAILED step.
- Every step in `click\_run.py` goes through the memory light in `click\_mem.py` (`job.run(..., step=...)`). New jobs must use `job.run`; do not start subprocesses around it. Steps with a knob (pytest `-n` with `--dist loadfile`, Flutter `--concurrency`, Gradle `-Xmx` via `GRADLE_OPTS`) are sized to free memory (design/513).
- design/406: while a step runs, the light keeps watching. Test and build steps are suspended on red (only while a stock job runs) and resumed on green. A window whose Python died restarts the job after 15 s until the deploy step began. Keep new long steps in `_mem.PAUSABLE` only if they have no network or wall-clock timeout.
- The stock simulation can hold 8 GB. Before any heavy agent-shell command (APK, web build), check free memory first.
- Short targeted test runs (one or two files) may still run in the agent shell.
- Do not touch `D:\.cursor\scratch\lifecycle_ga\click\` (stock project).
- When a failure in `click\known_failures.txt` is fixed, remove its line.
