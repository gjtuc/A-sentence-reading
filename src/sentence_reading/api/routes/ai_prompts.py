"""design/515 - per-account AI ask prompts + pinned prompt sync across devices."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, Body, Request, Response
from fastapi.responses import JSONResponse

from sentence_reading.llm import ai_prompts

router = APIRouter(tags=["ai_prompts"])

_PaidDenied = Callable[[Request], Response | None]
_paid_access_denied: _PaidDenied | None = None


def bind(*, paid_access_denied: _PaidDenied) -> None:
    """Wire app.py auth helper once at startup (avoids circular imports)."""
    global _paid_access_denied
    _paid_access_denied = paid_access_denied


def _fail(status: int, error: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"ok": False, "error": error})


def _gate(request: Request) -> tuple[str | None, Response | None]:
    if _paid_access_denied is not None:
        denied = _paid_access_denied(request)
        if denied is not None:
            return None, denied
    user = getattr(request.state, "auth_user", None)
    uid = getattr(user, "uid", None)
    if not uid:
        return None, _fail(401, "auth_required")
    return str(uid), None


@router.get("/api/ai-prompts")
def ai_prompts_get(request: Request):
    uid, denied = _gate(request)
    if denied is not None:
        return denied
    rev, store = ai_prompts.get_prompts(uid)
    if store is None:
        return {
            "ok": True,
            "rev": 0,
            "has_data": False,
            "prompts": [],
            "pinned_id": None,
            "updated_at": None,
        }
    return {
        "ok": True,
        "rev": rev,
        "has_data": True,
        "prompts": store["prompts"],
        "pinned_id": store["pinned_id"],
        "updated_at": store["updated_at"],
    }


@router.put("/api/ai-prompts")
def ai_prompts_put(request: Request, body: dict = Body(default_factory=dict)):
    uid, denied = _gate(request)
    if denied is not None:
        return denied
    cleaned = ai_prompts.clean_payload(body)
    if cleaned is None:
        return _fail(400, "bad_ai_prompts")
    status, rev, latest = ai_prompts.put_prompts(uid, cleaned)
    if status == "store_failed" or latest is None:
        return _fail(503, "ai_prompts_store_failed")
    return {
        "ok": True,
        "rev": rev,
        "applied": status == "ok",
        "prompts": latest["prompts"],
        "pinned_id": latest["pinned_id"],
        "updated_at": latest["updated_at"],
    }