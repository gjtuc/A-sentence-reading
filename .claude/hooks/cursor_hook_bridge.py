#!/usr/bin/env python3
"""Claude Code hook → existing guard script (written for Cursor hooks).

WHY: the guard logic (stale tree / downgrade deploy / force-push) lives in repo
scripts that speak Cursor's hook JSON ({"command"}, {"tool_input": {"path"}} in,
{"permission": "allow"|"deny"} out). Rather than fork that logic, this bridge
translates Claude Code's hook JSON to the old shape, runs the script unchanged,
and translates the answer back.

Kinds:
  shell    PreToolUse(Bash)   — stdin {"tool_input": {"command"}, "cwd"}
  edit     PreToolUse(Edit…)  — stdin {"tool_name", "tool_input": {"file_path"}}
  session  SessionStart       — script prints {"additional_context": "..."}

Allow = print nothing (so Claude Code's normal permission prompts still apply).
Deny  = hookSpecificOutput.permissionDecision "deny" with the script's message.
Like the old Cursor config (failClosed), a guard that crashes, times out or
prints no JSON denies the matched action instead of silently allowing it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

PROJECT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])

# Claude Code tool name → the name the old Cursor guard expects.
_EDIT_TOOL_NAMES = {
    "Write": "Write",
    "Edit": "StrReplace",
    "MultiEdit": "StrReplace",
    "NotebookEdit": "EditNotebook",
}


def _python(venv_rel: str | None) -> str:
    if venv_rel:
        cand = PROJECT / venv_rel
        if cand.is_file():
            return str(cand)
    return sys.executable or "python"


def _run(script_rel: str, payload: dict, venv_rel: str | None, timeout: float) -> dict | None:
    script = PROJECT / script_rel
    try:
        proc = subprocess.run(
            [_python(venv_rel), str(script)],
            input=json.dumps(payload, ensure_ascii=True).encode("utf-8"),
            capture_output=True,
            cwd=str(PROJECT),
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = proc.stdout.decode("utf-8", errors="replace").strip()
    if not out:
        return None
    # Some guards may print a log line before the JSON; take the last JSON line.
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return None


def _deny(reason: str) -> int:
    sys.stdout.write(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            },
            ensure_ascii=False,
        )
    )
    return 0


def _verdict(result: dict | None, script_rel: str) -> int:
    if result is None:
        return _deny(f"guard {script_rel} gave no answer - blocked (fail closed)")
    if str(result.get("permission", "")).lower() == "deny":
        msg = result.get("agent_message") or result.get("user_message") or "blocked by guard"
        return _deny(str(msg))
    return 0  # allow → stay silent so normal permission prompts still apply


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=("shell", "edit", "session"), required=True)
    ap.add_argument("--script", required=True, help="guard script, relative to repo root")
    ap.add_argument("--match", default="", help="only call the guard when this regex matches")
    ap.add_argument("--venv-python", default=None, help="preferred python, relative to repo root")
    ap.add_argument("--timeout", type=float, default=85.0)
    args = ap.parse_args()

    raw = sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")
    try:
        data = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        data = {}
    tool_input = data.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        tool_input = {}
    cwd = str(data.get("cwd") or PROJECT)

    if args.kind == "session":
        result = _run(args.script, {"cwd": cwd}, args.venv_python, args.timeout)
        ctx = (result or {}).get("additional_context")
        if ctx:
            sys.stdout.write(
                json.dumps(
                    {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": ctx}},
                    ensure_ascii=False,
                )
            )
        return 0

    if args.kind == "shell":
        command = str(tool_input.get("command") or "")
        if args.match and not re.search(args.match, command, re.IGNORECASE):
            return 0
        payload = {"command": command, "cwd": cwd, "working_directory": cwd}
        return _verdict(_run(args.script, payload, args.venv_python, args.timeout), args.script)

    # edit
    path = str(tool_input.get("file_path") or tool_input.get("notebook_path") or tool_input.get("path") or "")
    if not path:
        return 0
    if args.match and not re.search(args.match, path.replace("\\", "/"), re.IGNORECASE):
        return 0
    tool = _EDIT_TOOL_NAMES.get(str(data.get("tool_name") or ""), "Write")
    payload = {"tool_name": tool, "tool_input": {"path": path}, "cwd": cwd}
    return _verdict(_run(args.script, payload, args.venv_python, args.timeout), args.script)


if __name__ == "__main__":
    raise SystemExit(main())
