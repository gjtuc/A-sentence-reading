"""Run one ASR click job in this window (design/402, design/404).

usage: python click/_run.py JOB

Everything the job prints goes to click/out/JOB.log. A short Korean summary goes
to click/out/JOB.result.txt, which is the only file the agent reads afterwards.
Every step passes the memory traffic light in _mem.py before it starts.
"""

from __future__ import annotations

import ctypes
import datetime as dt
import importlib.util
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _mem  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "click" / "out"
LOCK = OUT / ".running"
PROCS = OUT / ".step_procs"
# design/408 - app version of the APK the last successful build made.
APK_STAMP = OUT / "apk_version.txt"
KNOWN = ROOT / "click" / "known_failures.txt"
APK = ROOT / "mobile" / "build" / "app" / "outputs" / "flutter-apk" / "app-release.apk"
PACKAGE = "com.gjtuc.sentence_reading"
STOCK_MARK = re.compile(r"lifecycle_ga|\\repos\\stock\\", re.I)

LABELS = {
    "tests": "테스트 전체",
    "ship_install": "배포하고 폰에 설치",
    "selftest": "실행기 점검",
    "install": "폰에 설치 (필요하면 앱 빌드)",
    "web_build": "웹 빌드하고 열어 보기",
}
QUICK = {"selftest"}


class Job:
    def __init__(self, name: str, label: str) -> None:
        self.name = name
        self.label = label
        self.try_n = int(os.environ.get("ASR_CLICK_TRY") or 0)
        self.log = open(OUT / f"{name}.log", "a" if self.try_n else "w", encoding="utf-8")
        self.restart_ok = OUT / f"{name}.restart_ok"
        self.last_pauses = 0
        self.result = OUT / f"{name}.result.txt"
        self.lines: list[str] = []
        self.ok = True
        self.history = _mem.History(OUT / "mem_history.json")
        self.waited_min = 0.0

    def say(self, text: str = "") -> None:
        print(text, flush=True)
        self.log.write(text + "\n")
        self.log.flush()

    def note(self, text: str) -> None:
        self.lines.append(text)
        self.say(text)

    def fail(self, text: str) -> None:
        self.ok = False
        self.note(text)

    def status(self, text: str) -> None:
        self.result.write_text(f"{self.label}: {text}\n", encoding="utf-8")

    def light(self, title: str, step: str) -> None:
        if step == "none":
            return
        need = self.history.need(step)
        waited = _mem.wait_for(need, title, self.say, self.status, stock_jobs)
        self.status(f"실행 중 - {title}")
        if waited >= 1:
            self.waited_min += waited
            self.note(f"메모리 기다림: {title} 앞에서 {waited:.0f}분")

    def run(
        self,
        title: str,
        cmd: list[str],
        step: str = "light",
        env: dict[str, str] | None = None,
        done_line: str | None = None,
        done_grace_s: float = 60.0,
    ) -> tuple[int, str]:
        """With `done_line`, a step that printed that line and then does not exit
        within `done_grace_s` is cut off and counted as exit 0 (design/513)."""
        self.light(title, step)
        if step == "ship":
            # After the deploy starts, running the job again from the top is not safe.
            self.restart_ok.unlink(missing_ok=True)
        self.say("")
        self.say(f"=== {title} === (남은 메모리 {_mem.free_gb():.1f}GB)")
        full_env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        full_env.update(env or {})
        proc = subprocess.Popen(
            cmd, cwd=ROOT, env=full_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )

        def on_pause(usable: float, others: list[str]) -> None:
            self.say(
                f"[빨간불] {title} 도중 남은 메모리 {max(usable, 0):.1f}GB (주식 작업: {', '.join(others)}). "
                f"잠시 멈추고 {_mem.WATCH_S}초마다 봅니다"
            )
            self.status(f"메모리 때문에 멈춤 - {title}")

        def on_resume(usable: float, paused_s: float) -> None:
            if usable >= _mem.RESUME_AT_GB:
                self.say(f"[초록불] 남은 메모리 {usable:.1f}GB. {paused_s / 60:.0f}분 멈췄다가 {title} 을 이어서 합니다")
            else:
                self.say(f"주식 작업이 끝나 더 기다려도 메모리가 비지 않습니다. {title} 을 이어서 합니다")
            self.status(f"실행 중 - {title}")

        watch = _mem.Watch(
            proc.pid,
            pausable=step in _mem.PAUSABLE,
            extra=_mem.build_daemons if step == "apk" else None,
            procs_file=PROCS,
        ).start(
            lambda free: self.say(f"[주의] 남은 메모리 {free:.1f}GB - PC가 느려질 수 있습니다"),
            on_pause,
            on_resume,
            stock_jobs,
        )
        out: list[str] = []
        lines: queue.Queue[bytes | None] = queue.Queue()

        def pump() -> None:
            assert proc.stdout is not None
            for raw in proc.stdout:
                lines.put(raw)
            lines.put(None)

        threading.Thread(target=pump, daemon=True).start()
        done_at: float | None = None
        rc: int | None = None
        while True:
            try:
                raw = lines.get(timeout=1)
            except queue.Empty:
                if done_at is not None and time.time() - done_at > done_grace_s:
                    # A process stuck in exit can hold the pipe open, so EOF never comes.
                    self.note(f"{title}: 끝 줄을 찍고 {done_grace_s:.0f}초가 지나도 끝나지 않아 끊고 넘어감")
                    _kill_tree(proc.pid)
                    rc = 0
                    break
                continue
            if raw is None:
                break
            line = _decode(raw).rstrip("\r\n")
            out.append(line)
            self.say(line)
            if done_line and done_at is None and re.search(done_line, line):
                done_at = time.time()
        if rc is None:
            rc = proc.wait()
        watch.stop()
        self.last_pauses = watch.pauses
        if watch.pauses:
            self.waited_min += watch.paused_s / 60
            self.note(f"메모리 때문에 {title} 을 {watch.pauses}번 멈춤 (모두 {watch.paused_s / 60:.0f}분)")
        if watch.peak_gb > 0.05:
            self.history.record(step, watch.peak_gb)
        self.say(
            f"=== {title}: exit {rc} (가장 많이 쓴 메모리 {watch.peak_gb:.1f}GB, "
            f"가장 적게 남았을 때 {watch.min_free_gb:.1f}GB) ==="
        )
        return rc, "\n".join(out)


def _kill_tree(pid: int) -> None:
    try:
        root = psutil.Process(pid)
        procs = [*root.children(recursive=True), root]
    except psutil.Error:
        return
    for p in procs:
        try:
            p.kill()
        except psutil.Error:
            pass


def _decode(raw: bytes) -> str:
    if raw[1:2] == b"\x00":
        try:
            return raw.decode("utf-16-le")
        except UnicodeDecodeError:
            pass
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp949", errors="replace")


def app_version() -> str:
    text = (ROOT / "src" / "sentence_reading" / "api" / "app.py").read_text(encoding="utf-8")
    m = re.search(r'^\s*version="([0-9]+\.[0-9]+\.[0-9]+)",', text, re.M)
    if not m:
        raise SystemExit("app.py version not found")
    return m.group(1)


def known_failures() -> list[str]:
    if not KNOWN.exists():
        return []
    rows = KNOWN.read_text(encoding="utf-8").splitlines()
    return [r.strip() for r in rows if r.strip() and not r.lstrip().startswith("#")]


def split_known(failed: list[str], known: list[str]) -> tuple[list[str], list[str]]:
    old = [f for f in failed if any(k in f for k in known)]
    new = [f for f in failed if f not in old]
    return old, new


def pytest_failures(text: str) -> list[str]:
    return [m.group(1).strip() for m in re.finditer(r"^FAILED (\S+)", text, re.M)]


def pytest_tally(text: str) -> str:
    rows = re.findall(r"^=*\s*(\d+ (?:failed|passed)[^=\n]*?)\s*=*\s*$", text, re.M)
    return rows[-1] if rows else ""


def flutter_failures(text: str) -> list[str]:
    m = re.search(r"^Failing tests:\s*$(.*)", text, re.M | re.S)
    if not m:
        return []
    return [r.strip() for r in m.group(1).splitlines() if ".dart" in r]


def flutter_tally(text: str) -> str:
    rows = re.findall(r"\+(\d+)(?: ~\d+)?(?: -(\d+))?: (?:All tests passed!|Some tests failed\.)", text)
    if not rows:
        return ""
    passed, failed = rows[-1]
    return f"{passed} passed, {failed or 0} failed"


def web_app_version() -> str:
    try:
        data = json.loads((ROOT / "src" / "sentence_reading" / "web_app" / "version.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(data.get("version") or "")


def probe_summary(text: str) -> dict[str, int]:
    rows = text.splitlines()
    uncaught = sum(1 for r in rows if r.startswith("UNCAUGHT"))
    cors = sum(1 for r in rows if r.startswith("LOG-ERROR") and "CORS policy" in r)
    other = sum(
        1 for r in rows
        if r.startswith(("LOG-ERROR", "ERROR"))
        and "CORS policy" not in r
        and "Failed to load resource" not in r
    )
    drawn = sum(1 for r in rows if r.startswith("FIRST-FRAME"))
    return {"uncaught": uncaught, "cors": cors, "other": other, "drawn": drawn}


def stock_jobs() -> list[str]:
    """Python processes started by a stock click window. The windows stay open
    after a job ends (cmd /k), so only a live Python child counts."""
    script = (
        "$all = @{}; Get-CimInstance Win32_Process | ForEach-Object { $all[[int]$_.ProcessId] = $_ }; "
        "$all.Values | Where-Object { $_.Name -eq 'python.exe' } | ForEach-Object { "
        "$p = $all[[int]$_.ParentProcessId]; "
        "[string]$_.ProcessId + \"`t\" + $_.CommandLine + \"`t\" + $(if ($p) { $p.CommandLine } else { '' }) }"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True, timeout=60,
        ).stdout
    except Exception:
        return []
    jobs = []
    for row in _decode(out).splitlines():
        parts = row.split("\t")
        if len(parts) < 3 or parts[0] == str(os.getpid()):
            continue
        own, parent = parts[1], parts[2]
        if "_tee.py" in own and STOCK_MARK.search(parent):
            m = re.search(r"runs\\logs\\([^\\\s]+)\.log", own)
            jobs.append(m.group(1) if m else own)
    return jobs


def _pid_alive(pid: int) -> bool:
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return False
    code = ctypes.c_ulong()
    k32.GetExitCodeProcess(h, ctypes.byref(code))
    k32.CloseHandle(h)
    return code.value == 259


def take_lock(name: str) -> str | None:
    if LOCK.exists():
        try:
            pid_s, other = LOCK.read_text(encoding="utf-8").split(" ", 1)
            if _pid_alive(int(pid_s)):
                return other.strip()
        except Exception:
            pass
    LOCK.write_text(f"{os.getpid()} {name}", encoding="utf-8")
    return None


def find_adb() -> str | None:
    p = Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" / "platform-tools" / "adb.exe"
    return str(p) if p.exists() else shutil.which("adb")


def adb_devices(adb: str) -> list[str]:
    for _ in range(3):
        out = _decode(subprocess.run([adb, "devices"], capture_output=True, timeout=60).stdout)
        found = [r.split("\t")[0] for r in out.splitlines() if r.endswith("\tdevice")]
        if found:
            return found
        time.sleep(3)
    return []


def installed_version(adb: str, serial: str) -> str:
    out = _decode(
        subprocess.run(
            [adb, "-s", serial, "shell", "dumpsys", "package", PACKAGE],
            capture_output=True, timeout=60,
        ).stdout
    )
    m = re.search(r"versionName=(\S+)", out)
    return m.group(1) if m else ""


def pytest_args(job: Job) -> list[str]:
    cmd = ["cmd", "/c", r"scripts\pytest.cmd", "tests", "-q", "-p", "no:cacheprovider"]
    if importlib.util.find_spec("xdist") is None:
        job.note("Python 테스트 하나씩 실행 (pytest-xdist 없음: pip install pytest-xdist)")
        return cmd
    job.light("Python 테스트", "pytest")
    workers = _mem.pytest_workers(_mem.usable_gb(), os.cpu_count() or 4)
    job.note(f"Python 테스트 동시 실행 {workers}개 (남은 메모리 기준)")
    # loadfile keeps each file in one worker; tests in a file share module state.
    return [*cmd, "-n", str(workers), "--dist", "loadfile"]


def flutter_test_args(job: Job) -> list[str]:
    job.light("Flutter 테스트", "flutter_test")
    workers = _mem.flutter_test_workers(_mem.usable_gb(), os.cpu_count() or 4)
    job.note(f"Flutter 테스트 동시 실행 {workers}개 (남은 메모리 기준)")
    return ["cmd", "/c", r"scripts\flutter_test.cmd", f"--concurrency={workers}"]


def test_step(job: Job, name: str, cmd_of, step: str, failures_of, tally_of, known: list[str]) -> None:
    title = f"{name} 테스트"
    for attempt in (1, 2):
        rc, text = job.run(title, cmd_of(), step=step)
        failed = failures_of(text)
        old, new = split_known(failed, known)
        broken = bool(new) or (rc != 0 and not failed)
        if broken and job.last_pauses and attempt == 1:
            # A suspended test's timers keep counting; after resume it can time out.
            job.note(f"{title}: 도중에 멈췄다가 이어서 해서 시간초과로 틀렸을 수 있어 한 번 더 돌립니다")
            continue
        break
    job.note(f"{name}: {tally_of(text) or f'exit {rc}'}")
    if old:
        job.note(f"  이미 알던 실패 {len(old)}개")
    for f in new:
        job.fail(f"  새 실패: {f}")
    if rc != 0 and not failed:
        job.fail(f"  {title}가 결과 줄 없이 끝남. 로그를 볼 것")


def job_tests(job: Job) -> None:
    known = known_failures()
    test_step(
        job,
        "Python",
        lambda: pytest_args(job),
        "pytest",
        pytest_failures,
        pytest_tally,
        known,
    )
    test_step(job, "Flutter", lambda: flutter_test_args(job), "flutter_test", flutter_failures, flutter_tally, known)


def build_apk(job: Job) -> tuple[int, float]:
    freed = _mem.stop_gradle_daemons()
    if freed >= 0.1:
        job.note(f"쉬고 있던 Gradle 정리: {freed:.1f}GB 돌려받음")
    job.light("앱 빌드", "apk")
    heap = _mem.apk_heap_gb(_mem.usable_gb())
    job.note(f"앱 빌드 최대 메모리 {heap:.1f}GB (원래 8GB, 남은 메모리 기준)")
    t0 = time.time()
    ps = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
    rc, _ = job.run(
        "앱 빌드",
        ps + [r"scripts\build_release_apk.ps1", "-SkipInstall"],
        step="apk",
        env={"GRADLE_OPTS": f"-Dorg.gradle.jvmargs=-Xmx{int(heap * 1024)}m"},
        done_line=r"^Copied: ",
    )
    freed = _mem.stop_gradle_daemons()
    if freed >= 0.1:
        job.note(f"빌드 뒤 Gradle 정리: {freed:.1f}GB 돌려받음")
    return rc, t0


def job_ship_install(job: Job) -> None:
    want = app_version()
    job.note(f"배포할 버전: {want}")
    web = web_app_version()
    if web != want:
        job.note(f"웹 화면 버전 {web or '없음'} 이 앱 {want} 와 달라 웹 빌드부터 함")
        if not build_web(job):
            job.fail("웹 빌드가 안 되어 배포하지 않음")
            return
        if web_app_version() != want:
            job.fail(f"웹 빌드 뒤에도 웹 화면 버전 {web_app_version() or '없음'} 이 앱 {want} 와 다름. 배포하지 않음")
            return
    if not commit_web(job, want):
        return
    py = sys.executable
    for title, script in (
        ("최신 상태 확인", "scripts/session_freshness_guard.py"),
        ("증거 바닥 확인", "scripts/check_evidence_floor.py"),
        ("배포 전 점검", "scripts/pre_deploy_guard.py"),
    ):
        rc, text = job.run(title, [py, script])
        if rc != 0:
            errs = re.findall(r'"errors": \[([^\]]*)\]', text)
            job.fail(f"{title} 실패 (exit {rc}). 배포하지 않음. {errs[-1] if errs else ''}".rstrip())
            return
    job.note("배포 전 점검 통과")

    ps = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
    rc, text = job.run("서버 배포", ps + [r"scripts\ship_cloud_pair.ps1"], step="ship")
    # The ship banner itself says "APK only after ship_release OK"; match the result line only.
    shipped = re.search(r"(?m)^design/292: ship_release OK\s*$", text) is not None
    job.note("서버 배포: ship_release OK" if shipped else f"서버 배포: ship_release OK 없음 (exit {rc}). 서버 버전만 확인함")

    rc, text = job.run(
        "서버 버전 확인",
        [py, "scripts/verify_live_status.py", "--require-azure-layout", "--min-pipeline", "rich-v20", "--expect", want],
    )
    if rc != 0:
        job.fail(f"서버 버전 확인 실패 (exit {rc}). 앱은 빌드하지 않음")
        return
    job.note(f"서버 버전 확인: {want} live")

    rc, t0 = build_apk(job)
    if not APK.exists() or APK.stat().st_mtime < t0:
        job.fail(f"앱 빌드 실패 (exit {rc}). 새 APK 없음")
        return
    job.note("앱 빌드: 새 APK 만듦")
    APK_STAMP.write_text(want, encoding="utf-8")

    install_apk(job, want)
    upload_helper(job)


def upload_helper(job: Job) -> None:
    """design/495 - the PC helper for the settings download; skipped when unchanged."""
    rc, text = job.run("도우미 파일 만들어 올리기", [sys.executable, "scripts/build_helper_exe.py"], step="none")
    last = [ln for ln in text.splitlines() if ln.startswith(("helper ", "build:", "upload:"))]
    if rc != 0:
        job.fail(f"도우미 파일 올리기 실패 (exit {rc}). {last[-1] if last else ''}".rstrip())
        return
    job.note(f"도우미: {last[-1] if last else 'ok'}")


def install_apk(job: Job, want: str) -> None:
    adb = find_adb()
    if not adb:
        job.fail("adb 를 찾지 못해 설치 못 함")
        return
    devices = adb_devices(adb)
    if len(devices) != 1:
        job.fail(f"연결된 폰 {len(devices)}대. 설치 안 함. 폰을 한 대만 연결하고 04 를 더블클릭 (설치만 함)")
        return
    job.run("폰 설치", [adb, "-s", devices[0], "install", "-r", str(APK)], step="none")
    got = installed_version(adb, devices[0])
    if got != want:
        job.fail(f"폰 설치 확인 실패: 폰 버전 {got or '없음'}, 기대 {want}")
        return
    job.note(f"폰 설치: versionName {got}")


def apk_version() -> str:
    try:
        return APK_STAMP.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def job_install(job: Job) -> None:
    want = app_version()
    if not APK.exists() or apk_version() != want:
        job.note(f"APK 가 {apk_version() or '이전'} 버전이라 {want} 로 앱 빌드부터 함 (배포는 안 함)")
        rc, t0 = build_apk(job)
        if not APK.exists() or APK.stat().st_mtime < t0:
            job.fail(f"앱 빌드 실패 (exit {rc}). 새 APK 없음")
            return
        APK_STAMP.write_text(want, encoding="utf-8")
        job.note("앱 빌드: 새 APK 만듦")
    built = dt.datetime.fromtimestamp(APK.stat().st_mtime)
    job.note(f"설치할 APK: {built:%m-%d %H:%M} 빌드, 앱 버전 {want}")
    install_apk(job, want)


def job_web_build(job: Job) -> None:
    if build_web(job):
        job.note("다음: 02 배포 (02 가 web_app 폴더를 커밋함)")


def build_web(job: Job) -> bool:
    # design/407 - Flutter tests for the web branches (mobile/test/web_*_test.dart) first.
    web_tests = sorted(f"test/{p.name}" for p in (ROOT / "mobile" / "test").glob("web_*_test.dart"))
    if web_tests:
        rc, text = job.run(
            "웹 Flutter 테스트", ["cmd", "/c", r"scripts\flutter_test.cmd", *web_tests], step="flutter_test"
        )
        job.note(f"웹 Flutter 테스트 {len(web_tests)}개 파일: {flutter_tally(text) or f'exit {rc}'}")
        if rc != 0:
            job.fail("웹 Flutter 테스트 실패. 빌드하지 않음")
            return False
    rc, _ = job.run(
        "웹 빌드 + 서버 폴더로 복사", [sys.executable, "scripts/build_web_app.py"], step="web_build"
    )
    if rc != 0:
        job.fail(f"웹 빌드 실패 (exit {rc})")
        return False
    job.note(f"웹 빌드: src/sentence_reading/web_app (버전 {web_app_version()}, 서버가 /app/ 에서 내보냄)")
    out = ROOT / ".cache" / "web_probe"
    rc, _ = job.run(
        "웹 화면 열어 보기 (/app/, API 는 live 로 전달)",
        [sys.executable, "scripts/web_probe.py", "--app", "--out", str(out)],
        step="probe",
    )
    console = Path(str(out) + ".console.txt")
    if rc != 0 or not console.exists():
        job.fail(f"웹 화면 열기 실패 (exit {rc})")
        return False
    s = probe_summary(console.read_text(encoding="utf-8"))
    job.note(f"잡히지 않은 오류 {s['uncaught']}개, 다른 오류 {s['other']}개, 주소가 달라 막힌 요청(CORS) {s['cors']}개")
    job.note("화면: .cache/web_probe.png  콘솔: .cache/web_probe.console.txt")
    if not s["drawn"]:
        job.fail("웹 화면이 90초 안에 그려지지 않음 (빈 화면). 콘솔 파일을 볼 것")
        return False
    if s["uncaught"] or s["other"] or s["cors"]:
        job.fail("웹 화면에 오류가 있음. 콘솔 파일을 볼 것")
        return False
    return True


def commit_web(job: Job, want: str) -> bool:
    """Commit a fresh web_app build so the deploy guard sees a clean tree (design/405)."""
    web_dir = "src/sentence_reading/web_app"
    git = shutil.which("git") or "git"
    changed = subprocess.run(
        [git, "status", "--porcelain", "--", web_dir], cwd=ROOT, capture_output=True, text=True
    ).stdout.strip()
    if not changed:
        return True
    staged = subprocess.run(
        [git, "diff", "--cached", "--name-only"], cwd=ROOT, capture_output=True, text=True
    ).stdout.split()
    others = [f for f in staged if not f.startswith(web_dir + "/")]
    if others:
        job.fail(f"web_app 말고도 커밋 대기 파일 {len(others)}개가 있어 커밋하지 않음. 배포하지 않음")
        return False
    rc, _ = job.run("웹 파일 커밋 준비", [git, "add", "-A", "--", web_dir], step="none")
    if rc != 0:
        job.fail(f"web_app 커밋 준비 실패 (exit {rc}). 배포하지 않음")
        return False
    rc, _ = job.run(
        "웹 파일 커밋",
        ["cmd", "/c", r"scripts\git_commit.cmd", "-Message", f"Web bundle {want} built by click 02"],
        step="none",
    )
    if rc != 0:
        job.fail(f"web_app 커밋 실패 (exit {rc}). 배포하지 않음")
        return False
    job.note(f"웹 파일 커밋: Web bundle {want}")
    return True


def job_selftest(job: Job) -> None:
    rc, text = job.run("파이썬 확인", [sys.executable, "--version"], step="none")
    job.note(f"파이썬: {text.strip()}" if rc == 0 else f"파이썬 확인 실패 (exit {rc})")
    job.note(f"앱 버전: {app_version()}")
    job.note(f"주식 작업: {', '.join(stock_jobs()) or '없음'}")
    usable = _mem.usable_gb()
    job.note(f"지금 쓸 수 있는 메모리 {usable:.1f}GB (PC 몫 {_mem.RESERVE_GB:.0f}GB 뺀 값)")
    job.note(
        f"지금 시작하면: Python 테스트 동시 {_mem.pytest_workers(usable, os.cpu_count() or 4)}개, "
        f"Flutter 테스트 동시 {_mem.flutter_test_workers(usable, os.cpu_count() or 4)}개, "
        f"앱 빌드 최대 {_mem.apk_heap_gb(usable):.1f}GB"
    )
    waits = [
        f"{step} {job.history.need(step):.1f}GB"
        for step in ("pytest", "flutter_test", "web_build", "apk", "ship")
        if job.history.need(step) > usable
    ]
    job.note("지금 시작하면 기다릴 단계: " + (", ".join(waits) if waits else "없음"))


JOBS = {
    "tests": job_tests,
    "ship_install": job_ship_install,
    "selftest": job_selftest,
    "web_build": job_web_build,
    "install": job_install,
}


def main() -> int:
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    if name not in JOBS:
        print(f"unknown job: {name}. choose one of {', '.join(JOBS)}")
        return 2
    # cmd itself can fail lines when memory is gone; a restart without the marker
    # means the job already ended (or reached the deploy), so do nothing.
    if os.environ.get("ASR_CLICK_TRY", "0") != "0" and not (OUT / f"{name}.restart_ok").exists():
        return 0
    label = LABELS[name]
    OUT.mkdir(parents=True, exist_ok=True)
    ctypes.windll.kernel32.SetConsoleTitleW(f"문장읽기 - {label}")

    other = take_lock(name)
    if other:
        print(f"문장읽기 작업 '{other}' 이 이미 실행 중입니다. 끝난 뒤 다시 실행하세요.")
        return 3
    left = _mem.kill_leftovers(PROCS)

    try:
        job = Job(name, label)
        if not job.try_n:
            job.restart_ok.write_text("", encoding="utf-8")
        started = dt.datetime.now()
        job.status(f"실행 중 ({started:%Y-%m-%d %H:%M})")
        job.say(f"문장읽기 - {label}")
        job.say(f"시작 {started:%Y-%m-%d %H:%M:%S}  기록 {job.log.name}")
        if job.try_n:
            job.say(f"[다시 시작 {job.try_n}번째] 메모리가 모자라 이 창의 작업이 꺼졌었습니다. 처음부터 다시 합니다")
        if left:
            job.say(f"지난번 꺼진 창이 남긴 프로그램 {left}개를 정리했습니다")
        if name not in QUICK:
            stock = stock_jobs()
            if stock:
                job.say(f"주식 작업이 실행 중입니다: {', '.join(stock)}. 메모리가 빌 때만 단계를 시작합니다.")
        try:
            JOBS[name](job)
        except MemoryError:
            if job.restart_ok.exists():
                job.status("메모리가 모자라 꺼짐 - 15초 뒤 처음부터 다시 시작")
                job.say("메모리가 모자라 작업이 꺼졌습니다. 15초 뒤 처음부터 다시 합니다")
                job.log.close()
                return 75
            job.fail("작업 중 메모리가 모자라 꺼짐")
        except Exception as e:
            job.fail(f"작업 중 오류: {type(e).__name__}: {e}")
        ended = dt.datetime.now()
        minutes = (ended - started).total_seconds() / 60
        head = "DONE" if job.ok else "FAILED"
        body = [
            f"{head} - {label}",
            f"시작 {started:%Y-%m-%d %H:%M}  끝 {ended:%H:%M}  ({minutes:.0f}분"
            + (f", 그중 메모리 기다림 {job.waited_min:.0f}분)" if job.waited_min >= 1 else ")"),
            *job.lines,
            f"전체 기록: click/out/{name}.log",
        ]
        job.result.write_text("\n".join(body) + "\n", encoding="utf-8")
        job.restart_ok.unlink(missing_ok=True)
        job.say("")
        job.say("=" * 50)
        for row in body:
            job.say(row)
        job.say("=" * 50)
        job.say("창을 닫아도 됩니다.")
        job.log.close()
        try:
            import winsound

            for _ in range(3):
                winsound.MessageBeep(winsound.MB_ICONASTERISK if job.ok else winsound.MB_ICONHAND)
                time.sleep(0.4)
        except Exception:
            pass
        return 0 if job.ok else 1
    finally:
        try:
            if LOCK.read_text(encoding="utf-8").startswith(f"{os.getpid()} "):
                LOCK.unlink()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
