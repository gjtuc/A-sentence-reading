"""design/515 - per-account AI ask prompts and pinned prompt ID, shared across devices.

One JSON object per account (`users/{uid}/ai_prompts/prompts.json`):
`{version: 1, rev: N, updated_at: ISO, prompts: [{id, body, created_at}], pinned_id: str | None}`.
Newer `updated_at` wins so edits, deletes and pin toggles on one device carry to the other.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from typing import Any

from sentence_reading.llm.gcs_sync import (
    download_bytes_generation,
    gcs_client_ready,
    personal_object_name,
    upload_bytes_generation_match,
)
from sentence_reading.llm.reading_spots import _parse_at

__all__ = [
    "clean_payload",
    "get_prompts",
    "put_prompts",
    "reset_memory_for_tests",
]

MAX_PROMPTS = 100
MAX_ID_CHARS = 80
MAX_BODY_CHARS = 2000
MAX_DATE_CHARS = 64
CAS_TRIES = 4
_DIR = "ai_prompts"
_FILE = "prompts.json"

_mem: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean_payload(raw: object) -> dict[str, Any] | None:
    """Validate and normalize a client PUT payload, or return None if invalid."""
    if not isinstance(raw, dict):
        return None
    raw_prompts = raw.get("prompts")
    if not isinstance(raw_prompts, list) or len(raw_prompts) > MAX_PROMPTS:
        return None
    seen: set[str] = set()
    prompts: list[dict[str, str]] = []
    for item in raw_prompts:
        if not isinstance(item, dict):
            return None
        pid = str(item.get("id") or "").strip()
        body = str(item.get("body") or "").strip()
        created = str(item.get("created_at") or "").strip()
        if not pid or len(pid) > MAX_ID_CHARS or not body or len(body) > MAX_BODY_CHARS:
            return None
        if pid in seen:
            continue
        seen.add(pid)
        prompts.append(
            {
                "id": pid,
                "body": body,
                "created_at": created[:MAX_DATE_CHARS] if created else _utc_now_iso(),
            }
        )
    raw_pin = raw.get("pinned_id")
    pinned_id: str | None = None
    if raw_pin is not None:
        if not isinstance(raw_pin, str):
            return None
        pin = raw_pin.strip()
        if pin and pin in seen:
            pinned_id = pin
    raw_at = raw.get("updated_at")
    if raw_at is not None:
        if not isinstance(raw_at, str) or _parse_at(raw_at) is None:
            return None
        updated_at = raw_at.strip()
    else:
        updated_at = _utc_now_iso()
    return {
        "prompts": prompts,
        "pinned_id": pinned_id,
        "updated_at": updated_at,
    }


def _parse_store(raw: bytes | None) -> dict[str, Any] | None:
    if not raw:
        return None
    try:
        store = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(store, dict) or not isinstance(store.get("prompts"), list):
        return None
    cleaned = clean_payload(store)
    if cleaned is None:
        return None
    return {
        "version": 1,
        "rev": int(store.get("rev") or 0),
        **cleaned,
    }


def _should_apply(existing: dict[str, Any] | None, incoming: dict[str, Any]) -> bool:
    if existing is None:
        return True
    old_at = _parse_at(existing.get("updated_at"))
    new_at = _parse_at(incoming.get("updated_at"))
    if old_at is None or new_at is None:
        return True
    return new_at > old_at


def _use_gcs() -> bool:
    return gcs_client_ready()[0]


def get_prompts(uid: str) -> tuple[int, dict[str, Any] | None]:
    """Return (rev, stored_dict) or (0, None) if this account has never synced prompts."""
    if not _use_gcs():
        with _lock:
            existing = _mem.get(uid)
            if existing is None:
                return 0, None
            copy = json.loads(json.dumps(existing))
            return int(copy["rev"]), copy
    name = personal_object_name(_DIR, _FILE)
    raw, _ = download_bytes_generation(name, meter=False) if name else (None, 0)
    store = _parse_store(raw)
    if store is None:
        return 0, None
    return int(store["rev"]), store


def put_prompts(
    uid: str, payload: dict[str, Any]
) -> tuple[str, int, dict[str, Any] | None]:
    """Return (status, rev, latest_store); status is ok / stale / store_failed."""
    if not _use_gcs():
        with _lock:
            existing = _mem.get(uid)
            if not _should_apply(existing, payload):
                assert existing is not None
                return "stale", int(existing["rev"]), json.loads(json.dumps(existing))
            next_rev = (int(existing["rev"]) if existing else 0) + 1
            nxt = {"version": 1, "rev": next_rev, **payload}
            _mem[uid] = json.loads(json.dumps(nxt))
            return "ok", next_rev, nxt
    name = personal_object_name(_DIR, _FILE)
    if not name:
        return "store_failed", 0, None
    for _ in range(CAS_TRIES):
        raw, gen = download_bytes_generation(name, meter=False)
        existing = _parse_store(raw)
        if not _should_apply(existing, payload):
            assert existing is not None
            return "stale", int(existing["rev"]), existing
        next_rev = (int(existing["rev"]) if existing else 0) + 1
        nxt = {"version": 1, "rev": next_rev, **payload}
        data = json.dumps(nxt, ensure_ascii=False).encode("utf-8")
        res = upload_bytes_generation_match(
            name,
            data,
            if_generation_match=gen,
            content_type="application/json",
            meter=False,
        )
        if res == "ok":
            return "ok", next_rev, nxt
        if res != "conflict":
            break
    return "store_failed", 0, None


def reset_memory_for_tests() -> None:
    with _lock:
        _mem.clear()