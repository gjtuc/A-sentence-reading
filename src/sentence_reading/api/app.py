"""
무엇을: 로컬 HTTP — 정적 UI + status/mock/ingest(+debone·vision OCR 라우터·제목 캐시).
왜: 브라우저에서 Immersive식 문장 패널을 바로 검증한다.
다음에: 세션 LRU·caption 보강.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import threading
import tempfile
import uuid
import urllib.parse
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from sentence_reading.cache.paper_cache import (
    attach_source_file,
    backfill_references_from_source_pdf,
    delete_cached_paper,
    find_cached_by_text,
    get_index_entry,
    get_source_path,
    list_cached_papers,
    load_cached_session,
    patch_index_entry,
    save_paper_session,
)
from sentence_reading.docx import extract as docx_extract
from sentence_reading.llm.auth_accounts import (
    get_user_record,
    link_provider,
    lookup_uid,
    normalize_email,
    public_user_with_providers,
    pull_accounts_from_gcs,
    resolve_or_create,
    unlink_provider,
    verify_password,
)
from sentence_reading.llm.auth_google import (
    COOKIE_NAME,
    SESSION_MAX_AGE_SEC,
    AuthUser,
    auth_client_id,
    auth_enabled,
    auth_status_fields,
    cookie_secure,
    email_auth_enabled,
    email_password_auth_enabled,
    gcs_uid_scope,
    issue_oauth_state,
    mobile_kakao_deep_link,
    mobile_magic_deep_link,
    MOBILE_GOOGLE_DEEP_LINK,
    issue_session_token,
    parse_oauth_state,
    parse_session_token,
    reset_gcs_uid,
    set_gcs_uid,
    verify_google_id_token,
)
from sentence_reading.llm.shadowing_practice import shadowing_practice_enabled
from sentence_reading.llm.practice_grooming import practice_grooming_enabled
from sentence_reading.llm.practice_rate_bias import practice_rate_bias_enabled
from sentence_reading.llm.practice_cycle_evidence import (
    practice_cycle_evidence_enabled,
)
from sentence_reading.llm.login_required import (
    is_login_public_path,
    login_required_enabled,
)
from sentence_reading.llm.access_gate import (
    access_gate_cache_status,
    access_gate_enabled,
    access_gate_ttl_seconds,
    invite_ttl_seconds,
    redeem_max_attempts,
    redeem_window_seconds,
    decide_access,
    list_events,
    list_open_invite_meta,
    list_pending,
    mint_invite_code,
    public_access_view,
    redeem_invite,
    refresh_access_gate_from_gcs,
    user_may_use_paid,
)
from sentence_reading.llm.auth_kakao import (
    exchange_code as kakao_exchange_code,
    kakao_authorize_url,
    kakao_enabled,
)
from sentence_reading.llm.debone import DeboneResult, debone_sentences
from sentence_reading.llm.env import (
    azure_document_intelligence_available,
    gemini_available,
    load_asr_env,
    translate_available,
    translate_backend,
    translate_gemini_post,
)
from sentence_reading.llm.translate_google import google_translate_available
from sentence_reading.llm.translate_section import translate_worker_count
from sentence_reading.llm.richtext import plain_text
from sentence_reading.llm.gcs_sync import gcs_status
from sentence_reading.llm.notes_gcs import (
    download_notes_store,
    empty_notes_store,
    push_notes_store,

    wipe_notes_store,
    refuse_notes_push_if_local_sot,
)
from sentence_reading.llm.bookmarks_gcs import (
    download_bookmarks_store,
    wipe_bookmarks_store,
    refuse_bookmarks_push_if_local_sot,
    empty_bookmarks_store,
    push_bookmarks_store,
)
from sentence_reading.llm.practice_gcs import (
    download_focus_store,
    download_skill_store,
    empty_focus_store,
    empty_skill_store,
    push_focus_store,
    push_skill_store,
)
from sentence_reading.llm.annotations_gcs import (
    download_annotations_store,
    wipe_annotations_store,
    refuse_annotations_push_if_local_sot,
    empty_annotations_store,
    push_annotations_store,
)
from sentence_reading.llm.mobile_apk_gcs import (
    iter_mobile_apk_chunks,
    mobile_apk_ready,
)
from sentence_reading.llm.voice_gcs import (
    VOICE_BLOB_KEY_MAX,
    VOICE_BLOB_MAX_BYTES,
    download_voice_blob,
    upload_voice_blob,
)
from sentence_reading.llm.tts import tts_available
from sentence_reading.llm.tts_speak_policy import speak_norm_version
from sentence_reading.llm.practice_skill import (
    practice_skill_enabled,
    practice_stt_cloud_enabled,
    sample_row_enabled,
)
from sentence_reading.llm.practice_skill_evidence import (
    practice_skill_evidence_enabled,
)
from sentence_reading.llm.typography import PIPELINE_VERSION, normalize_scientific_glyphs
from sentence_reading.cite_refs import repair_dollar_cite_artifacts
from sentence_reading.llm.vision_ocr import recover_pdf_text
from sentence_reading.analysis_fingerprint import analysis_fingerprint
from sentence_reading.pdf.equations import attach_equations
from sentence_reading.models import Figure, PaperSession, Sentence, build_mock_session
from sentence_reading.pdf import extract as pdf_extract
from sentence_reading.pdf.sentences import (
    split_into_sentences,
    split_into_sentences_detailed,
)

# WHY: static은 패키지 옆 — setuptools package-data와 개발 모드 모두에서 찾기 쉽게.
_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

_MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # design/460
_SESSIONS: dict[str, PaperSession] = {}
# design/129 — bind open session → cache_id so figure window can read PNGs from disk
# without trusting client-supplied paths. Same LRU eviction as _SESSIONS.
_SESSION_CACHE_IDS: dict[str, str] = {}
_JOBS: dict[str, dict] = {}
# design/99 — one open backfill per cache_id (mobile poll must not stack tasks).
_OPEN_TRANSLATE_BACKFILL_INFLIGHT: set[str] = set()

load_asr_env()


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    # design/138 — do not register Windows local uvicorn autostart on boot.
    # Best-effort: clear leftover Ensure Server task from older installs.
    try:
        from sentence_reading.autostart import unregister_task

        unregister_task(quiet=True)
    except Exception:
        pass
    try:
        pull_accounts_from_gcs()
    except Exception:
        pass
    try:
        # WHY: invite/events/redeem must load shared truth on boot (design/69)
        from sentence_reading.llm.access_gate import refresh_access_gate_from_gcs

        refresh_access_gate_from_gcs()
    except Exception:
        pass
    # design/168e — background sweeper for lease-expired zombies.
    sweeper_task = None
    rotate_task = None
    try:
        from sentence_reading.llm.ingest_stall import sweeper_interval_sec

        if sweeper_interval_sec() > 0:
            sweeper_task = asyncio.create_task(_ingest_sweeper_loop())
    except Exception:
        sweeper_task = None
    # design/169g phase 6 — evidence/ops 7d retention rotate
    try:
        rotate_task = asyncio.create_task(_evidence_rotate_loop())
    except Exception:
        rotate_task = None
    # design/184 — ingest intermediate artifact TTL purge
    artifact_ttl_task = None
    try:
        from sentence_reading.llm.ingest_artifact_ttl import (
            artifact_ttl_enabled,
            purge_interval_sec,
        )

        if artifact_ttl_enabled() and purge_interval_sec() > 0:
            artifact_ttl_task = asyncio.create_task(_ingest_artifact_ttl_loop())
    except Exception:
        artifact_ttl_task = None
    # design/186 — transfer_packs TTL purge (independent of ASR_TRANSFER_PACK kill)
    transfer_pack_ttl_task = None
    try:
        from sentence_reading.llm.transfer_pack_ttl import (
            purge_enabled as transfer_pack_ttl_enabled,
            purge_interval_sec as transfer_pack_purge_interval_sec,
        )

        if transfer_pack_ttl_enabled() and transfer_pack_purge_interval_sec() > 0:
            transfer_pack_ttl_task = asyncio.create_task(_transfer_pack_ttl_loop())
    except Exception:
        transfer_pack_ttl_task = None
    # design/185 leftovers — abandon un-acked pending handoffs
    handoff_abandon_task = None
    try:
        from sentence_reading.llm.paper_handoff import (
            abandon_purge_interval_sec,
            abandon_ttl_enabled,
        )

        if abandon_ttl_enabled() and abandon_purge_interval_sec() > 0:
            handoff_abandon_task = asyncio.create_task(_paper_handoff_abandon_loop())
    except Exception:
        handoff_abandon_task = None
    # design/395 — the instance can start from zero; load the phoneme model now.
    if _hear_preload_on_boot():
        threading.Thread(target=_preload_hear, name="hear-preload", daemon=True).start()
    try:
        yield
    finally:
        for task in (
            sweeper_task,
            rotate_task,
            artifact_ttl_task,
            transfer_pack_ttl_task,
            handoff_abandon_task,
        ):
            if task is None:
                continue
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass


app = FastAPI(
    title="A-sentence-reading",
    version="0.3.526",
    description="One-sentence PDF/DOCX reader with Gemini debone, vision OCR, Cloud TTS.",
    lifespan=_lifespan,
)


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception):
    """design/169d — evidence breadcrumb for unhandled server errors (no paper text)."""
    from fastapi.exception_handlers import (
        http_exception_handler,
        request_validation_exception_handler,
    )
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse as _JR
    from starlette.exceptions import HTTPException as StarletteHTTPException

    if isinstance(exc, StarletteHTTPException):
        return await http_exception_handler(request, exc)
    if isinstance(exc, RequestValidationError):
        return await request_validation_exception_handler(request, exc)
    try:
        from sentence_reading.llm import evidence_bus as eb

        path = str(request.url.path or "/")[:120]
        name = type(exc).__name__
        et = re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()
        et = re.sub(r"[^a-z0-9_]", "", et)[:64] or "exc"
        if not re.match(r"^[a-z]", et):
            et = "exc"
        route = path if re.match(r"^/[A-Za-z0-9_/\-{}]*$", path) else "unknown"
        eb.emit(
            "server_handler_fail",
            severity="error",
            route=route,
            details={"exc_type": et},
            ok=False,
            code="server_handler_fail",
            message=str(exc)[:200],
        )
    except Exception:  # noqa: BLE001
        pass
    return _JR(
        status_code=500,
        content={
            "ok": False,
            "error": "internal_error",
            "message": "요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.",
        },
    )


class _GcsUidMiddleware(BaseHTTPMiddleware):
    """쿠키 세션 → GCS UID + design/83 login-required gate.

    WHY gate lives here (not a second middleware): Starlette runs the *last*
    added middleware outermost; auth_user must already be set before we decide
    401. EDGE: auth not configured → do not lock the whole app (local mock).
    """

    async def dispatch(self, request: Request, call_next):
        user = parse_session_token(request.cookies.get(COOKIE_NAME))
        request.state.auth_user = user
        set_gcs_uid(user.uid if user else None)
        try:
            # design/83 — identity lock before invite/cost gate (67).
            if (
                login_required_enabled()
                and auth_enabled()
                and user is None
                and not is_login_public_path(request.url.path)
            ):
                path = request.url.path or "/"
                if path.startswith("/api/"):
                    # design/219 — always breadcrumb TTS gate denials (overkill OK).
                    try:
                        from sentence_reading.llm import evidence_bus as eb

                        p = path if len(path) <= 120 else path[:120]
                        if p.startswith("/api/tts"):
                            eb.emit(
                                "login_gate_deny",
                                severity="error",
                                route=p,
                                ok=False,
                                code="auth_required",
                                message="login_required_tts",
                                details={"gate": "login_required"},
                            )
                    except Exception:  # noqa: BLE001
                        pass
                    # FAIL-CLOSED: never return a fake-ok body for protected APIs.
                    return JSONResponse(
                        status_code=401,
                        content={
                            "ok": False,
                            "error": "auth_required",
                            "message": "로그인 후 이용해 주세요.",
                        },
                    )
                # Non-API pages (veil, docs, …) → send browser to login shell.
                return RedirectResponse(url="/", status_code=302)
            return await call_next(request)
        finally:
            reset_gcs_uid()


app.add_middleware(_GcsUidMiddleware)


from sentence_reading.api.deps import is_admin_user as _is_admin_user
from sentence_reading.api.deps import paid_access_denied as _paid_access_denied
from sentence_reading.api.deps import request_user as _request_user


from sentence_reading.api.figure_edit import register_figure_edit_routes

register_figure_edit_routes(app, paid_access_denied=_paid_access_denied)


def _want_shadowing_chunks(request: Request) -> bool:
    """Client opt-in (design/80). Body/query only as boolean flag — never trust user_id."""
    q = (request.query_params.get("shadowing_practice") or "").strip().lower()
    if q in ("1", "true", "yes", "on"):
        return True
    return False


def _want_queue(request: Request) -> bool:
    """design/493 — client asks the server to hold the upload in the owner's queue."""
    q = (request.query_params.get("queue") or "").strip().lower()
    return q in ("1", "true", "yes", "on")


def _ingest_server_queue_on() -> bool:
    from sentence_reading.llm import ingest_queue as iq

    return iq.server_queue_enabled()


def _want_translate(request: Request) -> bool:
    """Client opt-in for Gemini KO work (design/99).

    Query absent → True (web always-translate compat).
    Explicit 0/false/off → False. Explicit 1/true/on → True.
    """
    if "translate" not in request.query_params:
        return True
    q = (request.query_params.get("translate") or "").strip().lower()
    if q in ("0", "false", "no", "off"):
        return False
    if q in ("1", "true", "yes", "on"):
        return True
    return True


def _is_translate_poll(request: Request) -> bool:
    """Mobile translate refresh — reload GCS session only; do not spawn backfill."""
    q = (request.query_params.get("poll") or "").strip().lower()
    return q in ("1", "true", "yes", "on")


def _spawn_open_translate_backfill(
    cache_id: str,
    *,
    kind: str,
    doc_role: str,
) -> bool:
    """Start at most one in-flight open backfill per cache_id. Returns True if spawned."""
    cid = (cache_id or "").strip()
    if not cid or cid in _OPEN_TRANSLATE_BACKFILL_INFLIGHT:
        return False
    _OPEN_TRANSLATE_BACKFILL_INFLIGHT.add(cid)
    asyncio.create_task(
        _open_translate_backfill_task(
            cid,
            kind=kind,
            doc_role=doc_role,
        )
    )
    return True


def _ingest_rate_limited(request: Request, action: str) -> JSONResponse | None:
    """
    design/73 — per-uid call-count limit for upload/ingest actions.
    Returns 429 JSON or None. Never trusts body user_id.
    """
    from sentence_reading.llm import ingest_rate_limit as irl

    user = _request_user(request)
    # EDGE: unauthenticated → shared anon bucket (blunt spam without opening uid forge).
    # WHY length≥6: sanitize_uid charset/length invariant.
    uid = user.uid if user is not None else "anon_unauth"
    try:
        irl.check_and_record(uid, action)
    except ValueError as exc:
        code = str(exc)
        if code == "auth_required":
            return JSONResponse(
                status_code=401,
                content={
                    "ok": False,
                    "error": "auth_required",
                    "message": "로그인이 필요합니다.",
                },
            )
        # Product copy: explicit, not advisory / investment language.
        return JSONResponse(
            status_code=429,
            content={
                "ok": False,
                "error": "rate_limited",
                "message": "요청이 너무 많습니다.",
            },
        )
    return None


def _persist_job(job_id: str, job: dict, *, force: bool = False) -> None:
    """design/71 — mirror job to users/{uid}/ingest_jobs when GCS is on."""
    from sentence_reading.llm import ingest_jobs_gcs as ij
    from sentence_reading.llm import ops_events as oev

    # design/132 — after wipe, never recreate GCS job from a discarded memory stub.
    if job.get("_discarded"):
        return
    reason = ij.push_job_reason(job, force=force)
    if reason == "throttle":
        oev.emit(
            "ingest_gcs_skip",
            trace_id=str(job.get("trace_id") or ""),
            job_id=job_id,
            owner_uid=str(job.get("owner_uid") or ""),
            content_hash=str(job.get("content_hash") or ""),
            stage=str(job.get("stage") or ""),
            percent=int(job.get("percent") or 0),
            details={
                "reason": reason,
                "percent": int(job.get("percent") or 0),
                "stage": str(job.get("stage") or "")[:40],
            },
        )
        return
    try:
        ok = ij.save_ingest_job(job_id, job)
    except Exception as exc:  # noqa: BLE001
        # WHY: fail-soft — local poll still works on the worker instance.
        log = __import__("logging").getLogger("sentence_reading.api")
        log.warning("ingest job gcs push failed %s: %s", job_id, exc)
        oev.emit(
            "ingest_gcs_push",
            trace_id=str(job.get("trace_id") or ""),
            job_id=job_id,
            owner_uid=str(job.get("owner_uid") or ""),
            content_hash=str(job.get("content_hash") or ""),
            stage=str(job.get("stage") or ""),
            percent=int(job.get("percent") or 0),
            details={"ok": False, "reason": reason},
        )
        return
    oev.emit(
        "ingest_gcs_push",
        trace_id=str(job.get("trace_id") or ""),
        job_id=job_id,
        owner_uid=str(job.get("owner_uid") or ""),
        content_hash=str(job.get("content_hash") or ""),
        stage=str(job.get("stage") or ""),
        percent=int(job.get("percent") or 0),
        details={"ok": bool(ok), "reason": reason},
    )


class IngestCancelled(Exception):
    """design/132 — cooperative abort before library publish (not a user error row)."""


def _ingest_cancel_enabled() -> bool:
    """Kill switch: ASR_INGEST_CANCEL=0 disables cancel endpoints + status flag."""
    v = (os.environ.get("ASR_INGEST_CANCEL") or "1").strip().lower()
    return v not in ("0", "false", "off", "no")


def _ingest_upload_hang_enabled() -> bool:
    """design/134 — kill: ASR_INGEST_UPLOAD_HANG=0 disables client hang begin."""
    v = (os.environ.get("ASR_INGEST_UPLOAD_HANG") or "1").strip().lower()
    return v not in ("0", "false", "off", "no")


def _cover_as_figure_enabled() -> bool:
    """design/135 — kill: ASR_COVER_AS_FIGURE=0 skips title-page cover slot."""
    from sentence_reading.pdf.extract import cover_as_figure_enabled

    return cover_as_figure_enabled()


def _strip_adjacent_enabled() -> bool:
    """design/136 — kill: ASR_STRIP_ADJACENT=0 keeps whole PDF (no trim/fail)."""
    from sentence_reading.pdf.adjacent_articles import strip_adjacent_enabled

    return strip_adjacent_enabled()


def _split_caption_lumps_enabled() -> bool:
    """design/137 — kill: ASR_SPLIT_CAPTION_LUMPS=0 keeps pre-137 lump behavior."""
    from sentence_reading.pdf.caption_lumps import split_caption_lumps_enabled

    return split_caption_lumps_enabled()


def _mobile_apk_url(*, request: Request | None = None) -> str | None:
    """design/161 — APK download URL for settings row (Cloud Run proxy when bucket is private)."""
    raw = (os.environ.get("ASR_MOBILE_APK_URL") or "").strip()
    if raw:
        return raw
    base = (os.environ.get("ASR_CLOUD_RUN_URL") or "").strip().rstrip("/")
    if not base and request is not None:
        base = str(request.base_url).rstrip("/")
    if base:
        return f"{base}/api/mobile/apk"
    return None


def _helper_store_url() -> str | None:
    """design/497 — the helper's Microsoft Store page once it is listed."""
    try:
        from sentence_reading.llm.mobile_apk_gcs import helper_store_url

        return helper_store_url()
    except Exception:
        return None


def _helper_download_url(*, request: Request | None = None) -> str | None:
    """design/495 — PC helper download for the settings guide."""
    base = (os.environ.get("ASR_CLOUD_RUN_URL") or "").strip().rstrip("/")
    if not base and request is not None:
        base = str(request.base_url).rstrip("/")
    return f"{base}/api/helper/download" if base else None


def _fig_ref_hints_enabled() -> bool:
    """design/139 — kill: ASR_FIG_REF_HINTS=0 hides Fig./Scheme/Table chips (app+web)."""
    v = (os.environ.get("ASR_FIG_REF_HINTS") or "1").strip().lower()
    return v not in ("0", "false", "off", "no")



def _ingest_artifact_ttl_status_fields() -> dict:
    """design/184 — status advertisement for intermediate blob TTL."""
    try:
        from sentence_reading.llm.ingest_artifact_ttl import (
            artifact_ttl_dry_run,
            artifact_ttl_enabled,
            terminal_ttl_hours,
        )

        return {
            "ingest_artifact_ttl": artifact_ttl_enabled(),
            "ingest_artifact_ttl_hours": terminal_ttl_hours(),
            "ingest_artifact_ttl_dry_run": artifact_ttl_dry_run(),
        }
    except Exception:
        return {
            "ingest_artifact_ttl": False,
            "ingest_artifact_ttl_hours": 0,
            "ingest_artifact_ttl_dry_run": False,
        }




def _user_artifacts_local_sot_status_fields() -> dict:
    """design/187 — bookmarks/annotations/shadowing/notes device SoT."""
    try:
        from sentence_reading.llm.user_artifacts_local_sot import status_fields
        return status_fields()
    except Exception:
        return {
            "bookmarks_local_sot": False,
            "annotations_local_sot": False,
            "shadowing_local_sot": False,
            "notes_local_sot": False,
        }


def _paper_local_sot_status_fields() -> dict:
    """design/185 — local paper SoT rollout advertisement."""
    try:
        from sentence_reading.llm.paper_local_sot import status_fields

        return status_fields()
    except Exception:
        return {
            "paper_local_sot": False,
            "paper_local_sot_phase": 0,
            "paper_disk_store": False,
        }


def _enrich_after_handoff_enabled() -> bool:
    """design/194 — KO + shadowing after device handoff (paper-only ingest)."""
    try:
        from sentence_reading.llm.paper_local_sot import paper_local_sot_enabled

        return bool(paper_local_sot_enabled())
    except Exception:
        return False


def _transfer_pack_status_fields() -> dict:
    """design/186 — device transfer pack advertisement."""
    try:
        from sentence_reading.llm.transfer_pack_gcs import status_fields

        return status_fields()
    except Exception:
        return {
            "transfer_pack": False,
            "transfer_pack_ttl": False,
            "transfer_pack_ttl_hours": 0,
            "transfer_pack_max_bytes": 0,
            "transfer_pack_max_active": 0,
            "transfer_pack_piece_max": 0,
        }


def _reader_layout_auto_enabled() -> bool:
    """design/183 — kill: ASR_READER_LAYOUT_AUTO=0 keeps legacy always-split open."""
    v = (os.environ.get("ASR_READER_LAYOUT_AUTO") or "1").strip().lower()
    return v not in ("0", "false", "off", "no")


def _mobile_cite_ref_panel_enabled() -> bool:
    """design/148 — kill: ASR_MOBILE_CITE_REF_PANEL=0 hides mobile References panel."""
    v = (os.environ.get("ASR_MOBILE_CITE_REF_PANEL") or "1").strip().lower()
    return v not in ("0", "false", "off", "no")


def _mobile_this_paper_panel_enabled() -> bool:
    """design/157 — kill: ASR_MOBILE_THIS_PAPER_PANEL=0 hides Title '이 논문' panel."""
    if not _mobile_cite_ref_panel_enabled():
        return False
    v = (os.environ.get("ASR_MOBILE_THIS_PAPER_PANEL") or "1").strip().lower()
    return v not in ("0", "false", "off", "no")


def _figure_caption_in_image_enabled() -> bool:
    """design/149 — kill: ASR_FIGURE_CAPTION_IN_IMAGE=0 shows under-image caption Text."""
    v = (os.environ.get("ASR_FIGURE_CAPTION_IN_IMAGE") or "1").strip().lower()
    return v not in ("0", "false", "off", "no")


def _sentence_notes_keyboard_enabled() -> bool:
    """design/142 — keyboard 듣고 적기 notes; default OFF. ASR_SENTENCE_NOTES_KEYBOARD=1 restores."""
    v = (os.environ.get("ASR_SENTENCE_NOTES_KEYBOARD") or "0").strip().lower()
    return v in ("1", "true", "on", "yes")


def _paper_retention_status_fields() -> dict:
    from sentence_reading.llm.paper_retention import (
        EXTEND_DAYS,
        READING_GRACE_DAYS,
        RETENTION_DAYS,
        WARN_DAYS,
        retention_enabled,
    )

    on = retention_enabled()
    return {
        "paper_retention": on,
        "mobile_paper_retention": on,
        "paper_retention_days": RETENTION_DAYS if on else 0,
        "paper_retention_warn_days": WARN_DAYS if on else 0,
        "paper_retention_extend_days": EXTEND_DAYS if on else 0,
        "paper_retention_reading_grace_days": READING_GRACE_DAYS if on else 0,
        **_paper_unclaimed_status_fields(),
    }


def _paper_unclaimed_status_fields() -> dict:
    from sentence_reading.llm.paper_handoff import unclaimed_days, unclaimed_purge_enabled

    on = unclaimed_purge_enabled()
    return {
        "paper_unclaimed_purge": on,
        "paper_unclaimed_days": unclaimed_days() if on else 0,
    }


def _paper_retention_maybe_grace(cache_id: str) -> JSONResponse | None:
    """design/144 — migrate · reading grace · fail-closed expired open."""
    from sentence_reading.llm.paper_retention import (
        apply_reading_grace,
        ensure_entry_retention,
        is_expired,
        retention_enabled,
    )

    if not retention_enabled():
        return None
    cid = (cache_id or "").strip()
    entry = get_index_entry(cid)
    if not entry:
        return None
    row = ensure_entry_retention(entry)
    if row.get("expires_at") and row.get("expires_at") != entry.get("expires_at"):
        patch_index_entry(cid, {"expires_at": row.get("expires_at")})
        entry = row
    if not is_expired(entry):
        return None
    graced, changed = apply_reading_grace(entry)
    if changed:
        patch_index_entry(
            cid,
            {
                "expires_at": graced.get("expires_at"),
                "reading_grace_from": graced.get("reading_grace_from"),
            },
        )
        entry = graced
    if is_expired(entry):
        delete_cached_paper(cache_id=cid)
        return JSONResponse(
            status_code=410,
            content={
                "ok": False,
                "error": "retention_expired",
                "message": "보관 기한이 지나 삭제되었습니다.",
            },
        )
    return None


def _paper_retention_grace_for_session(session_id: str) -> None:
    """Reading heartbeat — extend +3d when expiry hits mid-session (design/144)."""
    from sentence_reading.llm.paper_retention import (
        apply_reading_grace,
        ensure_entry_retention,
        is_expired,
        retention_enabled,
    )

    if not retention_enabled():
        return
    cid = (_SESSION_CACHE_IDS.get(session_id) or "").strip()
    if not cid:
        return
    entry = get_index_entry(cid)
    if not entry:
        return
    row = ensure_entry_retention(entry)
    if not is_expired(row):
        return
    graced, changed = apply_reading_grace(row)
    if changed:
        patch_index_entry(
            cid,
            {
                "expires_at": graced.get("expires_at"),
                "reading_grace_from": graced.get("reading_grace_from"),
            },
        )


def _ingest_hang_stall_seconds() -> int:
    """design/134 — no-progress stall; default 180. Clamp for safety (E2E may use 8)."""
    raw = (os.environ.get("ASR_INGEST_HANG_STALL_SEC") or "180").strip()
    try:
        n = int(raw)
    except ValueError:
        return 180
    # EDGE: refuse absurd values that would disable hang or DoS UX.
    if n < 5:
        return 5
    if n > 3600:
        return 3600
    return n


# Stages at/after first library publish — cancel refuses; job finishes.
_INGEST_CANCEL_TOO_LATE_STAGES = frozenset(
    {
        "ready",
        "translate",
        "save",
        "shadowing_chunks",
        "done",
    }
)


def _ingest_job_too_late_to_cancel(job: dict) -> bool:
    """True when paper is (about to be) in the library — product: let it finish."""
    # Terminal failure is not "too late to finish" — caller should 404 (nothing left).
    if job.get("done") and job.get("error"):
        return False
    if job.get("done"):
        return True
    stage = str(job.get("stage") or "").strip()
    if stage in _INGEST_CANCEL_TOO_LATE_STAGES:
        return True
    result = job.get("result") if isinstance(job.get("result"), dict) else {}
    if str(result.get("cache_id") or "").strip():
        return True
    return False


def _wipe_ingest_artifacts(job_id: str, *, owner_uid: str, filename: str = "") -> None:
    """
    design/132 — discard job + source + resume payload. No cancelled library row.
    WHY: cancel must not leave reclaimable blobs that restart processing.
    """
    from sentence_reading.llm import ingest_jobs_gcs as ij

    uid = (owner_uid or "").strip()
    jid = (job_id or "").strip()
    if not uid or not jid:
        return
    fn = (filename or "").lower()
    suffixes = [".docx", ".pdf"] if fn.endswith(".docx") else [".pdf", ".docx"]
    for suf in suffixes:
        try:
            ij.delete_ingest_upload(jid, owner_uid=uid, suffix=suf)
        except Exception:  # noqa: BLE001
            pass
    try:
        ij.delete_ingest_payload(jid, owner_uid=uid)
    except Exception:  # noqa: BLE001
        pass
    try:
        ij.delete_ingest_job(jid, owner_uid=uid)
    except Exception:  # noqa: BLE001
        pass
    mem = _JOBS.pop(jid, None)
    if mem is not None:
        mem["_discarded"] = True
        mem["cancel_requested"] = True


def _ensure_ingest_not_cancelled(job_id: str) -> None:
    """Raise when the owner cancelled before ready — stops further Gemini/cache work."""
    job = _JOBS.get(job_id)
    if job is not None and job.get("cancel_requested") and not job.get("_discarded"):
        # EDGE: if somehow past ready, ignore flag (cancel API already refused).
        if not _ingest_job_too_late_to_cancel(job):
            raise IngestCancelled()


def _job_trace_id(job_id: str) -> str:
    """design/169g phase 5 — job.trace_id for evidence join (empty if unknown)."""
    return str((_JOBS.get(job_id) or {}).get("trace_id") or "")


def _job_set(
    job_id: str,
    *,
    percent: int,
    stage: str,
    message: str = "",
    cursor: dict | None = None,
    force_persist: bool = False,
) -> None:
    from sentence_reading.llm import ops_events as oev

    job = _JOBS.get(job_id)
    if not job or job.get("_discarded"):
        raise IngestCancelled()
    # design/169k K3 — cooperative abort after terminal fail (zombie worker).
    if job.get("done"):
        if job.get("error"):
            raise IngestCancelled()
        return
    # WHY: cooperative cancel — progress ticks become abort points between stages.
    if job.get("cancel_requested") and not _ingest_job_too_late_to_cancel(job):
        raise IngestCancelled()
    prev_stage = str(job.get("stage") or "")
    job["percent"] = max(0, min(100, int(percent)))
    job["stage"] = stage
    if message:
        job["message"] = message
    # design/168e — progress clock for translate stall detector.
    try:
        from sentence_reading.llm.ingest_stall import note_job_progress

        note_job_progress(
            job,
            percent=int(job.get("percent") or 0),
            message=str(job.get("message") or ""),
        )
    except Exception:  # noqa: BLE001
        pass
    if prev_stage != stage:
        oev.emit(
            "ingest_phase_transition",
            trace_id=str(job.get("trace_id") or ""),
            job_id=job_id,
            owner_uid=str(job.get("owner_uid") or ""),
            content_hash=str(job.get("content_hash") or ""),
            stage=stage,
            percent=int(job.get("percent") or 0),
            message=str(job.get("message") or ""),
            details={"prev_stage": prev_stage[:40]},
        )
    # design/169g phase 3 — server-side progress clock (sample: stage change or %5)
    try:
        pct_now = int(job.get("percent") or 0)
        if prev_stage != stage or pct_now % 5 == 0:
            import hashlib

            from sentence_reading.llm import evidence_bus as eb

            msg = str(job.get("message") or "")
            mh = "h_" + hashlib.sha256(msg.encode("utf-8")).hexdigest()[:12]
            eb.emit(
                "progress_view",
                source="server",
                severity="sample",
                trace_id=str(job.get("trace_id") or ""),
                job_id=job_id,
                cache_id=str(job.get("cache_id") or "")[:32],
                owner_uid=str(job.get("owner_uid") or ""),
                stage=str(stage or "")[:64],
                percent=pct_now,
                details={
                    "view_side": "server",
                    "msg_hash": mh,
                    "msg_len": min(len(msg), 1_000_000),
                },
                ok=True,
                code="progress_view",
            )
            # design/286 — progress after terminal (cross-instance false kill / zombie).
            try:
                from sentence_reading.llm import ingest_jobs_gcs as ij286
                from sentence_reading.llm import ingest_lease_obs as ilo286

                uid286 = str(job.get("owner_uid") or "")
                if not job.get("_post_terminal_progress_emitted"):
                    gcs286 = (
                        ij286.load_ingest_job(job_id, owner_uid=uid286) or {}
                        if uid286
                        else {}
                    )
                    gcs_terminal = isinstance(gcs286, dict) and bool(
                        gcs286.get("error")
                        or (
                            gcs286.get("done")
                            and str(gcs286.get("stage") or "") == "error"
                        )
                    )
                    mem_soft_terminal = bool(job.get("error")) and not job.get("done")
                    if (gcs_terminal and not job.get("error")) or mem_soft_terminal:
                        job["_post_terminal_progress_emitted"] = True
                        ilo286.emit_dual(
                            "post_terminal_ingest_progress",
                            job_id=job_id,
                            severity="consistency",
                            percent=pct_now,
                            stage=str(stage or "")[:40],
                            details={
                                "after_terminal": 1,
                                "percent": pct_now,
                                "gcs_terminal": 1 if gcs_terminal else 0,
                                "mem_soft_terminal": 1 if mem_soft_terminal else 0,
                            },
                            ok=False,
                            code="zombie_progress",
                            **ilo286.job_ids(job),
                        )
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass
    # design/110 — stamp resume envelope (no paper text); skip wired later.
    from sentence_reading.llm import ingest_jobs_gcs as ij

    ij.stamp_checkpoint_on_job(
        job,
        pipeline_version=PIPELINE_VERSION,
        cursor=cursor,
    )
    ij.stamp_ingest_phase(job)
    _persist_job(job_id, job, force=force_persist)


def _job_publish_partial(job_id: str, data: dict, *, message: str = "") -> None:
    """
    design/45 — done 전에 세션을 열어 읽기 시작.
    job["result"] 만 갱신 (done=False 유지).
    """
    job = _JOBS.get(job_id)
    if not job or job.get("done") or job.get("_discarded"):
        return
    if job.get("cancel_requested") and not _ingest_job_too_late_to_cancel(job):
        raise IngestCancelled()
    payload = dict(data)
    payload["ok"] = True
    payload["translate_pending"] = True
    job["result"] = payload
    if message:
        job["message"] = message
    # design/168e — partial publish during translate must refresh stall clock.
    try:
        from sentence_reading.llm.ingest_stall import note_job_progress

        note_job_progress(
            job,
            percent=int(job.get("percent") or 0),
            message=str(job.get("message") or ""),
        )
    except Exception:  # noqa: BLE001
        pass
    from sentence_reading.llm import ingest_jobs_gcs as ij

    ij.stamp_ingest_phase(job)
    _persist_job(job_id, job, force=True)
    # design/168b — T8 log-only when index still claims ok while job not done.
    try:
        from sentence_reading.cache.paper_cache import get_index_entry
        from sentence_reading.llm.ingest_integrity import (
            check_partial_vs_status,
            emit_violations,
        )

        cache_id = str(payload.get("cache_id") or "").strip()
        status = "ok"
        if cache_id:
            entry = get_index_entry(cache_id)
            if isinstance(entry, dict) and entry.get("ingest_status"):
                status = str(entry.get("ingest_status") or "ok")
        emit_violations(
            check_partial_vs_status(job_done=False, ingest_status=status),
            trace_id=str(job.get("trace_id") or ""),
            job_id=job_id,
            cache_id=cache_id,
            owner_uid=str(job.get("owner_uid") or ""),
            content_hash=str(job.get("content_hash") or ""),
            stage=str(job.get("stage") or ""),
            percent=int(job.get("percent") or 0),
        )
    except Exception:  # noqa: BLE001
        pass


def _ingest_force_cache_id(job_id: str) -> str:
    """Reanalyze jobs pin the library row id — do not re-key by title."""
    cid = str((_JOBS.get(job_id) or {}).get("target_cache_id") or "").strip()
    if cid and re.fullmatch(r"[a-zA-Z0-9]{8,32}", cid):
        return cid
    return ""


def _remember_session(session: PaperSession, *, cache_id: str | None = None) -> str:
    session_id = f"ses_{uuid.uuid4().hex[:12]}"
    session.clamp_indices()
    _SESSIONS[session_id] = session
    cid = (cache_id or "").strip()
    if cid:
        _SESSION_CACHE_IDS[session_id] = cid
    while len(_SESSIONS) > 8:
        oldest = next(iter(_SESSIONS))
        if oldest == session_id:
            break
        del _SESSIONS[oldest]
        _SESSION_CACHE_IDS.pop(oldest, None)
    return session_id


_WARMING: set[str] = set()
# design/508 - the newest window asked for while a warm was running.
_WARM_NEXT: dict[str, list[str]] = {}
_WARM_LOCK = threading.Lock()
# design/508 - only the sentences about to be practised. Warming a whole paper
# was 91% of the synthesis calls (10,274 of 11,327 in 30 days), mostly for
# sentences nobody practised, and kept an instance billing for hours.
_SOUND_WARM_AHEAD = 5


def _warm_sound_refs(cache_id: str, *, texts: list[str] | None = None) -> None:
    """design/378 - build reference sounds before the reader reaches them.

    The reference for a sentence was only ever built when a reader reached that
    sentence, and a build is fifteen to thirty seconds through a single worker. So
    the first pass skipped scoring on whatever had not finished yet.

    design/508 - only the first `_SOUND_WARM_AHEAD` lines are built. The phone
    sends the window from its practice cursor and sends the next one as the
    cursor moves. A window that arrives while one is building replaces any
    window still waiting and runs after it, so the cursor is never left behind.

    design/383 - `texts` is the phone's own copy of the sentences. A paper that
    lives only on the phone is not in this server's cache at all. A reference is
    filed under the sentence, not under the paper, so the sentences are the whole
    of what is needed. Both paths run the same normalisation, or the warm would
    file its work under keys the reader's own request never asks for.
    """
    cid = (cache_id or "").strip()
    if not cid:
        return

    with _WARM_LOCK:
        if cid in _WARMING:
            if texts:
                _WARM_NEXT[cid] = list(texts)
            return
        _WARMING.add(cid)

    def walk(batch: list[str] | None) -> None:
        # design/383 - `ops_events` keeps its own allow list and this kind was
        # never on it, so every row below was dropped in silence. The evidence
        # bus is where the other sound rows already live.
        from sentence_reading.llm import evidence_bus as eb

        try:
            from sentence_reading.api.routes.tts import _paper_speak_terms
            from sentence_reading.cache.paper_cache import load_cached_session
            from sentence_reading.llm.sound_reference import warm_paper
            from sentence_reading.llm.tts_speak import spoken_text_for_tts

            came_from = "phone"
            raw_lines = list(batch or [])
            if batch is None:
                came_from = "paper"
                loaded = load_cached_session(cid, load_images=False)
                if not loaded:
                    # design/383 - this instance has no copy of the paper and the
                    # caller sent no sentences, so there is nothing to walk. Say
                    # so: a silent return here is why a phone that opened from its
                    # own disk read the same in the log as one that never asked.
                    eb.emit(
                        "sound_ref_warm",
                        severity="lifecycle",
                        cache_id=cid,
                        stage="skip",
                        ok=False,
                        details={"warm_miss": "no_session"},
                    )
                    return
                raw_lines = [
                    str(getattr(one, "text", "") or "")
                    for one in getattr(loaded[0], "sentences", []) or []
                ]
            terms = _paper_speak_terms(cid)
            lines = []
            for raw in raw_lines:
                one = str(raw or "").strip()
                if one:
                    lines.append(spoken_text_for_tts(one, terms=terms))
                if len(lines) >= _SOUND_WARM_AHEAD:
                    break
            eb.emit(
                "sound_ref_warm",
                severity="lifecycle",
                cache_id=cid,
                stage="start",
                details={
                    "warm_n": len(lines),
                    "warm_from": came_from,
                    "warm_asked_n": len(raw_lines),
                },
            )
            report = warm_paper(lines)
        except Exception as exc:  # noqa: BLE001
            slug = re.sub(r"[^a-z0-9]+", "_", type(exc).__name__.lower())[:40]
            eb.emit(
                "sound_ref_warm",
                severity="lifecycle",
                cache_id=cid,
                stage="fail",
                ok=False,
                details={"warm_fail": slug or "failed"},
            )
            return
        eb.emit(
            "sound_ref_warm",
            severity="lifecycle",
            cache_id=cid,
            stage="done",
            details=report,
        )

    def run() -> None:
        batch = texts
        try:
            while True:
                walk(batch)
                with _WARM_LOCK:
                    batch = _WARM_NEXT.pop(cid, None)
                    if batch is None:
                        _WARMING.discard(cid)
                        return
        finally:
            with _WARM_LOCK:
                _WARMING.discard(cid)

    threading.Thread(
        target=run, name=f"soundwarm-{cid[:8]}", daemon=True
    ).start()


def _finish_job(job_id: str, data: dict, *, message: str = "완료") -> None:
    from sentence_reading.llm import ops_events as oev

    job = _JOBS.get(job_id)
    if job is None or job.get("_discarded"):
        return
    # WHY: early cancel must not publish a terminal success after discard race.
    if job.get("cancel_requested") and not _ingest_job_too_late_to_cancel(job):
        return
    job["percent"] = 100
    job["stage"] = "done"
    job["message"] = message
    job["result"] = data
    job["done"] = True
    from sentence_reading.llm import ingest_jobs_gcs as ij

    ij.stamp_ingest_phase(job)
    _persist_job(job_id, job, force=True)
    cache_id = ""
    if isinstance(data, dict):
        cache_id = str(data.get("cache_id") or "")
    oev.emit(
        "ingest_terminal",
        trace_id=str(job.get("trace_id") or ""),
        job_id=job_id,
        cache_id=cache_id,
        owner_uid=str(job.get("owner_uid") or ""),
        content_hash=str(job.get("content_hash") or ""),
        stage="done",
        percent=100,
        message=message,
    )
    # design/378 - the paper is cached by now, so its references can be built
    # before anyone reads it rather than while they do.
    _warm_sound_refs(cache_id)
    # design/168b — T1/T2/T7 log-only after terminal persist.
    try:
        from sentence_reading.llm.ingest_integrity import check_job, emit_violations

        emit_violations(
            check_job(job),
            trace_id=str(job.get("trace_id") or ""),
            job_id=job_id,
            cache_id=cache_id,
            owner_uid=str(job.get("owner_uid") or ""),
            content_hash=str(job.get("content_hash") or ""),
            stage="done",
            percent=100,
        )
    except Exception:  # noqa: BLE001
        pass
    # WHY: source blob only needed while processing; drop after terminal success.
    owner = str(job.get("owner_uid") or "").strip()
    if owner:
        from sentence_reading.llm import ingest_jobs_gcs as ij

        suf = ".pdf"
        fn = str(job.get("filename") or "").lower()
        if fn.endswith(".docx"):
            suf = ".docx"
        try:
            ij.delete_ingest_upload(job_id, owner_uid=owner, suffix=suf)
        except Exception:  # noqa: BLE001
            pass
        # design/112 — drop mid-stage payload on terminal success.
        try:
            ij.delete_ingest_payload(job_id, owner_uid=owner)
        except Exception:  # noqa: BLE001
            pass


def _fail_job_terminal(
    job_id: str,
    reason: str,
    *,
    ops_kind: str = "",
    details: dict | None = None,
    percent: int | None = None,
) -> bool:
    """design/168e — mark job done+error without inventing cache_id. Returns True if applied."""
    from sentence_reading.llm import ops_events as oev
    from sentence_reading.llm import ingest_jobs_gcs as ij

    job = _JOBS.get(job_id)
    if job is None or job.get("_discarded"):
        return False
    if job.get("done") or job.get("error"):
        return False
    if job.get("cancel_requested") and not _ingest_job_too_late_to_cancel(job):
        return False
    msg = (reason or "").strip() or "처리가 중단되었습니다."
    job["done"] = True
    job["error"] = msg
    job["stage"] = "error"
    job["message"] = msg
    if percent is not None:
        job["percent"] = max(0, min(100, int(percent)))
    else:
        job["percent"] = int(job.get("percent") or 0)
    # Keep partial result if present — do not invent cache_id.
    ij.stamp_ingest_phase(job)
    _persist_job(job_id, job, force=True)
    kind = str(ops_kind or "").strip()
    # design/169k K3 — interior checkpoint before terminal (join with 169h).
    try:
        from sentence_reading.llm.translate_section import _emit_checkpoint

        det = dict(details or {})
        _emit_checkpoint(
            "job_terminal",
            blocked_on=kind or "terminal_error",
            job_id=job_id,
            cache_id=str(job.get("cache_id") or job.get("target_cache_id") or ""),
            owner_uid=str(job.get("owner_uid") or ""),
            trace_id=str(job.get("trace_id") or ""),
            ok=False,
            elapsed_ms=int(det["idle_sec"] * 1000)
            if det.get("idle_sec") is not None
            else None,
        )
    except Exception:  # noqa: BLE001
        pass
    if kind:
        oev.emit(
            kind,
            trace_id=str(job.get("trace_id") or ""),
            job_id=job_id,
            owner_uid=str(job.get("owner_uid") or ""),
            content_hash=str(job.get("content_hash") or ""),
            stage="error",
            percent=int(job.get("percent") or 0),
            message=msg,
            details=details or {},
        )
    oev.emit(
        "ingest_terminal",
        trace_id=str(job.get("trace_id") or ""),
        job_id=job_id,
        owner_uid=str(job.get("owner_uid") or ""),
        content_hash=str(job.get("content_hash") or ""),
        stage="error",
        percent=int(job.get("percent") or 0),
        message=msg,
        details={"terminal": "error"},
    )
    try:
        from sentence_reading.llm import evidence_bus as eb

        reason_code = str(ops_kind or "terminal_error").strip().lower()[:64] or "terminal_error"
        if not re.match(r"^[a-z][a-z0-9_]{0,63}$", reason_code):
            reason_code = "terminal_error"
        term_details: dict = {
            "reason_enum": reason_code,
            "percent": int(job.get("percent") or 0),
        }
        # design/169m — pass through sweeper lease snapshot fields (safe_details filters).
        if isinstance(details, dict):
            for key in (
                "reason",
                "reclaim_reason",
                "will_mark_lost_path",
                "zombie_risk",
                "local_running",
                "mem_lease_age_sec",
                "gcs_lease_age_sec",
                "gcs_lease_missing",
                "gcs_done",
                "mem_tok8",
                "gcs_tok8",
                "cr_rev8",
                "lease_ttl_s",
                # design/178 — wake causal join on worker_lost
                "wake_outcome",
                "wake_path",
                "wake_elapsed_ms",
                "wake_http_status",
                "wake_configured",
                "wake_has_url",
                "wake_has_secret",
                "wake_exc_class",
            ):
                if key in details:
                    term_details[key] = details[key]
        eb.emit(
            "server_job_terminal_error",
            severity="error",
            trace_id=str(job.get("trace_id") or ""),
            job_id=job_id,
            cache_id=str(job.get("cache_id") or job.get("target_cache_id") or ""),
            owner_uid=str(job.get("owner_uid") or ""),
            content_hash=str(job.get("content_hash") or ""),
            stage="error",
            percent=int(job.get("percent") or 0),
            message=msg[:200],
            details=term_details,
            ok=False,
            code="server_job_terminal_error",
        )
    except Exception:  # noqa: BLE001
        pass
    return True


def _maybe_fail_translate_stall(job_id: str, job: dict) -> bool:
    """If translate idle exceeded, terminal-fail and emit translate_stalled."""
    from sentence_reading.llm.ingest_stall import (
        check_translate_stall,
        progress_idle_sec,
        translate_stall_sec,
    )

    reason = check_translate_stall(job)
    if not reason:
        return False
    idle = progress_idle_sec(job) or 0
    applied = _fail_job_terminal(
        job_id,
        "번역 진행이 멈춘 것 같습니다. 다시 시도해 주세요.",
        ops_kind="translate_stalled",
        details={
            "reason": reason,
            "idle_sec": int(idle),
            "stall_sec": int(translate_stall_sec()),
            "percent": int(job.get("percent") or 0),
        },
        percent=int(job.get("percent") or 0),
    )
    if applied:
        try:
            from sentence_reading.llm import evidence_bus as eb

            eb.emit(
                "stall_fired",
                severity="error",
                trace_id=str(job.get("trace_id") or ""),
                job_id=job_id,
                cache_id=str(job.get("cache_id") or job.get("target_cache_id") or ""),
                owner_uid=str(job.get("owner_uid") or ""),
                content_hash=str(job.get("content_hash") or ""),
                stage="translate",
                percent=int(job.get("percent") or 0),
                message="번역 진행이 멈춘 것 같습니다. 다시 시도해 주세요.",
                details={
                    "idle_sec": int(idle),
                    "stall_sec": int(translate_stall_sec()),
                    "percent": int(job.get("percent") or 0),
                },
                ok=False,
                code="translate_stalled",
            )
        except Exception:  # noqa: BLE001
            pass
    return applied


def _adopt_gcs_terminal(jid: str, owner: str) -> None:
    """Copy the shared terminal state into this instance's stale copy of [jid]."""
    from sentence_reading.llm import ingest_jobs_gcs as ij

    job = _JOBS.get(jid)
    if not isinstance(job, dict) or not owner:
        return
    try:
        loaded = ij.load_ingest_job(jid, owner_uid=owner) or {}
    except Exception:  # noqa: BLE001
        return
    if not (loaded.get("done") or loaded.get("error")):
        return
    for key in ("stage", "percent", "done", "error", "result"):
        if key in loaded:
            job[key] = loaded[key]


async def _ingest_sweeper_loop() -> None:
    """design/168e — periodically reclaim or mark worker_lost on lease-expired jobs."""
    from sentence_reading.llm.ingest_stall import sweeper_interval_sec, sweep_candidate
    from sentence_reading.llm import ingest_lease_obs as ilo

    while True:
        sec = sweeper_interval_sec()
        if sec <= 0:
            return
        try:
            await asyncio.sleep(sec)
        except asyncio.CancelledError:
            raise
        for quid in list(_QUEUE_UIDS):
            try:
                await _advance_ingest_queue(quid, why="sweep")
            except Exception:  # noqa: BLE001
                pass
        try:
            # Snapshot keys — reclaim may mutate _JOBS.
            for jid in list(_JOBS.keys()):
                job = _JOBS.get(jid)
                if not isinstance(job, dict):
                    continue
                action = sweep_candidate(job)
                ids = ilo.job_ids(job)
                mem = ilo.mem_snapshot(job)
                owner = str(job.get("owner_uid") or "").strip()
                if action == "none":
                    if ilo.should_sample_sweep_none():
                        try:
                            ilo.emit_dual(
                                "sweep_decision",
                                job_id=jid,
                                severity="sample",
                                percent=int(job.get("percent") or 0),
                                details={
                                    "action": "none",
                                    "why_none": ilo.why_sweep_none(job),
                                    **mem,
                                },
                                ok=True,
                                **ids,
                            )
                        except Exception:  # noqa: BLE001
                            pass
                    continue
                # action == reclaim
                gcs = ilo.gcs_snapshot(jid, owner) if owner else {"gcs_lease_missing": True}
                try:
                    ilo.emit_dual(
                        "sweep_decision",
                        job_id=jid,
                        severity="boundary",
                        percent=int(job.get("percent") or 0),
                        details={
                            "action": "reclaim",
                            **mem,
                            **gcs,
                        },
                        ok=True,
                        **ids,
                    )
                except Exception:  # noqa: BLE001
                    pass
                if action == "reclaim" and owner:
                    ok = False
                    try:
                        ok = await _reclaim_ingest_job_from_gcs(jid, owner)
                    except Exception:  # noqa: BLE001
                        ok = False
                    job2 = _JOBS.get(jid) or job
                    reclaim_reason = str(
                        job2.get("_last_reclaim_reason")
                        or (job.get("_last_reclaim_reason") if isinstance(job, dict) else "")
                        or "unknown"
                    )[:64]
                    mem2 = ilo.mem_snapshot(job2)
                    gcs2 = ilo.gcs_snapshot(jid, owner)
                    live_skip = ilo.kill_skip_for_live_lease(
                        reclaim_ok=bool(ok),
                        reclaim_reason=reclaim_reason,
                        mem_snap=mem2,
                        gcs_snap=gcs2,
                    )
                    # design/179 + design/286 — never mark lost on live lease / zombie reclaim.
                    _zombie_reasons = (
                        "gcs_lease_alive",
                        "lease_claim_failed",
                        "already_local",
                    )
                    # design/397 — another instance finished it. This copy is a poll
                    # snapshot that stopped moving, not a lost worker.
                    if reclaim_reason == "job_already_done":
                        _adopt_gcs_terminal(jid, owner)
                        job2 = _JOBS.get(jid) or job2
                    will_mark = (
                        not ok
                        and not job2.get("_local_running")
                        and not job2.get("done")
                        and not job2.get("error")
                        and reclaim_reason not in _zombie_reasons
                        and reclaim_reason != "job_already_done"
                        and live_skip is None
                    )
                    try:
                        ilo.emit_dual(
                            "sweep_decision",
                            job_id=jid,
                            severity="boundary",
                            percent=int(job2.get("percent") or 0),
                            details={
                                "action": "reclaim_result",
                                "reclaim_ok": bool(ok),
                                "reclaim_reason": reclaim_reason or "unknown",
                                "will_mark_lost": bool(will_mark),
                                **ilo.live_lease_flags(mem2, gcs2),
                                **mem2,
                                **gcs2,
                            },
                            ok=bool(ok),
                            **ilo.job_ids(job2),
                        )
                    except Exception:  # noqa: BLE001
                        pass
                    from sentence_reading.llm import ingest_worker_wake as iww

                    # design/179 — closed kill decision (never infer from zombie_risk alone).
                    # design/286 — live GCS/mem lease after wake_fail is also zombie-class.
                    zombie_risk = reclaim_reason in _zombie_reasons or live_skip is not None

                    def _emit_kill_decision(decision: str, *, will_mark: bool) -> None:
                        try:
                            det = {
                                "decision": str(decision)[:64],
                                "reclaim_reason": reclaim_reason or "unknown",
                                "reclaim_ok": bool(ok),
                                "zombie_risk": bool(zombie_risk),
                                "will_mark_lost": bool(will_mark),
                                **ilo.live_lease_flags(mem2, gcs2),
                                **iww.wake_fields_from_job(job2),
                                **mem2,
                                **gcs2,
                            }
                            ilo.emit_dual(
                                "sweep_kill_decision",
                                job_id=jid,
                                severity="error" if decision == "marked_lost" else "boundary",
                                percent=int(job2.get("percent") or 0),
                                details=det,
                                ok=decision != "marked_lost",
                                code=(
                                    "false_lost_blocked"
                                    if decision
                                    in (
                                        "skipped_live_gcs_lease",
                                        "skipped_live_mem_lease",
                                        "skipped_zombie",
                                    )
                                    else (
                                        "false_lost_marked"
                                        if decision == "marked_lost"
                                        and ilo.lease_still_live_gcs(gcs2)
                                        else "sweep_kill_decision"
                                    )
                                ),
                                **ilo.job_ids(job2),
                            )
                        except Exception:  # noqa: BLE001
                            pass

                    if ok:
                        _emit_kill_decision("skipped_reclaim_ok", will_mark=False)
                        continue
                    if job2.get("_local_running"):
                        _emit_kill_decision("skipped_local_running", will_mark=False)
                        continue
                    if (
                        job2.get("done")
                        or job2.get("error")
                        or reclaim_reason == "job_already_done"
                    ):
                        _emit_kill_decision("skipped_already_terminal", will_mark=False)
                        continue
                    # J1 / 286: live lease — do NOT false-kill.
                    if live_skip:
                        try:
                            ilo.emit_dual(
                                "false_worker_lost_guard",
                                job_id=jid,
                                severity="boundary",
                                percent=int(job2.get("percent") or 0),
                                details={
                                    "blocked": 1,
                                    "would_mark": 1,
                                    "reclaim_reason": reclaim_reason or "unknown",
                                    **ilo.live_lease_flags(mem2, gcs2),
                                    **iww.wake_fields_from_job(job2),
                                    **{
                                        k: mem2[k]
                                        for k in (
                                            "mem_lease_age_sec",
                                            "mem_tok8",
                                        )
                                        if k in mem2
                                    },
                                    **{
                                        k: gcs2[k]
                                        for k in (
                                            "gcs_lease_age_sec",
                                            "gcs_tok8",
                                            "gcs_lease_missing",
                                        )
                                        if k in gcs2
                                    },
                                },
                                ok=True,
                                code="false_lost_blocked",
                                **ilo.job_ids(job2),
                            )
                        except Exception:  # noqa: BLE001
                            pass
                        _emit_kill_decision(live_skip, will_mark=False)
                        continue
                    if zombie_risk:
                        _emit_kill_decision("skipped_zombie", will_mark=False)
                        continue
                    # Regression sensor: marking lost while GCS lease still live.
                    if ilo.lease_still_live_gcs(gcs2):
                        try:
                            ilo.emit_dual(
                                "false_worker_lost_suspect",
                                job_id=jid,
                                severity="error",
                                percent=int(job2.get("percent") or 0),
                                details={
                                    "blocked": 0,
                                    "would_mark": 1,
                                    "reclaim_reason": reclaim_reason or "unknown",
                                    **ilo.live_lease_flags(mem2, gcs2),
                                    **iww.wake_fields_from_job(job2),
                                },
                                ok=False,
                                code="false_lost_marked",
                                **ilo.job_ids(job2),
                            )
                        except Exception:  # noqa: BLE001
                            pass
                        _emit_kill_decision("skipped_live_gcs_lease", will_mark=False)
                        continue
                    _emit_kill_decision("marked_lost", will_mark=True)
                    _fail_job_terminal(
                        jid,
                        "처리 worker가 응답하지 않습니다. 다시 업로드해 주세요.",
                        ops_kind="worker_lost",
                        details={
                            "reason": "lease_expired",
                            "reason_enum": "worker_lost",
                            "percent": int(job2.get("percent") or 0),
                            "reclaim_reason": reclaim_reason or "unknown",
                            "will_mark_lost_path": "sweeper_after_reclaim_fail",
                            "zombie_risk": False,
                            **ilo.live_lease_flags(mem2, gcs2),
                            **iww.wake_fields_from_job(job2),
                            **mem2,
                            **gcs2,
                        },
                        percent=int(job2.get("percent") or 0),
                    )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            pass


def _housekeeping_first_delay_sec(interval: int) -> int:
    """design/512 — first housekeeping pass after boot, capped by the loop interval."""
    # WHY: an idle instance is gone ~15 min after its last request, so a first
    # pass that waits a full interval (1-6 h) never runs.
    raw = (os.environ.get("ASR_HOUSEKEEPING_FIRST_DELAY_S") or "120").strip()
    try:
        sec = int(raw)
    except ValueError:
        sec = 120
    return max(0, min(sec, int(interval)))


def _rotate_logs_and_tts_cache() -> None:
    from sentence_reading.llm import evidence_bus as eb
    from sentence_reading.llm import error_logs as errlog
    from sentence_reading.llm import ops_events as oev
    from sentence_reading.llm import upload_audit_log as ual
    from sentence_reading.llm.tts import purge_expired_tts_cache

    eb.rotate_events(force=False)
    oev.rotate_events(force=False)
    errlog.rotate_events(force=False)
    ual.rotate_events(force=False)
    purge_expired_tts_cache()


async def _evidence_rotate_loop() -> None:
    """design/169g phase 6 — daily-ish evidence/ops JSONL retention rotate."""
    # WHY: append path also filters; this covers quiet periods with no new emits.
    interval = 6 * 3600
    delay = _housekeeping_first_delay_sec(interval)
    while True:
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            raise
        delay = interval
        try:
            await asyncio.to_thread(_rotate_logs_and_tts_cache)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            pass


async def _ingest_artifact_ttl_loop() -> None:
    """design/184 — purge expired ingest_uploads/jobs/payloads (never papers/)."""
    from sentence_reading.llm.ingest_artifact_ttl import (
        artifact_ttl_enabled,
        purge_all_uids,
        purge_interval_sec,
    )

    delay = _housekeeping_first_delay_sec(purge_interval_sec())
    while True:
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            raise
        delay = purge_interval_sec()
        if not artifact_ttl_enabled():
            continue
        try:
            from sentence_reading.llm import evidence_bus as eb

            summary = await asyncio.to_thread(purge_all_uids)
            eb.emit(
                "ingest_artifact_purge_tick",
                ok=True,
                details={
                    "uid_n": summary.get("uid_n"),
                    "purged_jobs": summary.get("purged_jobs"),
                    "orphan_uploads": summary.get("orphan_uploads"),
                    "refused": summary.get("refused"),
                    "errors": summary.get("errors"),
                    "dry_run": summary.get("dry_run"),
                },
            )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            try:
                from sentence_reading.llm import evidence_bus as eb

                eb.emit("ingest_artifact_purge_tick", ok=False, code="loop_error")
            except Exception:
                pass


async def _transfer_pack_ttl_loop() -> None:
    """design/186 — purge expired/abandoned transfer_packs/ only."""
    from sentence_reading.llm.transfer_pack_ttl import (
        purge_enabled,
        purge_interval_sec,
        purge_once,
    )

    delay = _housekeeping_first_delay_sec(purge_interval_sec())
    while True:
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            raise
        delay = purge_interval_sec()
        if not purge_enabled():
            continue
        try:
            from sentence_reading.llm import evidence_bus as eb

            summary = await asyncio.to_thread(purge_once)
            eb.emit(
                "transfer_pack_purge_tick",
                ok=True,
                details={
                    "examined": summary.get("examined"),
                    "purged": summary.get("purged"),
                    "skipped": summary.get("skipped"),
                    "errors": summary.get("errors"),
                    "dry_run": summary.get("dry_run"),
                },
            )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            try:
                from sentence_reading.llm import evidence_bus as eb

                eb.emit("transfer_pack_purge_tick", ok=False, code="loop_error")
            except Exception:
                pass


async def _paper_handoff_abandon_loop() -> None:
    """design/185 — purge stuck pending handoffs (papers/ only; never notes)."""
    from sentence_reading.llm.paper_handoff import (
        abandon_purge_interval_sec,
        abandon_ttl_enabled,
        purge_all_owners_once,
        unclaimed_purge_enabled,
    )

    delay = _housekeeping_first_delay_sec(abandon_purge_interval_sec())
    while True:
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            raise
        delay = abandon_purge_interval_sec()
        if not abandon_ttl_enabled() and not unclaimed_purge_enabled():
            continue
        try:
            from sentence_reading.llm import evidence_bus as eb

            # design/494 — purge_abandoned_once runs per owner inside.
            summary = await asyncio.to_thread(purge_all_owners_once)
            eb.emit(
                "paper_handoff_abandon_purge_tick",
                ok=True,
                details={
                    "owners": summary.get("owners"),
                    "examined": summary.get("examined"),
                    "purged": summary.get("purged"),
                    "skipped": summary.get("skipped"),
                    "errors": summary.get("errors"),
                    "unclaimed_examined": summary.get("unclaimed_examined"),
                    "unclaimed_purged": summary.get("unclaimed_purged"),
                    "dry_run": summary.get("dry_run"),
                },
            )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            try:
                from sentence_reading.llm import evidence_bus as eb

                eb.emit(
                    "paper_handoff_abandon_purge_tick", ok=False, code="loop_error"
                )
            except Exception:
                pass


def _progress_fail_closed_enabled() -> bool:
    """design/123 — refuse open when stored progress indices are invalid.

    Default on (fail-closed). ASR_PROGRESS_FAIL_CLOSED=0 → clients may clamp
    (emergency only; not for shared default).
    """
    v = (os.environ.get("ASR_PROGRESS_FAIL_CLOSED") or "1").strip().lower()
    return v not in ("0", "false", "off", "no")


def _mobile_upload_background_enabled() -> bool:
    """design/74 — server kill switch for mobile FG upload notification.

    WHY: share/cloud path must be able to disable client FG/notify without a
    forced APK rollback. Default on; ASR_MOBILE_UPLOAD_BACKGROUND=0 turns off.
    """
    v = (os.environ.get("ASR_MOBILE_UPLOAD_BACKGROUND") or "1").strip().lower()
    return v not in ("0", "false", "off", "no")


def _mobile_upload_interrupt_resume_enabled() -> bool:
    """design/75 — kill switch for stall detect + resume-on-foreground.

    Default on; ASR_MOBILE_UPLOAD_INTERRUPT_RESUME=0 turns off (71 cold resume remains).
    """
    v = (
        os.environ.get("ASR_MOBILE_UPLOAD_INTERRUPT_RESUME") or "1"
    ).strip().lower()
    return v not in ("0", "false", "off", "no")


def _mobile_upload_workmanager_enabled() -> bool:
    """design/76 — kill switch for Android WorkManager process-death resume.

    Default on; ASR_MOBILE_UPLOAD_WORKMANAGER=0 → clients skip enqueue (71/75 remain).
    """
    v = (os.environ.get("ASR_MOBILE_UPLOAD_WORKMANAGER") or "1").strip().lower()
    return v not in ("0", "false", "off", "no")



def _mate_direct_fetch_enabled() -> bool:
    """design/251 — kill switch for mate resolve / device direct fetch."""
    from sentence_reading.llm.mate_resolve import mate_direct_fetch_enabled

    return mate_direct_fetch_enabled()


def _mobile_email_magic_link_enabled() -> bool:
    """design/77 — kill switch for email magic-link login."""
    from sentence_reading.llm.auth_magic_link import magic_link_enabled

    return magic_link_enabled() and email_auth_enabled()


def _email_smtp_configured() -> bool:
    """design/86 — public readiness bit only (no host/user/pass in status)."""
    from sentence_reading.llm.email_smtp import smtp_configured

    return smtp_configured()


def _public_api_base(request: Request) -> str:
    """Stable HTTPS base for email links (prefer ASR_CLOUD_RUN_URL)."""
    env_url = (os.environ.get("ASR_CLOUD_RUN_URL") or "").strip().rstrip("/")
    if env_url:
        return env_url
    return str(request.base_url).rstrip("/")


def status(request: Request) -> dict:
    """기동 확인. Registered via routes.status (design/255)."""
    from sentence_reading.llm.ingest_rate_limit import rate_limit_enabled
    from sentence_reading.llm.error_logs import cloud_error_logs_enabled
    from sentence_reading.llm.ops_events import ops_events_enabled, retention_days as ops_retention_days
    from sentence_reading.llm.evidence_bus import (
        evidence_bus_enabled,
        retention_days as evidence_retention_days,
    )
    from sentence_reading.llm.ingest_integrity import ingest_integrity_enabled
    from sentence_reading.llm.ingest_stall import ingest_stall_detector_enabled
    from sentence_reading.llm.upload_audit_log import upload_audit_enabled
    _cloud_err = cloud_error_logs_enabled()
    from sentence_reading.llm.ingest_jobs_gcs import (
        ingest_checkpoint_enabled,
        ingest_job_reclaim_enabled,
        ingest_inline_enabled,
        ingest_worker_configured,
        ingest_worker_url_set,
        ingest_worker_secret_set,
        worker_config_ok,
        ingest_resume_skip_enabled,
    )
    from sentence_reading.llm.papers_gcs import (
        paper_open_gcs_first,
        paper_open_require_sentences,
    )

    user = _request_user(request)
    payload = {
        "ok": True,
        "stage": "m4",
        "pdf_extract": True,
        "sentence_split": True,
        "gemini_debone": gemini_available(),
        "vision_ocr": gemini_available(),
        "tts": tts_available(),
        "tts_cache_native_rate": True,
        "tts_speak_norm": speak_norm_version(),
        "tts_stretch": "signalsmith",
        "gcs": gcs_status(),
        "auth": auth_status_fields(user),
        "paper_cache": True,
        "docx_extract": True,
        "pipeline_version": PIPELINE_VERSION,
        "progress_restore": True,
        # design/123 — true → clients refuse bad stored indices; false = clamp kill.
        "progress_fail_closed": _progress_fail_closed_enabled(),
        "version": app.version,
        # design/155 — 배포 시 git HEAD (pre_deploy_guard · stale deploy 차단).
        "deploy_git_sha": (os.environ.get("ASR_DEPLOY_GIT_SHA") or "").strip() or None,
        # design/147 — Azure prebuilt-layout figures/tables when env configured.
        "azure_layout": azure_document_intelligence_available(),
        "azure_layout_enabled": (os.environ.get("ASR_AZURE_LAYOUT") or "1").strip().lower()
        not in ("0", "false", "off", "no"),
        # design/138 — product path is Live+device only (no local uvicorn autostart / hang simul).
        "live_only": True,
        "mobile_live_only": True,
        **_paper_retention_status_fields(),
        # design/142 — keyboard sentence notes default off; shadowing/recording practice stays.
        "sentence_notes_keyboard": _sentence_notes_keyboard_enabled(),
        "mobile_sentence_notes_keyboard": False,
        # design/139 — formal chip row under sentence; false when ASR_FIG_REF_HINTS=0.
        "fig_ref_chip_formal": _fig_ref_hints_enabled(),
        "mobile_fig_ref_chip_formal": _fig_ref_hints_enabled(),
        # design/135 — title-page cover as figure 1; false when ASR_COVER_AS_FIGURE=0.
        "cover_as_figure": _cover_as_figure_enabled(),
        "mobile_cover_as_figure": _cover_as_figure_enabled(),
        # design/136 — strip adjacent articles (first only); false when ASR_STRIP_ADJACENT=0.
        "strip_adjacent": _strip_adjacent_enabled(),
        "mobile_strip_adjacent": _strip_adjacent_enabled(),
        # design/137 — split multi-label caption lines; false when ASR_SPLIT_CAPTION_LUMPS=0.
        "split_caption_lumps": _split_caption_lumps_enabled(),
        "mobile_split_caption_lumps": _split_caption_lumps_enabled(),
        # design/129 — /open stubs images; clients use figures/window (±1).
        "lazy_figure_open": True,
        # design/130 — client report + admin list; false when ASR_CLOUD_ERROR_LOGS=0.
        "cloud_error_logs": _cloud_err,
        "mobile_cloud_error_logs": _cloud_err,
        # design/168a — structured ops events; false when ASR_OPS_EVENTS=0.
        "ops_events": ops_events_enabled(),
        # design/169 — agent evidence bus (no UI); false when ASR_EVIDENCE_BUS=0.
        "evidence_bus": evidence_bus_enabled(),
        # design/169g phase 6 — JSONL retention days (paper_retention과 별개).
        "evidence_retention_days": evidence_retention_days(),
        "ops_events_retention_days": ops_retention_days(),
        # design/168b — T1–T10 integrity checks (log-only); false when ASR_INGEST_INTEGRITY=0.
        "ingest_integrity": ingest_integrity_enabled(),
        # design/168c — phase machine + partial ingest_status.
        "ingest_phase_machine": True,
        "ingest_status_partial": True,
        # design/168d — silent catch → ops/client report (no bug fixes yet).
        "silent_catch_report": True,
        # design/168e — translate stall detector; false when ASR_INGEST_STALL_SEC=0.
        "ingest_stall_detector": ingest_stall_detector_enabled(),
        # design/168f — fig_meta stubs + index count sync.
        "fig_meta_stubs": True,
        "upload_audit_log": upload_audit_enabled(),
        # design/131 — full figure captions (UI + normalize ceiling); false restores 2-line ….
        "caption_full_text": True,
        "mobile_caption_full_text": True,
        # design/132 — cancel early ingest/upload; false when ASR_INGEST_CANCEL=0.
        "ingest_cancel": _ingest_cancel_enabled(),
        "mobile_ingest_cancel": _ingest_cancel_enabled(),
        # design/133 — logout/account-switch wipes local library/session/draft (Path B).
        "logout_session_isolation": True,
        "mobile_logout_session_isolation": True,
        # design/134 — upload/ingest hang when no progress; kill ASR_INGEST_UPLOAD_HANG=0.
        "ingest_upload_hang": _ingest_upload_hang_enabled(),
        "mobile_ingest_upload_hang": _ingest_upload_hang_enabled(),
        "ingest_hang_stall_seconds": _ingest_hang_stall_seconds(),
        # design/83 — identity gate; false only when ASR_LOGIN_REQUIRED=0.
        "login_required": login_required_enabled(),
        "mobile_login_required": login_required_enabled(),
        # design/84 — waiting-only shell when logged in but invite not paid.
        "access_waiting_ux": True,
        "mobile_access_waiting_ux": True,
        # design/85 — web email UI is magic-link only (password UI removed).
        "web_email_magic_link_only": True,
        "access_gate_gcs": True,
        "mobile_upload": True,
        "ingest_job_gcs": True,
        "mobile_upload_resume": True,
        # design/107 — cross-instance reclaim when worker lease expires.
        "ingest_job_reclaim": ingest_job_reclaim_enabled(),
        "ingest_server_queue": _ingest_server_queue_on(),
        "ingest_inline": ingest_inline_enabled(),
        "ingest_worker": ingest_worker_configured(),
        "ingest_worker_url_set": ingest_worker_url_set(),
        "ingest_worker_secret_set": ingest_worker_secret_set(),
        "worker_config_ok": worker_config_ok(),
        "capacity_profile": (os.environ.get("ASR_CAPACITY_PROFILE") or "").strip() or None,
        # design/110 — checkpoint envelope (skip logic later).
        "ingest_checkpoint": ingest_checkpoint_enabled(),
        # design/112 — mid-stage payload skip.
        "ingest_resume_skip": ingest_resume_skip_enabled(),
        # design/113 — chunk build returns pending slices (no gateway 504).
        "shadowing_chunk_budget": True,
        # design/114 — open rejects empty sentence sessions.
        "paper_open_require_sentences": paper_open_require_sentences(),
        # design/121 — open always pulls owner GCS when ready (no local fallback).
        "paper_open_gcs_first": paper_open_gcs_first(),
        "ingest_chunked_upload": True,
        # design/73 — mirrors ASR_INGEST_RATE_LIMIT kill switch (False when off).
        "ingest_rate_limit": rate_limit_enabled(),
        # design/74 — clients skip FG/notify when False; upload path unchanged.
        "mobile_upload_background": _mobile_upload_background_enabled(),
        # design/75 — stall honesty + resume-on-app-foreground.
        "mobile_upload_interrupt_resume": _mobile_upload_interrupt_resume_enabled(),
        # design/76 — WorkManager enqueue; false → clients skip (71/75 remain).
        "mobile_upload_workmanager": _mobile_upload_workmanager_enabled(),
        # design/77 — email magic-link; false → clients hide request UI.
        "mobile_email_magic_link": _mobile_email_magic_link_enabled(),
        # design/86 — bool only (host+from present). Never expose SMTP user/pass/host.
        "email_smtp_configured": _email_smtp_configured(),
        # design/79 — shadowing opt-in UI; default off (ASR_SHADOWING_PRACTICE).
        "shadowing_practice": shadowing_practice_enabled(),
        "mobile_shadowing_practice": shadowing_practice_enabled(),
        # design/80 — chunk plans behind same kill; clients show backfill UI when true.
        "shadowing_chunks": shadowing_practice_enabled(),
        "mobile_shadowing_chunks": shadowing_practice_enabled(),
        # design/82 — practice loop UI behind same kill.
        "shadowing_practice_loop": shadowing_practice_enabled(),
        "mobile_shadowing_practice_loop": shadowing_practice_enabled(),
        # design/208 — process grooming; ASR_PRACTICE_GROOMING=0 kills.
        "practice_grooming": practice_grooming_enabled(),
        "mobile_practice_grooming": practice_grooming_enabled(),
        # design/267 — density→rate bias; ASR_PRACTICE_RATE_BIAS=0 kills.
        "practice_rate_bias": practice_rate_bias_enabled(),
        "mobile_practice_rate_bias": practice_rate_bias_enabled(),
        # design/209 — cycle wide evidence; ASR_PRACTICE_CYCLE_EVIDENCE=0 kills.
        "practice_cycle_evidence": practice_cycle_evidence_enabled(),
        "mobile_practice_cycle_evidence": practice_cycle_evidence_enabled(),
        # design/212
        "practice_skill": practice_skill_enabled(),
        "mobile_practice_skill": practice_skill_enabled(),
        "practice_stt_cloud": practice_stt_cloud_enabled(),
        "mobile_practice_stt_cloud": practice_stt_cloud_enabled(),
        "practice_skill_evidence": practice_skill_evidence_enabled(),
        "mobile_practice_skill_evidence": practice_skill_evidence_enabled(),
        # design/364 - calibration sample row; hidden unless ASR_SAMPLE_ROW=1.
        "sample_row": sample_row_enabled(),
        "mobile_sample_row": sample_row_enabled(),
        "usage_meter": True,
        # design/28 · 139 — Fig. chips; kill ASR_FIG_REF_HINTS=0.
        "fig_ref_hints": _fig_ref_hints_enabled(),
        # design/183 — Intro layout auto; kill ASR_READER_LAYOUT_AUTO=0.
        "reader_layout_auto": _reader_layout_auto_enabled(),
        # design/184 — intermediate ingest blob TTL purge.
        **_ingest_artifact_ttl_status_fields(),
        # design/185 — device paper store (phase 1); wipe behind kill.
        **_paper_local_sot_status_fields(),
        **_user_artifacts_local_sot_status_fields(),
        # design/186 — 7-day device transfer packs (never papers/).
        **_transfer_pack_status_fields(),
        "cite_ref_open": True,
        "cite_display_clean": True,
        # design/148 — mobile References panel below Fig chips.
        "mobile_cite_ref_panel": _mobile_cite_ref_panel_enabled(),
        # design/157 — Title section this-paper row (same resolve as cite).
        "mobile_this_paper_panel": _mobile_this_paper_panel_enabled(),
        # design/149 — caption baked into figure PNG; hide under-image caption Text.
        "figure_caption_in_image": _figure_caption_in_image_enabled(),
        "mobile_figure_caption_in_image": _figure_caption_in_image_enabled(),
        "ko_word_wrap": True,
        "section_review_flow": True,
        "section_review_voice_seq": True,
        "section_review_optional": True,
        "section_review_voice_clip_actions": True,
        "section_review_flow_edit": True,
        "section_review_keys": True,
        "section_review_crosshair": True,
        "header_overflow": True,
        "guide_header": True,
        "panel_hints_optional": True,
        "compound_figures": False,
        "reading_order": True,
        "github_cd": True,
        "mobile_flutter_scaffold": True,
        "mobile_android_platform": True,
        "mobile_email_auth": True,
        # design/78 — false by default (ASR_EMAIL_PASSWORD unset/0).
        "mobile_email_password": email_password_auth_enabled(),
        "mobile_library": True,
        "mobile_reader": True,
        "mobile_tts": True,
        "mobile_oauth": True,
        # design/146a — Settings link/unlink; false would hide (always on with auth).
        "mobile_account_link": True,
        "mobile_theme": True,
        "access_gate": True,
        "mobile_access_gate": True,
        "mobile_password_ui": email_password_auth_enabled(),
        "mobile_admin_ui_gate": True,
        "mobile_google_sha_runbook": True,
        "mobile_google_android_oauth": True,
        # design/65 — native signOut→signIn account chooser; Custom Tab = SHA-1 fallback.
        "mobile_google_account_chooser": True,
        "mobile_google_custom_tab": True,
        "mobile_invite_copy_minimal": True,
        "mobile_admin_emails_configured": True,
        "mobile_invite_redeem_e2e": True,
        "mobile_access_session_clear": True,
        "mobile_shell_nav": True,
        "access_gate_enabled": access_gate_enabled(),
        "access_gate_ttl_s": access_gate_ttl_seconds(),
        "access_gate_cache": access_gate_cache_status(),
        "access_invite_ttl_seconds": invite_ttl_seconds(),
        "access_redeem_max": redeem_max_attempts(),
        "access_redeem_window_sec": redeem_window_seconds(),
        "translate_en_ko": translate_available(),
        "translate_backend": translate_backend(),
        "translate_google": google_translate_available(),
        "translate_gemini_post": translate_gemini_post(),
        "translate_pipeline": True,
        "translate_side_by_side": True,
        "translate_ingest_sections": True,
        "translate_ingest_only": True,
        "translate_live_fallback": False,
        "translate_progressive": True,
        "translate_parallel": True,
        "translate_workers": translate_worker_count(),
        "stt_browser": True,
        "stt_server": gemini_available(),
        "tab_close": True,
        # design/251 — mate direct fetch (device GET); ASR_MATE_DIRECT_FETCH=0 kills.
        "mate_direct_fetch": _mate_direct_fetch_enabled(),
        "mobile_mate_direct_fetch": _mate_direct_fetch_enabled(),
        # design/161 — settings APK download; Cloud Run proxy when bucket is private.
        "mobile_apk_url": _mobile_apk_url(request=request),
        "helper_download_url": _helper_download_url(request=request),
        "helper_store_url": _helper_store_url(),
    }
    # design/178 — throttled mismatch probe (joinable without upload).
    try:
        from sentence_reading.llm import ingest_worker_wake as iww

        if not payload.get("worker_config_ok", True):
            iww.emit_worker_config_mismatch(wake_path="status_probe")
    except Exception:  # noqa: BLE001
        pass
    return payload


# design/255 Phase 1 — domain routers (version string stays above in this handler).
from sentence_reading.api.routes import access as access_routes
from sentence_reading.api.routes import auth as auth_routes
from sentence_reading.api.routes import near as near_routes
from sentence_reading.api.routes import read_done as read_done_routes
from sentence_reading.api.routes import paper_labels as paper_labels_routes
from sentence_reading.api.routes import ai_prompts as ai_prompts_routes
from sentence_reading.api.routes import library_keys as library_keys_routes
from sentence_reading.api.routes import spots as spots_routes
from sentence_reading.api.routes import status as status_routes
from sentence_reading.api.routes import tts as tts_routes
from sentence_reading.api.routes import voice_ask as voice_ask_routes

tts_routes.bind(paid_access_denied=_paid_access_denied)
voice_ask_routes.bind(paid_access_denied=_paid_access_denied)
near_routes.bind(paid_access_denied=_paid_access_denied)
spots_routes.bind(paid_access_denied=_paid_access_denied)
read_done_routes.bind(paid_access_denied=_paid_access_denied)
paper_labels_routes.bind(paid_access_denied=_paid_access_denied)
ai_prompts_routes.bind(paid_access_denied=_paid_access_denied)
library_keys_routes.bind(paid_access_denied=_paid_access_denied)
status_routes.bind(status_handler=status)
app.include_router(tts_routes.router)
app.include_router(near_routes.router)
app.include_router(spots_routes.router)
app.include_router(read_done_routes.router)
app.include_router(paper_labels_routes.router)
app.include_router(ai_prompts_routes.router)
app.include_router(library_keys_routes.router)
app.include_router(status_routes.router)
app.include_router(voice_ask_routes.router)


@app.get("/api/mobile/apk")
def mobile_apk_download() -> Response:
    """design/161 — stream latest release APK from private GCS (public access prevention safe)."""
    ready, message = mobile_apk_ready()
    if not ready:
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "apk_unavailable",
                "message": message,
            },
        )
    stream = iter_mobile_apk_chunks()
    if stream is None:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "apk_not_found",
                "message": "APK not uploaded yet.",
            },
        )
    return StreamingResponse(
        stream,
        media_type="application/vnd.android.package-archive",
        headers={
            "Content-Disposition": 'attachment; filename="sentence-reading.apk"',
            "Cache-Control": "public, max-age=300",
        },
    )


@app.get("/api/helper/download")
def helper_download() -> Response:
    """design/495 — stream the PC helper (논문 전송 도우미) from private GCS."""
    from urllib.parse import quote

    from sentence_reading.llm.mobile_apk_gcs import iter_helper_exe_chunks

    ready, _message = mobile_apk_ready()
    stream = iter_helper_exe_chunks() if ready else None
    if stream is None:
        return HTMLResponse(
            status_code=404,
            content=(
                "<!doctype html><meta charset='utf-8'><title>논문 전송 도우미</title>"
                "<p>도우미 파일이 아직 준비되지 않았어요. 잠시 뒤 다시 받아 주세요.</p>"
            ),
        )
    name = quote("문장읽기-논문전송도우미.exe")
    return StreamingResponse(
        stream,
        media_type="application/vnd.microsoft.portable-executable",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"SentenceReadingHelper.exe\"; filename*=UTF-8''{name}"
            ),
            "Cache-Control": "public, max-age=300",
        },
    )


def _session_response(
    user: AuthUser,
    *,
    message: str = "logged_in",
    include_session_token: bool = False,
) -> JSONResponse:
    token = issue_session_token(user)
    body: dict = {
        "ok": True,
        "user": public_user_with_providers(user),
        "gcs_user_scoped": True,
        "message": message,
    }
    # WHY mobile Custom Tab (Google GIS HTML): cookie alone is invisible to Flutter;
    # return asr_session once so the page can deep-link. Never log this value.
    if include_session_token:
        body["asr_session"] = token
    resp = JSONResponse(body)
    resp.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=cookie_secure(),
        max_age=SESSION_MAX_AGE_SEC,
        path="/",
    )
    return resp


def _kakao_redirect_uri(request: Request) -> str:
    # WHY: 콘솔에 등록한 Redirect URI 와 바이트 단위로 같아야 함.
    # WHY (146c follow-up): request.base_url on Cloud Run can be http:// behind
    # the proxy → KOE006 when console only has https:// (design/23).
    return _public_api_base(request) + "/api/auth/kakao/callback"


@auth_routes.router.get("/api/auth/status")
def auth_status(request: Request) -> dict:
    user = _request_user(request)
    st = auth_status_fields(user)
    st["access"] = public_access_view(
        user.uid if user else None,
        email=(user.email if user else "") or "",
        is_admin=_is_admin_user(user),
    )
    return {"ok": True, **st}


@auth_routes.router.post("/api/auth/google")
async def auth_google_login(request: Request, payload: dict = Body(...)) -> JSONResponse:
    """Google Identity Services credential → 세션 (또는 계정 연결)."""
    if not auth_client_id():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "auth_disabled",
                "message": "ASR_GOOGLE_CLIENT_ID 를 설정하면 Google 로그인을 쓸 수 있습니다.",
            },
        )
    credential = ""
    mode = "login"
    want_mobile = False
    if isinstance(payload, dict):
        credential = str(payload.get("credential") or payload.get("id_token") or "")
        mode = str(payload.get("mode") or "login").strip().lower()
        # WHY: Custom Tab GIS page needs asr_session in JSON (cookie invisible to Flutter).
        want_mobile = str(payload.get("mobile") or "").strip().lower() in (
            "1",
            "true",
            "yes",
            "android",
            "app",
        )
    try:
        ident = verify_google_id_token(credential)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse(
            status_code=401,
            content={
                "ok": False,
                "error": "invalid_token",
                "message": f"Google 로그인 검증 실패: {exc}"[:240],
            },
        )
    try:
        if mode == "link":
            cur = _request_user(request)
            if cur is None:
                return JSONResponse(
                    status_code=401,
                    content={
                        "ok": False,
                        "error": "auth_required",
                        "message": "연결하려면 먼저 로그인하세요.",
                    },
                )
            user = link_provider(
                cur.uid,
                "google",
                ident.uid,
                email=ident.email,
                name=ident.name,
                picture=ident.picture,
            )
            return _session_response(
                user, message="linked", include_session_token=want_mobile
            )
        user = resolve_or_create(
            "google",
            ident.uid,
            email=ident.email,
            name=ident.name,
            picture=ident.picture,
        )
    except ValueError as exc:
        code = str(exc)
        status = 409 if code == "conflict" else 400
        return JSONResponse(
            status_code=status,
            content={
                "ok": False,
                "error": code,
                "message": {
                    "conflict": "이 Google 계정은 이미 다른 사용자에 연결되어 있습니다.",
                }.get(code, str(exc)),
            },
        )
    return _session_response(user, include_session_token=want_mobile)


@auth_routes.router.get("/api/auth/google/mobile/start")
def auth_google_mobile_start(mode: str = "login", land: str = "") -> Response:
    """Custom Tab page: GIS on Cloud Run origin → deep-link session (design/65).

    WHY not native google_sign_in: Android OAuth SHA-1 breaks across sideload PCs
    (DEVELOPER_ERROR / no account picker). Web client_id already authorized for
    this Run origin (same as desktop GIS).
    """
    cid = (auth_client_id() or "").strip()
    if not cid:
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "auth_disabled",
                "message": "ASR_GOOGLE_CLIENT_ID 를 설정하면 Google 로그인을 쓸 수 있습니다.",
            },
        )
    mode_s = (mode or "login").strip().lower() or "login"
    if mode_s not in ("login", "link"):
        mode_s = "login"
    # EDGE: escape for JS string literals (client_id is public but may contain quotes).
    cid_js = json.dumps(cid)
    mode_js = json.dumps(mode_s)
    land_js = json.dumps("app" if (land or "").strip().lower() == "app" else "")
    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>문장 읽기 · Google 로그인</title>
  <script src="https://accounts.google.com/gsi/client" async defer></script>
  <style>
    body {{ font-family: system-ui, sans-serif; margin: 2rem; background: #111; color: #eee; }}
    #err {{ color: #f88; margin-top: 1rem; white-space: pre-wrap; }}
    #mount {{ margin-top: 1.5rem; }}
  </style>
</head>
<body>
  <h1>Google로 계속</h1>
  <p>계정을 선택한 뒤 앱으로 돌아갑니다.</p>
  <div id="mount"></div>
  <p id="err" hidden></p>
  <script>
(function () {{
  var CLIENT_ID = {cid_js};
  var MODE = {mode_js};
  var LAND = {land_js};
  var errEl = document.getElementById('err');
  function showErr(msg) {{
    errEl.hidden = false;
    errEl.textContent = String(msg || '로그인에 실패했습니다.');
  }}
  function goDeep(session) {{
    // WHY: session only — never put Google id_token in the custom-scheme URL.
    var q = 'auth=google&asr_session=' + encodeURIComponent(session);
    window.location.href = '{MOBILE_GOOGLE_DEEP_LINK}?' + q;
  }}
  async function onCred(resp) {{
    try {{
      var cred = resp && resp.credential;
      if (!cred) {{ showErr('Google 자격 증명이 비었습니다.'); return; }}
      var r = await fetch('/api/auth/google', {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        credentials: 'same-origin',
        body: JSON.stringify({{ credential: cred, mode: MODE, mobile: LAND ? '0' : '1' }})
      }});
      var data = {{}};
      try {{ data = await r.json(); }} catch (e) {{ data = {{}}; }}
      if (r.ok && data && data.ok && LAND === 'app') {{
        // design/407 - the web app reads the cookie this response set.
        window.location.href = '/app/?auth=' + (MODE === 'link' ? 'linked' : 'logged_in');
        return;
      }}
      if (!r.ok || !data || !data.ok || !data.asr_session) {{
        showErr((data && data.message) || ('로그인 실패 (' + r.status + ')'));
        return;
      }}
      goDeep(String(data.asr_session));
    }} catch (e) {{
      showErr('네트워크 오류로 Google 로그인을 완료하지 못했습니다.');
    }}
  }}
  function boot() {{
    if (!window.google || !google.accounts || !google.accounts.id) {{
      setTimeout(boot, 50);
      return;
    }}
    // WHY: disableAutoSelect so GIS does not silently reuse the last account
    // (admin must be able to pick another Google identity each open).
    try {{ google.accounts.id.disableAutoSelect(); }} catch (e) {{}}
    google.accounts.id.initialize({{
      client_id: CLIENT_ID,
      callback: onCred,
      auto_select: false,
      cancel_on_tap_outside: true
    }});
    google.accounts.id.renderButton(document.getElementById('mount'), {{
      theme: 'outline',
      size: 'large',
      width: 280,
      text: 'continue_with',
      logo_alignment: 'left'
    }});
  }}
  boot();
}})();
  </script>
</body>
</html>
"""
    return HTMLResponse(content=html, media_type="text/html; charset=utf-8")


@auth_routes.router.get("/api/auth/kakao/start")
def auth_kakao_start(
    request: Request, mode: str = "login", mobile: str = "0", land: str = ""
) -> Response:
    if not kakao_enabled():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "kakao_disabled",
                "message": "ASR_KAKAO_REST_API_KEY 를 설정하세요.",
            },
        )
    m = (mode or "login").strip().lower()
    if m not in ("login", "link"):
        m = "login"
    link_uid = None
    if m == "link":
        cur = _request_user(request)
        if cur is None:
            return JSONResponse(
                status_code=401,
                content={
                    "ok": False,
                    "error": "auth_required",
                    "message": "연결하려면 먼저 로그인하세요.",
                },
            )
        link_uid = cur.uid
    want_mobile = str(mobile or "0").strip().lower() in ("1", "true", "yes", "on")
    state = issue_oauth_state(m, link_uid=link_uid, mobile=want_mobile, land=land)
    url = kakao_authorize_url(
        redirect_uri=_kakao_redirect_uri(request), state=state
    )
    from fastapi.responses import RedirectResponse

    return RedirectResponse(url, status_code=302)


@auth_routes.router.get("/api/auth/kakao/callback")
def auth_kakao_callback(
    request: Request, code: str = "", state: str = "", error: str = ""
) -> Response:
    """Kakao redirect. Web → `/?auth=…`; Flutter mobile state → custom-scheme deep link."""
    from fastapi.responses import RedirectResponse

    parsed = parse_oauth_state(state) if state else None
    is_mobile = bool(parsed and parsed.get("mobile") == "1")
    web_root = "/app/" if parsed and parsed.get("land") == "app" else "/"

    def _web_err(code_s: str) -> Response:
        return RedirectResponse(
            web_root + "?auth_error=" + urllib.parse.quote(code_s[:80]), status_code=302
        )

    def _mobile_err(code_s: str) -> Response:
        return RedirectResponse(
            mobile_kakao_deep_link(error=code_s), status_code=302
        )

    def _err(code_s: str) -> Response:
        return _mobile_err(code_s) if is_mobile else _web_err(code_s)

    if error:
        return _err("kakao_" + error)
    if not parsed:
        return _err("bad_state")
    try:
        profile = kakao_exchange_code(
            code, redirect_uri=_kakao_redirect_uri(request)
        )
        subject = str(profile["subject"])
        if parsed["mode"] == "link":
            uid = parsed.get("link_uid") or ""
            if not uid:
                return _err("link_uid")
            user = link_provider(
                uid,
                "kakao",
                subject,
                email=str(profile.get("email") or ""),
                name=str(profile.get("name") or ""),
                picture=str(profile.get("picture") or ""),
            )
            msg = "linked"
        else:
            user = resolve_or_create(
                "kakao",
                subject,
                email=str(profile.get("email") or ""),
                name=str(profile.get("name") or ""),
                picture=str(profile.get("picture") or ""),
            )
            msg = "logged_in"
    except ValueError as exc:
        err = str(exc)
        if err == "conflict":
            return _err("conflict")
        return _err(err[:80])

    token = issue_session_token(user)
    if is_mobile:
        # WHY: Custom-tab cookie is not visible to Flutter; pass signed session in query.
        resp = RedirectResponse(
            mobile_kakao_deep_link(session=token, auth=msg), status_code=302
        )
    else:
        resp = RedirectResponse(web_root + "?auth=" + msg, status_code=302)
    resp.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=cookie_secure(),
        max_age=SESSION_MAX_AGE_SEC,
        path="/",
    )
    return resp


@auth_routes.router.post("/api/auth/email/register")
async def auth_email_register(payload: dict = Body(...)) -> JSONResponse:
    if not email_auth_enabled():
        return JSONResponse(
            status_code=503,
            content={"ok": False, "error": "email_disabled", "message": "이메일 가입이 꺼져 있습니다."},
        )
    if not email_password_auth_enabled():
        # design/78 — fail-closed: do not collect new password hashes by default.
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "email_password_disabled",
                "message": "이메일 비밀번호 가입이 꺼져 있습니다. 로그인 링크로 들어가세요.",
            },
        )
    email = str(payload.get("email") or "") if isinstance(payload, dict) else ""
    password = str(payload.get("password") or "") if isinstance(payload, dict) else ""
    name = str(payload.get("name") or "") if isinstance(payload, dict) else ""
    try:
        em = normalize_email(email)
        if not em:
            raise ValueError("bad_email")
        if lookup_uid("email", em):
            raise ValueError("email_taken")
        user = resolve_or_create(
            "email", em, email=em, name=name, password=password
        )
    except ValueError as exc:
        code = str(exc)
        messages = {
            "bad_email": "이메일 형식이 올바르지 않습니다.",
            "email_taken": "이미 가입된 이메일입니다. 로그인하세요.",
            "password_too_short": "비밀번호는 8자 이상이어야 합니다.",
        }
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": code, "message": messages.get(code, code)},
        )
    return _session_response(user, message="registered")


@auth_routes.router.post("/api/auth/email/login")
async def auth_email_login(payload: dict = Body(...)) -> JSONResponse:
    if not email_auth_enabled():
        return JSONResponse(
            status_code=503,
            content={"ok": False, "error": "email_disabled", "message": "이메일 로그인이 꺼져 있습니다."},
        )
    if not email_password_auth_enabled():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "email_password_disabled",
                "message": "이메일 비밀번호 로그인이 꺼져 있습니다. 로그인 링크로 들어가세요.",
            },
        )
    email = str(payload.get("email") or "") if isinstance(payload, dict) else ""
    password = str(payload.get("password") or "") if isinstance(payload, dict) else ""
    em = normalize_email(email)
    if not em:
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "bad_email",
                "message": "이메일 형식이 올바르지 않습니다.",
            },
        )
    uid = lookup_uid("email", em)
    if not uid:
        return JSONResponse(
            status_code=401,
            content={
                "ok": False,
                "error": "bad_credentials",
                "message": "이메일 또는 비밀번호가 올바르지 않습니다.",
            },
        )
    row = get_user_record(uid) or {}
    ph = str(row.get("password_hash") or "")
    if not ph or not verify_password(password, ph):
        return JSONResponse(
            status_code=401,
            content={
                "ok": False,
                "error": "bad_credentials",
                "message": "이메일 또는 비밀번호가 올바르지 않습니다.",
            },
        )
    user = AuthUser(
        uid=uid,
        email=str(row.get("email") or em),
        name=str(row.get("name") or ""),
        picture=str(row.get("picture") or ""),
    )
    return _session_response(user)


def _user_from_magic_email(em: str) -> AuthUser:
    """Redeem path: existing email user or passwordless create (design/77)."""
    return resolve_or_create("email", em, email=em, name="", password=None)


@auth_routes.router.post("/api/auth/email/magic/request")
async def auth_email_magic_request(
    request: Request, payload: dict = Body(...)
) -> JSONResponse:
    """Mint + SMTP send magic login/link. Fail-closed if SMTP/kill missing."""
    from sentence_reading.llm.auth_magic_link import mint_magic_token
    from sentence_reading.llm.email_smtp import send_magic_link_email, smtp_configured

    if not _mobile_email_magic_link_enabled():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "magic_disabled",
                "message": "이메일 로그인 링크가 꺼져 있습니다.",
            },
        )
    if not smtp_configured():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "smtp_not_configured",
                "message": "이메일 발송 설정이 없어 링크를 보낼 수 없습니다.",
            },
        )
    email = str(payload.get("email") or "") if isinstance(payload, dict) else ""
    # design/85 — android/app mail must deep-link; web omits mobile=1 (browser cookie).
    client_hint = ""
    intent = "login"
    if isinstance(payload, dict):
        client_hint = str(payload.get("client") or "").strip().lower()
        intent = str(payload.get("intent") or "login").strip().lower() or "login"
    for_mobile = client_hint in ("android", "mobile", "app")
    # design/405 — the Flutter web app lives under /app/, not the old page at /.
    for_web_app = client_hint == "web_app"
    em = normalize_email(email)
    if not em:
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "bad_email",
                "message": "이메일 형식이 올바르지 않습니다.",
            },
        )
    # design/146a — intent=link requires session; mint tags link_uid (no body user_id).
    link_uid: str | None = None
    if intent == "link":
        cur = _request_user(request)
        if cur is None:
            return JSONResponse(
                status_code=401,
                content={
                    "ok": False,
                    "error": "auth_required",
                    "message": "연결하려면 먼저 로그인하세요.",
                },
            )
        link_uid = cur.uid
    try:
        minted = mint_magic_token(em, link_uid=link_uid)
    except ValueError as exc:
        code = str(exc)
        if code == "rate_limited":
            return JSONResponse(
                status_code=429,
                content={
                    "ok": False,
                    "error": "rate_limited",
                    "message": "요청이 너무 많습니다. 잠시 후 다시 시도하세요.",
                },
            )
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": code, "message": "요청을 처리할 수 없습니다."},
        )
    open_url = (
        _public_api_base(request)
        + "/api/auth/email/magic/open?t="
        + urllib.parse.quote(minted["token"], safe="")
    )
    if for_mobile:
        open_url += "&mobile=1"
    elif for_web_app:
        open_url += "&land=app"
    try:
        send_magic_link_email(to_email=em, open_url=open_url)
    except ValueError as exc:
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": str(exc),
                "message": "이메일 발송 설정이 없어 링크를 보낼 수 없습니다.",
            },
        )
    except RuntimeError:
        return JSONResponse(
            status_code=502,
            content={
                "ok": False,
                "error": "smtp_send_failed",
                "message": "이메일을 보내지 못했습니다. 잠시 후 다시 시도하세요.",
            },
        )
    # WHY: same success copy whether or not the address already has an account.
    # EDGE: link intent uses different copy so UI is not "login succeeded" pretence.
    msg = (
        "연결 링크를 이메일로 보냈습니다. 메일함에서 열어 주세요."
        if link_uid
        else "로그인 링크를 이메일로 보냈습니다. 메일함에서 열어 주세요."
    )
    return JSONResponse({"ok": True, "message": msg})


@auth_routes.router.get("/api/auth/email/magic/open")
def auth_email_magic_open(
    request: Request, t: str = "", mobile: str = "", land: str = ""
) -> Response:
    """Redeem once → set session cookie; web lands on `/`, Android may deep-link.

    design/85 — browser click must establish web session (product).
    EDGE: ``mobile=1`` keeps Android deep-link for app mail clients (77).
    design/146a — token with link_uid → link email onto that uid (fail-closed on conflict).
    """
    raw = (t or "").strip()
    want_mobile = (mobile or "").strip().lower() in ("1", "true", "yes", "android", "app")
    web_root = "/app/" if (land or "").strip().lower() == "app" else "/"
    try:
        from sentence_reading.llm.auth_magic_link import redeem_magic_detail

        detail = redeem_magic_detail(raw)
        em = str(detail.get("email") or "")
        link_uid = str(detail.get("link_uid") or "").strip()
        if link_uid:
            # WHY: session at open time may be gone (mail client); trust signed mint tag.
            user = link_provider(link_uid, "email", em, email=em, password=None)
            auth_msg = "linked"
        else:
            user = _user_from_magic_email(em)
            auth_msg = "logged_in"
        token = issue_session_token(user)
        if want_mobile:
            # WHY: Flutter cold-start reads asr_session from custom-scheme query.
            # EDGE: auth=linked so app can refresh providers after email link.
            resp = RedirectResponse(
                url=mobile_magic_deep_link(session=token, auth=auth_msg if auth_msg == "linked" else "magic"),
                status_code=302,
            )
        else:
            # design/85 — web session for browser mail opens.
            land_url = web_root + ("?auth=linked" if link_uid else "?auth=logged_in")
            resp = RedirectResponse(url=land_url, status_code=302)
        resp.set_cookie(
            key=COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            secure=cookie_secure(),
            max_age=SESSION_MAX_AGE_SEC,
            path="/",
        )
        return resp
    except ValueError as exc:
        code = str(exc)[:80]
        if want_mobile:
            return RedirectResponse(
                url=mobile_magic_deep_link(error=code), status_code=302
            )
        # FAIL-CLOSED: do not pretend login; surface safe error code only.
        return RedirectResponse(
            url=web_root + "?auth_error=" + urllib.parse.quote(code, safe=""),
            status_code=302,
        )


@auth_routes.router.post("/api/auth/email/magic/admin/mint")
async def auth_email_magic_admin_mint(
    request: Request, payload: dict = Body(None)
) -> JSONResponse:
    """Admin-only: return one open URL (no SMTP). For device E2E / support."""
    from sentence_reading.llm.auth_magic_link import mint_magic_token

    user = _request_user(request)
    if user is None or not _is_admin_user(user):
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "error": "admin_required",
                "message": "관리자만 로그인 링크를 발급할 수 있습니다.",
            },
        )
    if not _mobile_email_magic_link_enabled():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "magic_disabled",
                "message": "이메일 로그인 링크가 꺼져 있습니다.",
            },
        )
    email = ""
    client_hint = "android"  # WHY: admin mint historically for device E2E deep-link.
    if isinstance(payload, dict):
        email = str(payload.get("email") or "")
        if payload.get("client") is not None:
            client_hint = str(payload.get("client") or "").strip().lower()
    # EDGE: client=web → browser cookie path (design/85); else keep mobile deep-link.
    for_mobile = client_hint not in ("web", "browser")
    em = normalize_email(email)
    if not em:
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "bad_email",
                "message": "이메일 형식이 올바르지 않습니다.",
            },
        )
    try:
        minted = mint_magic_token(em)
    except ValueError as exc:
        code = str(exc)
        status = 429 if code == "rate_limited" else 400
        return JSONResponse(
            status_code=status,
            content={
                "ok": False,
                "error": code,
                "message": "요청을 처리할 수 없습니다.",
            },
        )
    open_url = (
        _public_api_base(request)
        + "/api/auth/email/magic/open?t="
        + urllib.parse.quote(minted["token"], safe="")
    )
    if for_mobile:
        open_url += "&mobile=1"
    return JSONResponse(
        {
            "ok": True,
            "open_url": open_url,
            "expires_at": minted["expires_at"],
            "ttl_seconds": minted["ttl_seconds"],
            "message": "이 URL은 지금만 표시됩니다. 메일/채팅에 장시간 보관하지 마세요.",
        }
    )


@auth_routes.router.post("/api/auth/email/link")
async def auth_email_link(request: Request, payload: dict = Body(...)) -> JSONResponse:
    cur = _request_user(request)
    if cur is None:
        return JSONResponse(
            status_code=401,
            content={"ok": False, "error": "auth_required", "message": "먼저 로그인하세요."},
        )
    if not email_auth_enabled():
        return JSONResponse(
            status_code=503,
            content={"ok": False, "error": "email_disabled", "message": "이메일 연결이 꺼져 있습니다."},
        )
    if not email_password_auth_enabled():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "email_password_disabled",
                "message": "이메일 비밀번호 연결이 꺼져 있습니다.",
            },
        )
    email = str(payload.get("email") or "") if isinstance(payload, dict) else ""
    password = str(payload.get("password") or "") if isinstance(payload, dict) else ""
    try:
        em = normalize_email(email)
        if not em:
            raise ValueError("bad_email")
        user = link_provider(cur.uid, "email", em, email=em, password=password)
    except ValueError as exc:
        code = str(exc)
        messages = {
            "conflict": "이 이메일은 이미 다른 계정에 연결되어 있습니다.",
            "bad_email": "이메일 형식이 올바르지 않습니다.",
            "password_too_short": "비밀번호는 8자 이상이어야 합니다.",
        }
        return JSONResponse(
            status_code=409 if code == "conflict" else 400,
            content={"ok": False, "error": code, "message": messages.get(code, code)},
        )
    return _session_response(user, message="linked")


@auth_routes.router.post("/api/auth/unlink")
async def auth_unlink(request: Request, payload: dict = Body(...)) -> JSONResponse:
    cur = _request_user(request)
    if cur is None:
        return JSONResponse(
            status_code=401,
            content={"ok": False, "error": "auth_required", "message": "먼저 로그인하세요."},
        )
    provider = str(payload.get("provider") or "") if isinstance(payload, dict) else ""
    try:
        user = unlink_provider(cur.uid, provider)
    except ValueError as exc:
        code = str(exc)
        messages = {
            "last_provider": "마지막 로그인 수단은 해제할 수 없습니다.",
            "not_linked": "연결되어 있지 않습니다.",
        }
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": code, "message": messages.get(code, code)},
        )
    return _session_response(user, message="unlinked")


@app.post("/api/stt/compare")
async def stt_compare(payload: dict = Body(...)) -> dict:
    """원문 vs 인식 단어 diff — 점수 없음 (design/37)."""
    from sentence_reading.stt.compare import diff_tokens

    if not isinstance(payload, dict):
        return {"ok": False, "error": "invalid_body"}
    expected = payload.get("expected")
    heard = payload.get("heard")
    # WHY: score 필드를 응답에 넣지 않음 — 채점 UI 유혹 차단
    result = diff_tokens(expected, heard)
    if result.get("ok"):
        assert "score" not in result
        assert "grade" not in result
        assert "accuracy" not in result
    return result


@app.post("/api/stt/warm")
async def stt_warm() -> dict:
    """Load the phoneme model before the first take so scoring does not wait."""
    from sentence_reading.llm.hear_waveform import warm_report

    report = await asyncio.to_thread(warm_report)
    _emit_hear_row("stt_warm", report)
    return {"ok": True, "warm": int(report.get("warm_ok") or 0), **report}


def _hear_preload_on_boot() -> bool:
    """Cloud Run API instances only, unless `ASR_HEAR_PRELOAD` says otherwise."""
    raw = (os.environ.get("ASR_HEAR_PRELOAD") or "").strip()
    if raw:
        return raw == "1"
    role = (os.environ.get("ASR_SERVICE_ROLE") or "api").strip().lower()
    return bool(os.environ.get("K_SERVICE")) and role == "api"


def _preload_hear() -> None:
    try:
        from sentence_reading.llm.hear_waveform import warm_report

        _emit_hear_row("boot_warm", warm_report())
    except Exception:  # noqa: BLE001
        return


def _emit_hear_row(route: str, report: dict) -> None:
    """Numbers and one snake code, so a silent waveform answer has a reason."""
    try:
        from sentence_reading.llm.evidence_bus import emit as eb_emit
    except Exception:  # noqa: BLE001
        return
    code = str(report.get("hear_code") or report.get("warm_detail") or "none")
    try:
        eb_emit(
            "practice_skill_stt",
            source="server",
            route=route,
            ok=code == "ok" or int(report.get("warm_ok") or 0) == 1,
            code=code,
            details={"phase": "server_hear", **report},
        )
    except Exception:  # noqa: BLE001
        return


async def _keep_sample_take(
    *,
    data: bytes,
    mime: str,
    expected: str,
    heard: str,
    phones: str,
    hear_report: dict,
    sample_round: int,
    sample_line: str,
    sample_chunk: int,
    skill_tier: int,
    skill_density: int,
    tts_voice: str,
    tts_rate: float,
) -> None:
    """design/364 — keep sample-round audio so new scoring can be re-run on it.

    Only sample rounds are kept. Every practice take would be a storage and a
    privacy surface for data no calibration run needs.
    """
    from sentence_reading.llm.sample_takes_gcs import (
        sample_round_ok,
        save_sample_take,
    )

    try:
        round_n = int(sample_round or 0)
    except (TypeError, ValueError):
        return
    if not sample_round_ok(round_n):
        return
    meta = {
        "expected": expected or "",
        "heard": heard or "",
        "heard_phones": phones or "",
        "chunk_index": int(sample_chunk),
        "skill_tier": int(skill_tier),
        "skill_density": int(skill_density),
        "tts_voice": (tts_voice or "").strip(),
        "tts_rate": float(tts_rate or 0.0),
        "app_version": app.version,
        "hear": {
            k: v
            for k, v in (hear_report or {}).items()
            if isinstance(v, (int, float, str))
        },
    }
    try:
        report = await asyncio.to_thread(
            save_sample_take,
            round_n=round_n,
            line_id=sample_line,
            audio=data,
            mime=mime,
            meta=meta,
        )
    except Exception as exc:  # noqa: BLE001
        report = {
            "take_saved": 0,
            "take_bytes": len(data or b""),
            "take_code": "call_raised",
            "take_detail": type(exc).__name__.lower(),
        }
    try:
        from sentence_reading.llm.evidence_bus import emit as eb_emit

        eb_emit(
            "practice_sample_take",
            source="server",
            route="stt_recognize",
            ok=int(report.get("take_saved") or 0) == 1,
            code=str(report.get("take_code") or "none"),
            details={
                "phase": "sample_take",
                "round": round_n,
                "chunk_index": int(sample_chunk),
                "skill_tier": int(skill_tier),
                "skill_density": int(skill_density),
                **{
                    k: v
                    for k, v in report.items()
                    if k in ("take_saved", "take_bytes", "take_code")
                },
            },
        )
    except Exception:  # noqa: BLE001
        return


def _slot_certainty(
    sheet: object, target_phones: str, target_shares: str = ""
) -> dict[str, str]:
    """design/381·382 - the per-word sound rows, ready to put in the answer.

    `slot_sym` is the score the reader is judged by: every reference sound worth
    up to 1 by how sure the model is of it, over the longer of the reference and
    what the reader actually said (design/382). `slot_sure` is the plain mean and
    `slot_floor` the least certain sound, both kept because they say *why* a word
    scored what it did, and `slot_said` is how many sounds the reader made where
    the reference had its own. Every row uses `-` for a word with no sound the
    model knows, which is what the scorer already prints for a word it cannot
    ask about.

    design/384 - `slot_each` is every sound on its own, words barred apart. A
    word score cannot say *which* sound was missing, and that is the one thing a
    speaker about to re-read the word needs to know. design/388 made it the
    overlap of the two spreads.

    design/388 - `slot_top` is the phone's first gate: per sound, every native
    symbol at 20% or more as `native:reader` percents, spaced. Sounds are comma
    separated and words barred, so an empty sound is an empty field.

    Never raises. A missing answer leaves the rows empty and the code says why,
    and the phone then falls back to the rule it shipped with.
    """
    out = {
        "slot_sym": "",
        "slot_sure": "",
        "slot_floor": "",
        "slot_said": "",
        "slot_each": "",
        "slot_top": "",
    }
    groups_raw = [g.strip() for g in (target_phones or "").split("|")]
    if not any(groups_raw):
        return {**out, "sure_code": "no_target"}
    if sheet is None:
        return {**out, "sure_code": "no_sheet"}
    try:
        from sentence_reading.llm.hear_waveform import (
            parse_share_groups,
            sound_score_of,
        )

        groups = [g.split() for g in groups_raw]
        shares = parse_share_groups(target_shares, groups) if target_shares.strip() else None
        got = (
            sound_score_of(sheet, groups, shares)
            if shares is not None
            else sound_score_of(sheet, groups)
        )
    except Exception as exc:  # noqa: BLE001
        slug = re.sub(r"[^a-z0-9]+", "_", type(exc).__name__.lower())[:30]
        return {**out, "sure_code": slug or "failed"}
    if got is None:
        return {**out, "sure_code": "no_align"}
    keys = ("slot_sym", "slot_sure", "slot_floor", "slot_said")
    rows: dict[str, list[str]] = {k: [] for k in keys}
    # design/384 - sounds inside a word are spaced, words are barred. A word the
    # model knows no sound for is one dash, so the bars still count the words.
    each: list[str] = []
    tops: list[str] = []
    for one in got:
        if not one:
            for key in keys:
                rows[key].append("-")
            each.append("-")
            tops.append("-")
            continue
        rows["slot_sym"].append(f"{round(100 * one['sym'])}")
        rows["slot_sure"].append(f"{round(100 * one['sure'])}")
        rows["slot_floor"].append(f"{round(10000 * one['low'])}")
        rows["slot_said"].append(f"{int(one['said'])}")
        # A producer that reported no per-sound values is a dash, like a word
        # with no sound at all: the bars have to keep counting the words.
        mine = one.get("each") or []
        each.append(" ".join(f"{round(100 * v)}" for v in mine) or "-")
        top = one.get("top")
        tops.append(
            ",".join(
                " ".join(f"{round(100 * a)}:{round(100 * b)}" for a, b in sound)
                for sound in top
            )
            if isinstance(top, list) and len(top) == len(mine)
            else "-"
        )
    return {
        **{k: " ".join(v) for k, v in rows.items()},
        "slot_each": "|".join(each),
        "slot_top": "|".join(tops),
        "sure_code": "ok",
    }


@app.post("/api/stt/recognize")
async def stt_recognize(request: Request, file: UploadFile = File(...),
    expected: str = Form(""),
    sample_round: int = Form(0),
    sample_line: str = Form(""),
    sample_chunk: int = Form(-1),
    sample_expected: str = Form(""),
    skill_tier: int = Form(-1),
    skill_density: int = Form(0),
    tts_voice: str = Form(""),
    tts_rate: float = Form(0.0),
    # design/381 - the per-word reference sounds the phone already holds, joined
    # by `|` in the order it will score them. Sending them rather than rebuilding
    # them here keeps the answer lined up with the phone's own slots by
    # construction, and costs a few hundred characters.
    target_phones: str = Form(""),
    # design/388 — the native spread of each reference sound, one slot per
    # sound. Words barred apart like target_phones, sounds comma separated.
    # Empty means the phone is still holding an older reference.
    target_shares: str = Form(""),
) -> dict:
    """연습 오디오 → 발음 기호 (CTC). 전사·점수 없음 (design/370)."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    from sentence_reading.llm.hear_waveform import (
        hear_phones_report,
        hear_phones_sheet,
    )

    # design/370 — the sounds are what this route is for, and the waveform model
    # needs nothing from Gemini to produce them. It used to run behind a Gemini
    # gate and an early return, so a Gemini outage took the sounds down with it
    # even though Gemini had no part in making them.
    try:
        data = await file.read()
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "error": "recognize_failed",
            "message": str(exc)[:200],
        }
    mime = file.content_type or "application/octet-stream"
    waveform = ""
    hear_report: dict = {"hear_code": "call_failed", "hear_detail": "none"}
    sheet = None
    try:
        if (target_phones or "").strip():
            waveform, sheet, hear_report = await asyncio.to_thread(
                hear_phones_sheet, data
            )
        else:
            waveform, hear_report = await asyncio.to_thread(
                hear_phones_report, data
            )
    except Exception as exc:  # noqa: BLE001
        waveform = ""
        hear_report = {
            "hear_code": "call_failed",
            "hear_detail": type(exc).__name__.lower(),
        }
    # design/418 - the browser sends WebM/Opus; ffmpeg reads both.
    hear_report["hear_mime_ok"] = (
        1 if any(k in (mime or "").lower() for k in ("mp4", "webm")) else 0
    )
    _emit_hear_row("stt_recognize", hear_report)
    # design/368 — this used to fall back to eSpeak reading the transcript aloud,
    # which turned the sound compare into a spelling compare wearing a costume
    # and gave no sign it had happened. An empty answer is the honest one.
    phones = waveform
    # `expected` is optional on this route and practice does not send it, so a
    # sample take carries its own target or the sidecar has no answer key.
    _sample_expected = sample_expected if isinstance(sample_expected, str) else ""
    if not _sample_expected.strip() and isinstance(expected, str):
        _sample_expected = expected
    await _keep_sample_take(
        data=data,
        mime=mime,
        expected=_sample_expected,
        # design/370 — no transcript is made any more. The sidecar keeps the
        # field so the 619 takes already in the bucket stay readable.
        heard="",
        phones=phones,
        hear_report=hear_report,
        sample_round=sample_round,
        sample_line=sample_line,
        sample_chunk=sample_chunk,
        skill_tier=skill_tier,
        skill_density=skill_density,
        tts_voice=tts_voice,
        tts_rate=tts_rate,
    )
    out: dict = {
        "ok": True,
        "heard_phones": phones,
        "engine": "wav2vec2_ctc",
        "waveform_phones": 1 if waveform else 0,
        "hear_code": str(hear_report.get("hear_code") or "none"),
        "hear_detail": str(hear_report.get("hear_detail") or "none"),
        # design/381·382 - the model's own certainty per reference sound, and
        # the score built from it, in the order the sounds were sent.
        **_slot_certainty(sheet, target_phones, target_shares),
    }
    assert "score" not in out
    assert "heard" not in out
    return out



@app.post("/api/mate/resolve")
async def mate_resolve(payload: dict = Body(...)) -> dict:
    """design/251 — OA/SI candidate URLs only (no publisher PDF bytes)."""
    from sentence_reading.llm.mate_resolve import resolve_mate

    if not isinstance(payload, dict):
        return {
            "ok": False,
            "error": "invalid_payload",
            "candidates": [],
            "fallback_browser": "",
            "si_status": "unknown",
        }
    doi = payload.get("doi") if isinstance(payload.get("doi"), str) else ""
    want = payload.get("want") if isinstance(payload.get("want"), str) else "main"
    si_stem = payload.get("si_stem") if isinstance(payload.get("si_stem"), str) else None
    try:
        return await asyncio.to_thread(resolve_mate, doi, want, si_stem=si_stem)
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "error": "resolve_failed",
            "message": str(exc)[:200],
            "candidates": [],
            "fallback_browser": "",
            "si_status": "unknown",
        }


@app.post("/api/cite/resolve")
async def cite_resolve(payload: dict = Body(...)) -> dict:
    """문헌 문자열 → 원문 URL (design/41 · DOI · Crossref · Scholar)."""
    from sentence_reading.llm.crossref_resolve import resolve_citation

    text = payload.get("text") if isinstance(payload, dict) else None
    if text is None:
        text = ""
    if not isinstance(text, str):
        return {"ok": False, "error": "invalid_text", "url": "", "source": ""}
    try:
        result = await asyncio.to_thread(resolve_citation, text)
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "error": "resolve_failed",
            "message": str(exc)[:200],
            "url": "",
            "source": "",
        }
    return result




@app.post("/api/translate/batch")
async def translate_batch(request: Request, payload: dict = Body(...)) -> dict:
    """design/188 — EN→KO batch for local-SoT residual fill (Google NMT)."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    from sentence_reading.llm.translate_google import (
        google_translate_available,
        translate_batch_en_to_ko,
    )

    if not google_translate_available():
        return {"ok": False, "error": "translate_unavailable"}
    if not isinstance(payload, dict):
        return {"ok": False, "error": "invalid_payload"}
    raw = payload.get("texts")
    if not isinstance(raw, list):
        return {"ok": False, "error": "invalid_texts"}
    texts: list[str] = []
    for item in raw[:500]:
        if isinstance(item, str):
            texts.append(item)
        else:
            texts.append("" if item is None else str(item))
    if not texts:
        return {"ok": False, "error": "empty_texts"}
    try:
        out = await asyncio.to_thread(translate_batch_en_to_ko, texts)
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "error": "translate_failed",
            "message": str(exc)[:200],
        }
    kos = [("" if v is None else str(v)) for v in out]
    while len(kos) < len(texts):
        kos.append("")
    return {"ok": True, "ko": kos[: len(texts)], "n": len(texts)}


@app.post("/api/translate")
async def translate_sentence(request: Request, payload: dict = Body(...)) -> dict:
    """영→한 번역 (design/35 simple · design/36 pipeline 기본)."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    from sentence_reading.llm.translate import translate_dispatch

    if not translate_available():
        return {"ok": False, "error": "translate_unavailable"}
    text = payload.get("text") if isinstance(payload, dict) else None
    if text is None:
        text = ""
    if not isinstance(text, str):
        return {"ok": False, "error": "invalid_text"}
    mode = "pipeline"
    if isinstance(payload, dict) and payload.get("mode") is not None:
        mode = str(payload.get("mode") or "pipeline")
    try:
        result = await asyncio.to_thread(translate_dispatch, text, mode)
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "error": "translate_failed",
            "message": str(exc)[:200],
        }
    if not result.get("ok"):
        return result
    return {
        "ok": True,
        "ko": result["ko"],
        "source_lang": "en",
        "target_lang": "ko",
        "mode": result.get("mode") or mode,
        "cached": bool(result.get("cached")),
        "stages_done": list(result.get("stages_done") or []),
    }


@app.get("/api/usage")
def usage_me(request: Request) -> dict:
    """관리자만: 본인 사용량 · 추정 비용 (일반 유저 UI/API 비공개)."""
    from sentence_reading.llm.usage_meter import is_admin_email, public_usage

    user = _request_user(request)
    if not user:
        return {"ok": False, "error": "auth_required"}
    if not is_admin_email(user.email):
        return {"ok": False, "error": "forbidden"}
    return public_usage(user.uid, email=user.email or "")


@app.get("/api/usage/admin")
def usage_admin(request: Request) -> dict:
    """관리자: 전체 유저 사용량."""
    from sentence_reading.llm.usage_meter import admin_usage_report, is_admin_email

    user = _request_user(request)
    if not user:
        return {"ok": False, "error": "auth_required"}
    if not is_admin_email(user.email):
        return {"ok": False, "error": "forbidden"}
    return admin_usage_report()




@access_routes.router.get("/api/access/status")
def access_status(request: Request) -> dict:
    user = _request_user(request)
    # WHY: Settings「새로고침」must see Allow minted on another instance (design/69)
    if user is not None:
        try:
            refresh_access_gate_from_gcs(force=False)
        except Exception:
            pass
    return {
        "ok": True,
        **public_access_view(
            user.uid if user else None,
            email=(user.email if user else "") or "",
            is_admin=_is_admin_user(user),
        ),
    }


@access_routes.router.post("/api/access/invite")
async def access_invite(request: Request, payload: dict = Body(...)) -> JSONResponse:
    user = _request_user(request)
    if user is None:
        return JSONResponse(
            status_code=401,
            content={
                "ok": False,
                "error": "auth_required",
                "message": "로그인 후 초대 코드를 입력하세요.",
            },
        )
    code = str(payload.get("code") or "") if isinstance(payload, dict) else ""
    try:
        view = redeem_invite(
            user.uid, code, email=user.email or "", name=user.name or ""
        )
    except ValueError as exc:
        code_e = str(exc)
        messages = {
            "gate_disabled": "액세스 게이트가 꺼져 있습니다.",
            "empty_code": "초대 코드를 입력하세요.",
            "bad_code": "초대 코드가 올바르지 않습니다.",
            "code_used": "이미 사용된 초대 코드입니다.",
            "code_revoked": "폐기된 초대 코드입니다.",
            "code_expired": "만료된 초대 코드입니다. 관리자에게 새 코드를 요청하세요.",
            "rate_limited": "시도가 너무 많습니다. 잠시 후 다시 시도하세요.",
            "auth_required": "로그인이 필요합니다.",
        }
        status = 400
        if code_e == "bad_code":
            status = 403
        if code_e == "gate_disabled":
            status = 503
        if code_e in ("code_used", "code_revoked", "code_expired"):
            status = 409
        if code_e == "rate_limited":
            status = 429
        return JSONResponse(
            status_code=status,
            content={
                "ok": False,
                "error": code_e,
                "message": messages.get(code_e, code_e),
            },
        )
    return JSONResponse(
        {
            "ok": True,
            "access": view,
            "message": "pending" if view.get("status") == "pending" else "ok",
        }
    )


@access_routes.router.get("/api/access/admin/pending")
def access_admin_pending(request: Request) -> JSONResponse:
    user = _request_user(request)
    if user is None or not _is_admin_user(user):
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "error": "admin_required",
                "message": "관리자만 볼 수 있습니다.",
            },
        )
    return JSONResponse({"ok": True, "pending": list_pending()})


@access_routes.router.get("/api/access/admin/notifications")
def access_admin_notifications(request: Request, limit: int = 50) -> JSONResponse:
    user = _request_user(request)
    if user is None or not _is_admin_user(user):
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "error": "admin_required",
                "message": "관리자만 볼 수 있습니다.",
            },
        )
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        lim = 50
    return JSONResponse({"ok": True, "events": list_events(limit=lim)})





@app.post("/api/evidence/ingest")
async def evidence_ingest(request: Request, payload: dict = Body(None)) -> JSONResponse:
    """design/169 — client → evidence JSONL (write-only; no GET list)."""
    from sentence_reading.llm import evidence_bus as eb

    if not eb.evidence_bus_enabled():
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "error": "evidence_bus_off",
                "message": "증거 수집이 꺼져 있습니다.",
            },
        )
    user = _request_user(request)
    if user is None:
        return JSONResponse(
            status_code=401,
            content={
                "ok": False,
                "error": "auth_required",
                "message": "로그인 후 이용해 주세요.",
            },
        )
    if not isinstance(payload, dict):
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "bad_json", "message": "잘못된 요청입니다."},
        )
    raw_events = payload.get("events")
    if not isinstance(raw_events, list):
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "bad_events",
                "message": "events 배열이 필요합니다.",
            },
        )
    accepted, dropped = eb.ingest_client_batch(raw_events, owner_uid=user.uid)
    return JSONResponse(
        {"ok": True, "accepted": int(accepted), "dropped": int(dropped)}
    )


@app.post("/api/errors/report")
async def errors_report(request: Request, payload: dict = Body(None)) -> JSONResponse:
    """Client → cloud error log (design/130). Auth required; uid from session only."""
    from sentence_reading.llm import error_logs as errlog

    # WHY: kill switch — do not accept when ops disabled the pipeline.
    if not errlog.cloud_error_logs_enabled():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "cloud_error_logs_off",
                "message": "오류 로그 수집이 꺼져 있습니다.",
            },
        )
    user = _request_user(request)
    if user is None:
        return JSONResponse(
            status_code=401,
            content={
                "ok": False,
                "error": "auth_required",
                "message": "로그인 후 이용해 주세요.",
            },
        )
    if not isinstance(payload, dict):
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "bad_json", "message": "잘못된 요청입니다."},
        )
    if not errlog.check_report_rate(user.uid):
        return JSONResponse(
            status_code=429,
            content={
                "ok": False,
                "error": "rate_limited",
                "message": "오류 보고가 너무 잦습니다. 잠시 후 다시 시도해 주세요.",
            },
        )
    event = errlog.normalize_event(payload, uid=user.uid, email=user.email)
    if event is None:
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "bad_event",
                "message": "오류 내용이 비어 있거나 올바르지 않습니다.",
            },
        )
    stored = errlog.append_event(event)
    return JSONResponse({"ok": True, "id": stored.get("id")})


@app.get("/api/errors/admin")
def errors_admin_list(request: Request, limit: int = 50) -> JSONResponse:
    """Admin-only: newest error events (includes other users)."""
    from sentence_reading.llm import error_logs as errlog

    if not errlog.cloud_error_logs_enabled():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "cloud_error_logs_off",
                "message": "오류 로그 수집이 꺼져 있습니다.",
            },
        )
    user = _request_user(request)
    if user is None or not _is_admin_user(user):
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "error": "admin_required",
                "message": "관리자만 볼 수 있습니다.",
            },
        )
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        lim = 50
    return JSONResponse({"ok": True, "events": errlog.list_events(limit=lim)})


@app.get("/api/errors/admin/badge")
def errors_admin_badge(request: Request) -> JSONResponse:
    """Admin-only unread count since last seen (settings badge)."""
    from sentence_reading.llm import error_logs as errlog

    if not errlog.cloud_error_logs_enabled():
        return JSONResponse({"ok": True, "count": 0, "enabled": False})
    user = _request_user(request)
    if user is None or not _is_admin_user(user):
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "error": "admin_required",
                "message": "관리자만 볼 수 있습니다.",
            },
        )
    return JSONResponse({"ok": True, "count": errlog.badge_count(), "enabled": True})


@app.post("/api/errors/admin/seen")
def errors_admin_seen(request: Request) -> JSONResponse:
    """Admin marks badge cleared."""
    from sentence_reading.llm import error_logs as errlog

    if not errlog.cloud_error_logs_enabled():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "cloud_error_logs_off",
                "message": "오류 로그 수집이 꺼져 있습니다.",
            },
        )
    user = _request_user(request)
    if user is None or not _is_admin_user(user):
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "error": "admin_required",
                "message": "관리자만 처리할 수 있습니다.",
            },
        )
    ts = errlog.mark_seen_now()
    return JSONResponse({"ok": True, "seen_unix": ts})


@app.get("/api/ops/ingest/jobs/stuck")
def ops_ingest_jobs_stuck(
    request: Request,
    limit: int = 50,
    job_id: str = "",
) -> JSONResponse:
    """design/168e J1.7 — admin: stuck jobs (memory + optional GCS job_id)."""
    from sentence_reading.llm import ingest_jobs_gcs as ij

    user = _request_user(request)
    if user is None or not _is_admin_user(user):
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "error": "admin_required",
                "message": "관리자만 볼 수 있습니다.",
            },
        )
    try:
        lim = max(1, min(int(limit), 200))
    except (TypeError, ValueError):
        lim = 50
    rows: list[dict] = []
    source = "memory"
    jid_q = (job_id or "").strip()
    if jid_q:
        if not ij.valid_job_id(jid_q):
            return JSONResponse(
                status_code=400,
                content={
                    "ok": False,
                    "error": "bad_job_id",
                    "message": "job_id 형식이 올바르지 않습니다.",
                },
            )
        job = _JOBS.get(jid_q)
        src = "memory"
        if job is None:
            loaded = ij.load_ingest_job(jid_q, owner_uid=user.uid)
            if loaded is not None:
                job = loaded
                src = "gcs"
        if job is None:
            return JSONResponse(
                status_code=404,
                content={
                    "ok": False,
                    "error": "job_not_found",
                    "message": "작업을 찾을 수 없습니다.",
                },
            )
        stuck, reason = ij.job_is_stuck(job)
        if stuck:
            rows.append(ij.public_stuck_row(jid_q, job, stuck_reason=reason))
        return JSONResponse({"ok": True, "jobs": rows, "source": src})

    for jid, job in list(_JOBS.items()):
        if not isinstance(job, dict):
            continue
        stuck, reason = ij.job_is_stuck(job)
        if not stuck:
            continue
        rows.append(ij.public_stuck_row(jid, job, stuck_reason=reason))
        if len(rows) >= lim:
            break
    return JSONResponse({"ok": True, "jobs": rows, "source": source})


@app.get("/api/ops/cache/{cache_id}/integrity")
def ops_cache_integrity(
    request: Request,
    cache_id: str,
    job_id: str = "",
    emit: int = 0,
    repair_counts: int = 0,
) -> JSONResponse:
    """design/168e J1.8 — admin T1–T10 audit; 168f optional count sync."""
    from sentence_reading.cache.paper_cache import (
        get_index_entry,
        load_cached_session,
        sync_index_counts_from_session,
    )
    from sentence_reading.llm import ingest_jobs_gcs as ij
    from sentence_reading.llm.ingest_integrity import (
        audit_cache,
        emit_violations,
        violations_to_public,
    )

    user = _request_user(request)
    if user is None or not _is_admin_user(user):
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "error": "admin_required",
                "message": "관리자만 볼 수 있습니다.",
            },
        )
    cid = (cache_id or "").strip()
    if not re.fullmatch(r"[a-zA-Z0-9]{8,32}", cid):
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "bad_cache_id",
                "message": "cache_id 형식이 올바르지 않습니다.",
            },
        )
    entry = get_index_entry(cid)
    loaded = load_cached_session(cid, load_images=False)
    if entry is None and loaded is None:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "cache_not_found",
                "message": "캐시를 찾을 수 없습니다.",
            },
        )
    repaired = None
    if int(repair_counts or 0) == 1:
        repaired = sync_index_counts_from_session(cid)
        entry = get_index_entry(cid) or entry
    job = None
    jid = (job_id or "").strip()
    if jid:
        if not ij.valid_job_id(jid):
            return JSONResponse(
                status_code=400,
                content={
                    "ok": False,
                    "error": "bad_job_id",
                    "message": "job_id 형식이 올바르지 않습니다.",
                },
            )
        job = _JOBS.get(jid) or ij.load_ingest_job(jid, owner_uid=user.uid)
    violations = audit_cache(cid, job=job if isinstance(job, dict) else None)
    if int(emit or 0) == 1:
        emit_violations(
            violations,
            job_id=jid,
            cache_id=cid,
            owner_uid=user.uid,
        )
    body: dict = {
        "ok": True,
        "cache_id": cid,
        "violation_count": len(violations),
        "violations": violations_to_public(violations),
    }
    if repaired is not None:
        body["repaired_counts"] = {
            "figure_count": repaired.get("figure_count"),
            "sentence_count": repaired.get("sentence_count"),
        }
    return JSONResponse(body)


@access_routes.router.post("/api/access/admin/mint")
async def access_admin_mint(request: Request, payload: dict = Body(None)) -> JSONResponse:
    """Mint one OTP-style invite (XXXX-XXXX). Plaintext returned once."""
    user = _request_user(request)
    if user is None or not _is_admin_user(user):
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "error": "admin_required",
                "message": "관리자만 초대 코드를 발급할 수 있습니다.",
            },
        )
    note = ""
    if isinstance(payload, dict):
        note = str(payload.get("note") or "")
    try:
        minted = mint_invite_code(
            admin_uid=user.uid, admin_email=user.email or "", note=note
        )
    except ValueError as exc:
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": str(exc), "message": str(exc)},
        )
    return JSONResponse(
        {
            "ok": True,
            "code": minted["code"],
            "created_at": minted["created_at"],
            "expires_at": minted.get("expires_at"),
            "ttl_seconds": minted.get("ttl_seconds"),
            "single_use": True,
            "message": "이 코드는 지금만 표시됩니다. 만료 전·1회만 사용하세요.",
        }
    )


@access_routes.router.get("/api/access/admin/invites")
def access_admin_invites(request: Request, limit: int = 20) -> JSONResponse:
    user = _request_user(request)
    if user is None or not _is_admin_user(user):
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "error": "admin_required",
                "message": "관리자만 볼 수 있습니다.",
            },
        )
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        lim = 20
    return JSONResponse({"ok": True, "open": list_open_invite_meta(limit=lim)})


@access_routes.router.post("/api/access/admin/decide")
async def access_admin_decide(
    request: Request, payload: dict = Body(...)
) -> JSONResponse:
    user = _request_user(request)
    if user is None or not _is_admin_user(user):
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "error": "admin_required",
                "message": "관리자만 처리할 수 있습니다.",
            },
        )
    if not isinstance(payload, dict):
        payload = {}
    uid = str(payload.get("uid") or "")
    decision = str(payload.get("decision") or payload.get("action") or "")
    note = str(payload.get("note") or "")
    try:
        view = decide_access(
            uid,
            decision,
            admin_uid=user.uid,
            admin_email=user.email or "",
            note=note,
        )
    except ValueError as exc:
        code_e = str(exc)
        status = 404 if code_e == "user_not_found" else 400
        return JSONResponse(
            status_code=status,
            content={"ok": False, "error": code_e, "message": code_e},
        )
    return JSONResponse({"ok": True, "access": view})


@auth_routes.router.post("/api/auth/logout")
def auth_logout() -> JSONResponse:
    resp = JSONResponse({"ok": True, "message": "logged_out"})
    resp.delete_cookie(COOKIE_NAME, path="/", secure=cookie_secure(), samesite="lax")
    return resp


# After handlers are decorated — include snapshots the route tables.
app.include_router(auth_routes.router)
app.include_router(access_routes.router)


@app.get("/api/voice/blobs")
async def voice_blob_get(request: Request, key: str = "") -> Response:
    """
    blobKey → 오디오 bytes (GCS). IDB miss 시 클라이언트가 호출.
    """
    if auth_enabled() and _request_user(request) is None:
        return JSONResponse(
            status_code=401,
            content={
                "ok": False,
                "available": False,
                "needs_auth": True,
                "error": "auth_required",
                "message": "로그인 후 목소리를 동기화합니다.",
            },
        )
    st = gcs_status()
    if not st.get("enabled") or not st.get("ready"):
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "available": False,
                "error": "gcs_unavailable",
                "message": st.get("message"),
            },
        )
    blob_key = (key or "").strip()
    if not blob_key or len(blob_key) > VOICE_BLOB_KEY_MAX:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "bad_key", "message": "invalid blob key"},
        )
    data = download_voice_blob(blob_key)
    if not data:
        return JSONResponse(
            status_code=404,
            content={"ok": False, "error": "not_found", "message": "voice blob missing"},
        )
    return Response(content=data, media_type="application/octet-stream")


@app.put("/api/voice/blobs")
async def voice_blob_put(request: Request, key: str = "") -> JSONResponse:
    """
    녹음 blob → GCS. query `key` = 노트 store 의 blobKey.
    """
    _sh_ref = None
    try:
        from sentence_reading.llm.shadowing_local_sot import (
            refuse_shadowing_cloud_write_if_local_sot as _refuse_sh,
        )
        _sh_ref = _refuse_sh()
    except Exception:
        _sh_ref = None
    if _sh_ref is not None:
        try:
            from sentence_reading.llm.evidence_bus import emit as _eb_emit
            _eb_emit("shadowing_sync_refused", severity="lifecycle", ok=False, code="shadowing_local_sot")
        except Exception:
            pass
        return JSONResponse(status_code=409, content=_sh_ref)
    if auth_enabled() and _request_user(request) is None:
        return JSONResponse(
            {
                "ok": True,
                "available": False,
                "needs_auth": True,
                "uploaded": False,
                "message": "로그인 후 목소리를 동기화합니다.",
            }
        )
    st = gcs_status()
    if not st.get("enabled") or not st.get("ready"):
        return JSONResponse(
            {
                "ok": True,
                "available": False,
                "uploaded": False,
                "message": st.get("message"),
            }
        )
    blob_key = (key or "").strip()
    if not blob_key or len(blob_key) > VOICE_BLOB_KEY_MAX:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "bad_key", "message": "invalid blob key"},
        )
    body = await request.body()
    if not body:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "empty_body", "message": "empty audio"},
        )
    if len(body) > VOICE_BLOB_MAX_BYTES:
        return JSONResponse(
            status_code=413,
            content={
                "ok": False,
                "error": "too_large",
                "message": f"max {VOICE_BLOB_MAX_BYTES} bytes",
            },
        )
    ctype = (request.headers.get("content-type") or "application/octet-stream").split(";")[
        0
    ].strip()
    ok = upload_voice_blob(blob_key, body, content_type=ctype or "application/octet-stream")
    return JSONResponse(
        {
            "ok": True,
            "available": True,
            "uploaded": bool(ok),
            "message": "ok" if ok else "upload_failed",
        }
    )


@app.get("/api/notes/sync")
def notes_sync_get(request: Request) -> dict:
    """GCS 노트 store pull. 버킷 미설정·미준비면 available=false."""
    if auth_enabled() and _request_user(request) is None:
        return {
            "ok": True,
            "available": False,
            "needs_auth": True,
            "store": None,
            "message": "Google 로그인 후 클라우드 노트를 동기화합니다.",
        }
    st = gcs_status()
    if not st.get("enabled") or not st.get("ready"):
        return {
            "ok": True,
            "available": False,
            "store": None,
            "message": st.get("message"),
        }
    if st.get("notes_object") is None:
        return {
            "ok": True,
            "available": False,
            "needs_auth": True,
            "store": None,
            "message": "로그인된 사용자 칸이 없습니다.",
        }
    store = download_notes_store()
    return {
        "ok": True,
        "available": True,
        "store": store if store is not None else empty_notes_store(),
        "message": "ok",
    }


@app.put("/api/notes/sync")
async def notes_sync_put(request: Request, payload: dict = Body(...)) -> JSONResponse:
    """
    로컬 store push — remote∪local 병합 후 GCS 업로드, 병합본 반환.
    """
    if auth_enabled() and _request_user(request) is None:
        return JSONResponse(
            {
                "ok": True,
                "available": False,
                "needs_auth": True,
                "store": payload.get("store") if isinstance(payload, dict) else None,
                "message": "Google 로그인 후 클라우드 노트를 동기화합니다.",
            }
        )
    st = gcs_status()
    if not st.get("enabled") or not st.get("ready"):
        return JSONResponse(
            {
                "ok": True,
                "available": False,
                "store": payload.get("store") if isinstance(payload, dict) else None,
                "message": st.get("message"),
            }
        )
    if st.get("notes_object") is None:
        return JSONResponse(
            {
                "ok": True,
                "available": False,
                "needs_auth": True,
                "store": payload.get("store") if isinstance(payload, dict) else None,
                "message": "로그인된 사용자 칸이 없습니다.",
            }
        )
    local = payload.get("store") if isinstance(payload, dict) else None
    if not isinstance(local, dict):
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "bad_store", "message": "store object required"},
        )
    refused = refuse_notes_push_if_local_sot()
    if refused is not None:
        try:
            from sentence_reading.llm.evidence_bus import emit as _eb_emit
            _eb_emit("notes_sync_refused", severity="lifecycle", ok=False, code="notes_local_sot")
        except Exception:
            pass
        return JSONResponse(status_code=409, content=refused)
    try:
        merged = push_notes_store(local)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse(
            status_code=502,
            content={
                "ok": False,
                "error": "notes_sync_failed",
                "message": str(exc)[:300],
            },
        )
    return JSONResponse({"ok": True, "available": True, "store": merged, "message": "ok"})


@app.get("/api/bookmarks/sync")
def bookmarks_sync_get(request: Request) -> dict:
    """GCS 북마크 store pull."""
    if auth_enabled() and _request_user(request) is None:
        return {
            "ok": True,
            "available": False,
            "needs_auth": True,
            "store": None,
            "message": "로그인 후 북마크를 동기화합니다.",
        }
    st = gcs_status()
    if not st.get("enabled") or not st.get("ready"):
        return {
            "ok": True,
            "available": False,
            "store": None,
            "message": st.get("message"),
        }
    if st.get("bookmarks_object") is None:
        return {
            "ok": True,
            "available": False,
            "needs_auth": True,
            "store": None,
            "message": "로그인된 사용자 칸이 없습니다.",
        }
    store = download_bookmarks_store()
    return {
        "ok": True,
        "available": True,
        "store": store if store is not None else empty_bookmarks_store(),
        "message": "ok",
    }


@app.put("/api/bookmarks/sync")
async def bookmarks_sync_put(request: Request, payload: dict = Body(...)) -> JSONResponse:
    """로컬 bookmark store push — remote∪local 병합 후 GCS 업로드."""
    if auth_enabled() and _request_user(request) is None:
        return JSONResponse(
            {
                "ok": True,
                "available": False,
                "needs_auth": True,
                "store": payload.get("store") if isinstance(payload, dict) else None,
                "message": "로그인 후 북마크를 동기화합니다.",
            }
        )
    st = gcs_status()
    if not st.get("enabled") or not st.get("ready"):
        return JSONResponse(
            {
                "ok": True,
                "available": False,
                "store": payload.get("store") if isinstance(payload, dict) else None,
                "message": st.get("message"),
            }
        )
    if st.get("bookmarks_object") is None:
        return JSONResponse(
            {
                "ok": True,
                "available": False,
                "needs_auth": True,
                "store": payload.get("store") if isinstance(payload, dict) else None,
                "message": "로그인된 사용자 칸이 없습니다.",
            }
        )
    local = payload.get("store") if isinstance(payload, dict) else None
    if not isinstance(local, dict):
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "bad_store", "message": "store object required"},
        )
    refused = refuse_bookmarks_push_if_local_sot()
    if refused is not None:
        try:
            from sentence_reading.llm.evidence_bus import emit as _eb_emit
            _eb_emit("bookmarks_sync_refused", severity="lifecycle", ok=False, code="bookmarks_local_sot")
        except Exception:
            pass
        return JSONResponse(status_code=409, content=refused)
    try:
        merged = push_bookmarks_store(local)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse(
            status_code=502,
            content={
                "ok": False,
                "error": "bookmarks_sync_failed",
                "message": str(exc)[:300],
            },
        )
    return JSONResponse({"ok": True, "available": True, "store": merged, "message": "ok"})


def _practice_sync_unavailable(
    *,
    needs_auth: bool = False,
    store=None,
    message: str | None = None,
) -> dict:
    out: dict = {
        "ok": True,
        "available": False,
        "store": store,
        "message": message or "practice sync unavailable",
    }
    if needs_auth:
        out["needs_auth"] = True
    return out


@app.get("/api/practice/focus/sync")
def practice_focus_sync_get(request: Request) -> dict:
    """design/250 — pull focus calendar history from GCS."""
    if auth_enabled() and _request_user(request) is None:
        return _practice_sync_unavailable(
            needs_auth=True,
            message="로그인 후 집중 이력을 동기화합니다.",
        )
    st = gcs_status()
    if not st.get("enabled") or not st.get("ready"):
        return _practice_sync_unavailable(message=st.get("message"))
    if st.get("practice_focus_object") is None:
        return _practice_sync_unavailable(
            needs_auth=True,
            message="로그인된 사용자 칸이 없습니다.",
        )
    store = download_focus_store()
    return {
        "ok": True,
        "available": True,
        "store": store if store is not None else empty_focus_store(),
        "message": "ok",
    }


@app.put("/api/practice/focus/sync")
async def practice_focus_sync_put(request: Request, payload: dict = Body(...)) -> JSONResponse:
    """design/250 — push+merge focus calendar history."""
    if auth_enabled() and _request_user(request) is None:
        return JSONResponse(
            _practice_sync_unavailable(
                needs_auth=True,
                store=payload.get("store") if isinstance(payload, dict) else None,
                message="로그인 후 집중 이력을 동기화합니다.",
            )
        )
    st = gcs_status()
    if not st.get("enabled") or not st.get("ready"):
        return JSONResponse(
            _practice_sync_unavailable(
                store=payload.get("store") if isinstance(payload, dict) else None,
                message=st.get("message"),
            )
        )
    if st.get("practice_focus_object") is None:
        return JSONResponse(
            _practice_sync_unavailable(
                needs_auth=True,
                store=payload.get("store") if isinstance(payload, dict) else None,
                message="로그인된 사용자 칸이 없습니다.",
            )
        )
    local = payload.get("store") if isinstance(payload, dict) else None
    if not isinstance(local, dict):
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "bad_store", "message": "store object required"},
        )
    try:
        merged = push_focus_store(local)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse(
            status_code=502,
            content={
                "ok": False,
                "error": "practice_focus_sync_failed",
                "message": str(exc)[:300],
            },
        )
    return JSONResponse({"ok": True, "available": True, "store": merged, "message": "ok"})


@app.get("/api/practice/skill/sync")
def practice_skill_sync_get(request: Request) -> dict:
    """design/250 — pull practice skill state from GCS."""
    if auth_enabled() and _request_user(request) is None:
        return _practice_sync_unavailable(
            needs_auth=True,
            message="로그인 후 연습 난이도를 동기화합니다.",
        )
    st = gcs_status()
    if not st.get("enabled") or not st.get("ready"):
        return _practice_sync_unavailable(message=st.get("message"))
    if st.get("practice_skill_object") is None:
        return _practice_sync_unavailable(
            needs_auth=True,
            message="로그인된 사용자 칸이 없습니다.",
        )
    store = download_skill_store()
    return {
        "ok": True,
        "available": True,
        "store": store if store is not None else empty_skill_store(),
        "message": "ok",
    }


@app.put("/api/practice/skill/sync")
async def practice_skill_sync_put(request: Request, payload: dict = Body(...)) -> JSONResponse:
    """design/250 — push+merge practice skill state."""
    if auth_enabled() and _request_user(request) is None:
        return JSONResponse(
            _practice_sync_unavailable(
                needs_auth=True,
                store=payload.get("store") if isinstance(payload, dict) else None,
                message="로그인 후 연습 난이도를 동기화합니다.",
            )
        )
    st = gcs_status()
    if not st.get("enabled") or not st.get("ready"):
        return JSONResponse(
            _practice_sync_unavailable(
                store=payload.get("store") if isinstance(payload, dict) else None,
                message=st.get("message"),
            )
        )
    if st.get("practice_skill_object") is None:
        return JSONResponse(
            _practice_sync_unavailable(
                needs_auth=True,
                store=payload.get("store") if isinstance(payload, dict) else None,
                message="로그인된 사용자 칸이 없습니다.",
            )
        )
    local = payload.get("store") if isinstance(payload, dict) else None
    if not isinstance(local, dict):
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "bad_store", "message": "store object required"},
        )
    try:
        merged = push_skill_store(local)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse(
            status_code=502,
            content={
                "ok": False,
                "error": "practice_skill_sync_failed",
                "message": str(exc)[:300],
            },
        )
    return JSONResponse({"ok": True, "available": True, "store": merged, "message": "ok"})


@app.post("/api/bookmarks/local-migrate-ack")
async def bookmarks_local_migrate_ack(request: Request, payload: dict = Body(default={})) -> JSONResponse:
    """design/187 — client confirmed local SoT; wipe GCS bookmarks store."""
    from sentence_reading.llm.evidence_bus import emit as eb_emit
    from sentence_reading.llm.user_artifacts_local_sot import bookmarks_local_sot_enabled

    if not bookmarks_local_sot_enabled():
        return JSONResponse(status_code=409, content={"ok": False, "error": "local_sot_off"})
    if auth_enabled() and _request_user(request) is None:
        return JSONResponse(status_code=401, content={"ok": False, "error": "auth_required"})
    paper_n = 0
    if isinstance(payload, dict) and isinstance(payload.get("paper_n"), int):
        paper_n = max(0, int(payload["paper_n"]))
    eb_emit("bookmarks_local_migrate_start", severity="lifecycle", ok=True, details={"paper_n": paper_n})
    wiped = wipe_bookmarks_store()
    eb_emit(
        "bookmarks_cloud_wipe",
        severity="lifecycle",
        ok=bool(wiped),
        code="ok" if wiped else "wipe_failed",
        details={"paper_n": paper_n},
    )
    eb_emit(
        "bookmarks_local_migrate_done",
        severity="lifecycle",
        ok=bool(wiped),
        details={"wiped": 1 if wiped else 0},
    )
    return JSONResponse({"ok": bool(wiped), "wiped": bool(wiped)})


@app.post("/api/annotations/local-migrate-ack")
async def annotations_local_migrate_ack(request: Request, payload: dict = Body(default={})) -> JSONResponse:
    """design/187 — client confirmed local SoT; wipe GCS annotations store."""
    from sentence_reading.llm.evidence_bus import emit as eb_emit
    from sentence_reading.llm.user_artifacts_local_sot import annotations_local_sot_enabled

    if not annotations_local_sot_enabled():
        return JSONResponse(status_code=409, content={"ok": False, "error": "local_sot_off"})
    if auth_enabled() and _request_user(request) is None:
        return JSONResponse(status_code=401, content={"ok": False, "error": "auth_required"})
    paper_n = 0
    if isinstance(payload, dict) and isinstance(payload.get("paper_n"), int):
        paper_n = max(0, int(payload["paper_n"]))
    eb_emit("annotations_local_migrate_start", severity="lifecycle", ok=True, details={"paper_n": paper_n})
    wiped = wipe_annotations_store()
    eb_emit(
        "annotations_cloud_wipe",
        severity="lifecycle",
        ok=bool(wiped),
        code="ok" if wiped else "wipe_failed",
        details={"paper_n": paper_n},
    )
    eb_emit(
        "annotations_local_migrate_done",
        severity="lifecycle",
        ok=bool(wiped),
        details={"wiped": 1 if wiped else 0},
    )
    return JSONResponse({"ok": bool(wiped), "wiped": bool(wiped)})


@app.post("/api/notes/local-migrate-ack")
async def notes_local_migrate_ack(request: Request, payload: dict = Body(default={})) -> JSONResponse:
    """design/187 — client confirmed local notes archive; wipe GCS notes store."""
    from sentence_reading.llm.evidence_bus import emit as eb_emit
    from sentence_reading.llm.user_artifacts_local_sot import notes_local_sot_enabled

    if not notes_local_sot_enabled():
        return JSONResponse(status_code=409, content={"ok": False, "error": "local_sot_off"})
    if auth_enabled() and _request_user(request) is None:
        return JSONResponse(status_code=401, content={"ok": False, "error": "auth_required"})
    eb_emit("notes_local_migrate_start", severity="lifecycle", ok=True)
    wiped = wipe_notes_store()
    eb_emit(
        "notes_cloud_wipe",
        severity="lifecycle",
        ok=bool(wiped),
        code="ok" if wiped else "wipe_failed",
    )
    eb_emit(
        "notes_local_migrate_done",
        severity="lifecycle",
        ok=bool(wiped),
        details={"wiped": 1 if wiped else 0},
    )
    return JSONResponse({"ok": bool(wiped), "wiped": bool(wiped)})


@app.post("/api/shadowing/local-migrate-ack")
async def shadowing_local_migrate_ack(request: Request, payload: dict = Body(default={})) -> JSONResponse:
    """design/187 — client confirmed local shadowing/voice; wipe GCS prefixes."""
    from sentence_reading.llm.evidence_bus import emit as eb_emit
    from sentence_reading.llm.shadowing_local_sot import wipe_shadowing_and_voice_for_uid
    from sentence_reading.llm.user_artifacts_local_sot import shadowing_local_sot_enabled

    if not shadowing_local_sot_enabled():
        return JSONResponse(status_code=409, content={"ok": False, "error": "local_sot_off"})
    if auth_enabled() and _request_user(request) is None:
        return JSONResponse(status_code=401, content={"ok": False, "error": "auth_required"})
    eb_emit("shadowing_local_migrate_start", severity="lifecycle", ok=True)
    stats = wipe_shadowing_and_voice_for_uid()
    ok = bool(stats.get("ok"))
    eb_emit(
        "shadowing_cloud_wipe",
        severity="lifecycle",
        ok=ok,
        details={
            "shadowing_n": int(stats.get("shadowing_n") or 0),
            "voice_n": int(stats.get("voice_n") or 0),
        },
    )
    eb_emit("shadowing_local_migrate_done", severity="lifecycle", ok=ok, details=stats)
    return JSONResponse({"ok": ok, **{k: v for k, v in stats.items() if k != "ok"}})


def _annotations_paper_key(cache_id: str) -> str:
    return f"cache:{(cache_id or '').strip()}"


def _format_annotations_markdown(
    paper: dict,
    *,
    sentences_by_id: dict[str, dict],
    section_labels: dict[str, str] | None = None,
) -> str:
    lines: list[str] = []
    raw_sentences = paper.get("sentences")
    if not isinstance(raw_sentences, dict):
        return ""
    labels = section_labels or {}
    for key in sorted(raw_sentences.keys()):
        events = raw_sentences.get(key)
        if not isinstance(events, list):
            continue
        for ev in events:
            if not isinstance(ev, dict) or ev.get("deleted"):
                continue
            sid = str(ev.get("sentence_id") or "")
            row = sentences_by_id.get(sid) or {}
            text = plain_text(str(row.get("text") or ""))
            sec = labels.get(key) or key.split(":", 1)[0]
            pos = key.split(":", 1)[-1]
            lines.append(f"## {sec} · {pos}")
            if text:
                lines.append(f"> {text}")
            note = str(ev.get("note") or "").strip()
            if note:
                lines.append(f"📝 {note}")
            lines.append("")
    return "\n".join(lines).strip() + ("\n" if lines else "")


@app.get("/api/annotations/sync")
def annotations_sync_get(request: Request) -> dict:
    """GCS annotations store pull."""
    if auth_enabled() and _request_user(request) is None:
        return {
            "ok": True,
            "available": False,
            "needs_auth": True,
            "store": None,
            "message": "로그인 후 주석을 동기화합니다.",
        }
    st = gcs_status()
    if not st.get("enabled") or not st.get("ready"):
        return {
            "ok": True,
            "available": False,
            "store": None,
            "message": st.get("message"),
        }
    if st.get("annotations_object") is None:
        return {
            "ok": True,
            "available": False,
            "needs_auth": True,
            "store": None,
            "message": "로그인된 사용자 칸이 없습니다.",
        }
    store = download_annotations_store()
    return {
        "ok": True,
        "available": True,
        "store": store if store is not None else empty_annotations_store(),
        "message": "ok",
    }


@app.put("/api/annotations/sync")
async def annotations_sync_put(request: Request, payload: dict = Body(...)) -> JSONResponse:
    """로컬 annotation store push — remote∪local 병합 후 GCS 업로드."""
    if auth_enabled() and _request_user(request) is None:
        return JSONResponse(
            {
                "ok": True,
                "available": False,
                "needs_auth": True,
                "store": payload.get("store") if isinstance(payload, dict) else None,
                "message": "로그인 후 주석을 동기화합니다.",
            }
        )
    st = gcs_status()
    if not st.get("enabled") or not st.get("ready"):
        return JSONResponse(
            {
                "ok": True,
                "available": False,
                "store": payload.get("store") if isinstance(payload, dict) else None,
                "message": st.get("message"),
            }
        )
    if st.get("annotations_object") is None:
        return JSONResponse(
            {
                "ok": True,
                "available": False,
                "needs_auth": True,
                "store": payload.get("store") if isinstance(payload, dict) else None,
                "message": "로그인된 사용자 칸이 없습니다.",
            }
        )
    local = payload.get("store") if isinstance(payload, dict) else None
    if not isinstance(local, dict):
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "bad_store", "message": "store object required"},
        )
    refused = refuse_annotations_push_if_local_sot()
    if refused is not None:
        try:
            from sentence_reading.llm.evidence_bus import emit as _eb_emit
            _eb_emit("annotations_sync_refused", severity="lifecycle", ok=False, code="annotations_local_sot")
        except Exception:
            pass
        return JSONResponse(status_code=409, content=refused)
    try:
        merged = push_annotations_store(local)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse(
            status_code=502,
            content={
                "ok": False,
                "error": "annotations_sync_failed",
                "message": str(exc)[:300],
            },
        )
    return JSONResponse({"ok": True, "available": True, "store": merged, "message": "ok"})


@app.get("/api/annotations/export")
def annotations_export(
    request: Request,
    cache_id: str = "",
    format: str = "markdown",
) -> Response:
    """Export annotations for one paper (design/166 P1)."""
    if auth_enabled() and _request_user(request) is None:
        return JSONResponse(
            status_code=401,
            content={"ok": False, "error": "needs_auth", "message": "로그인이 필요합니다."},
        )
    cid = (cache_id or "").strip()
    if not cid:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "bad_cache_id", "message": "cache_id required"},
        )
    st = gcs_status()
    if not st.get("enabled") or not st.get("ready") or st.get("annotations_object") is None:
        return JSONResponse(
            status_code=503,
            content={"ok": False, "error": "unavailable", "message": st.get("message")},
        )
    store = download_annotations_store() or empty_annotations_store()
    papers = store.get("papers") or {}
    paper = papers.get(_annotations_paper_key(cid))
    if not isinstance(paper, dict):
        return JSONResponse({"ok": True, "content": "", "format": format})

    session, _info = load_cached_session(cid)
    sentences_by_id: dict[str, dict] = {}
    if session is not None:
        for s in session.sentences:
            sentences_by_id[s.id] = {"id": s.id, "text": s.text, "section": s.section}

    fmt = (format or "markdown").strip().lower()
    if fmt == "json":
        return JSONResponse({"ok": True, "format": "json", "paper": paper})
    md = _format_annotations_markdown(paper, sentences_by_id=sentences_by_id)
    return JSONResponse({"ok": True, "format": "markdown", "content": md})


@app.get("/api/session/mock")
def session_mock() -> dict:
    data = build_mock_session().to_public_dict()
    data["ok"] = True
    data["session_id"] = "ses_mock"
    data["debone"] = False
    return data


@app.get("/api/cache/papers")
def cache_papers(fresh: int = 0) -> dict:
    """보관된 논문 목록 (로컬 ∪ GCS index 메타).

    design/174 — ``fresh=1`` bypasses per-instance remote index TTL so mobile
    can re-list right after ingest when API cache still holds a pre-upload snapshot.
    """
    import logging
    import time

    _log = logging.getLogger(__name__)
    t0 = time.perf_counter()
    try:
        from sentence_reading.llm.papers_gcs import (
            invalidate_remote_index_cache,
            list_merged_paper_entries,
        )

        if int(fresh or 0) == 1:
            invalidate_remote_index_cache()
        papers = list_merged_paper_entries()
    except Exception:
        papers = list_cached_papers()
    _log.info(
        "cache_papers_handler total=%.3fs papers=%d",
        time.perf_counter() - t0,
        len(papers),
    )
    return {"ok": True, "papers": papers}




@app.get("/api/cache/papers/{cache_id}/figures/{figure_id}.png")
def cache_figure_png(request: Request, cache_id: str, figure_id: str) -> Response:
    """design/180+181 — raw PNG; self-contained session ensure (no data-URL window)."""
    import time

    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    from sentence_reading.cache.paper_cache import figure_png_lookup
    from sentence_reading.llm import evidence_bus as eb

    t0 = time.perf_counter()
    cid = (cache_id or "").strip()
    fid = (figure_id or "").strip()
    raw, reason, lookup_details = figure_png_lookup(cid, fid)
    elapsed_ms = max(0, int((time.perf_counter() - t0) * 1000))
    details = {
        "elapsed_ms": elapsed_ms,
        "bytes_n": len(raw) if raw else 0,
        "outcome": "ok" if raw else (reason or "miss")[:64],
        "session_ensured": int(lookup_details.get("session_ensured") or 0),
        "pull_ms": int(lookup_details.get("pull_ms") or 0),
        "read_ms": int(lookup_details.get("read_ms") or 0),
    }
    try:
        eb.emit(
            "figure_png_done",
            severity="boundary" if raw else "error",
            cache_id=cid,
            stage="png",
            ok=bool(raw),
            details=details,
            code="figure_png_done",
        )
    except Exception:  # noqa: BLE001
        pass
    if not raw:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "figure_missing",
                "message": "그림을 찾을 수 없습니다.",
                "reason": reason,
            },
        )
    return Response(
        content=raw,
        media_type="image/png",
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Asr-Figure-Bytes": str(len(raw)),
            "X-Asr-Elapsed-Ms": str(elapsed_ms),
        },
    )

_WARM_TEXTS_MAX = 600
_WARM_TEXT_CHARS = 2000


def _warm_texts_from(payload: object) -> list[str]:
    """design/383 - the sentences the caller says it is about to read."""
    raw = (payload or {}).get("texts") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        return []
    out = []
    for one in raw[:_WARM_TEXTS_MAX]:
        line = str(one or "").strip()[:_WARM_TEXT_CHARS]
        if line:
            out.append(line)
    return out


@app.post("/api/cache/papers/{cache_id}/sound-warm")
async def cache_sound_warm(
    request: Request,
    cache_id: str,
    payload: dict | None = Body(default=None),
) -> JSONResponse:
    """design/383 - a paper opened from the phone's own disk still needs warming.

    design/185 opens a paper the phone already has from the phone's own disk, so
    `/open` is never called and the design/378 warm never fires - for exactly the
    papers that need it most, the old ones, whose references nothing ever built.

    The phone sends the sentences because a paper on the phone may not be in this
    server's cache at all; `7d506b60fb6b` was not, and that is the shape of an old
    paper. A reference is filed under the sentence and the voice, never under the
    paper, so the sentences are the whole of what warming needs. Without them this
    falls back to the paper, which is all `/open` ever had.

    Answers before the building starts and says only why, so the phone can fire
    this and walk away.
    """
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    cid = (cache_id or "").strip()
    if not cid:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "bad_cache_id"},
        )
    texts = _warm_texts_from(payload)
    if texts:
        _warm_sound_refs(cid, texts=texts)
        return JSONResponse(content={"ok": True, "warm": "started", "n": len(texts)})
    try:
        from sentence_reading.llm.papers_gcs import refresh_paper_for_open

        refreshed, refresh_code = refresh_paper_for_open(cid)
    except Exception:  # noqa: BLE001
        refreshed, refresh_code = False, "gcs_pull_failed"
    if not refreshed:
        from sentence_reading.llm import evidence_bus as eb

        slug = re.sub(r"[^a-z0-9_]+", "_", str(refresh_code or "").lower())[:40]
        eb.emit(
            "sound_ref_warm",
            severity="lifecycle",
            cache_id=cid,
            stage="skip",
            ok=False,
            details={"warm_miss": slug or "no_paper"},
        )
        return JSONResponse(content={"ok": True, "warm": "no_paper"})
    _warm_sound_refs(cid)
    return JSONResponse(content={"ok": True, "warm": "started"})


@app.get("/api/cache/papers/{cache_id}/headings")
async def cache_headings(request: Request, cache_id: str) -> JSONResponse:
    """design/470 — the paper's heading list alone, for a device copy saved without it."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    from sentence_reading.paper_headings import stored_headings

    heads, code = await asyncio.to_thread(stored_headings, cache_id)
    status = {"ok": 200, "bad_cache_id": 400, "not_found": 404}.get(code, 502)
    return JSONResponse(
        status_code=status,
        content={"ok": code == "ok", "code": code, "headings": heads},
    )


@app.post("/api/cache/papers/{cache_id}/open")
async def cache_open(request: Request, cache_id: str) -> JSONResponse:
    """보관본을 즉시 세션으로 연다. 로컬 miss 시 GCS pull · KO 없으면 번역 백필."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    expired = _paper_retention_maybe_grace(cache_id)
    if expired is not None:
        return expired
    try:
        from sentence_reading.llm.papers_gcs import (
            paper_open_require_sentences,
            refresh_paper_for_open,
        )

        # design/121 — GCS ready → always pull owner object; pull fail → no local open.
        try:
            refreshed, refresh_code = refresh_paper_for_open(cache_id)
        except Exception:
            # EDGE: unexpected pull error → fail-closed (do not serve local).
            refreshed, refresh_code = False, "gcs_pull_failed"
        if not refreshed:
            if refresh_code == "bad_cache_id":
                return JSONResponse(
                    status_code=400,
                    content={
                        "ok": False,
                        "error": "bad_cache_id",
                        "message": "잘못된 보관 id입니다.",
                    },
                )
            # WHY: product 2A — local leftover must not look like a successful open.
            return JSONResponse(
                status_code=502,
                content={
                    "ok": False,
                    "error": "gcs_pull_failed",
                    "message": "클라우드에서 논문을 받지 못했습니다. 잠시 후 다시 시도해 주세요.",
                },
            )
        loaded = load_cached_session(cache_id, load_images=False)
        if loaded is None:
            return JSONResponse(
                status_code=404,
                content={
                    "ok": False,
                    "error": "cache_not_found",
                    "message": "보관된 논문을 찾을 수 없습니다.",
                },
            )
        session, info = loaded
        if backfill_references_from_source_pdf(cache_id):
            reloaded = load_cached_session(cache_id, load_images=False)
            if reloaded is not None:
                session, info = reloaded
                asyncio.create_task(_upload_paper_cache_task(cache_id))
        # design/114 — never return ok with title-only / zero sentences.
        if paper_open_require_sentences() and not session.sentences:
            return JSONResponse(
                status_code=422,
                content={
                    "ok": False,
                    "error": "empty_session",
                    "message": "보관본에 문장이 없습니다. 원본이 있으면 재분석하거나 PDF를 다시 올려 주세요.",
                },
            )
        src = "pdf"
        # index source 힌트
        try:
            from sentence_reading.cache.paper_cache import list_cached_papers

            for e in list_cached_papers():
                if e.get("id") == cache_id:
                    src = str(e.get("source") or "pdf")
                    break
        except Exception:
            pass
        # design/99 — mobile may pass translate=0.
        # design/129 — never await Gemini KO backfill on /open (multi‑minute hang → device
        # TimeoutException). Spawn background backfill instead when KO is missing.
        translate_pending = False
        backfill_spawned = False
        translate_poll = _is_translate_poll(request)
        if _want_translate(request):
            from sentence_reading.llm.translate_section import needs_translate_backfill

            if needs_translate_backfill(
                session.sentences, session.figures, session.translate_digests
            ):
                translate_pending = True
                if not translate_poll:
                    backfill_spawned = _spawn_open_translate_backfill(
                        cache_id,
                        kind=src,
                        doc_role=str(info.get("doc_role") or "main"),
                    )
        session_id = _remember_session(session, cache_id=cache_id)
        # design/385 — do not start a walk from sentence 1 here. The phone
        # asks after it restores the reading/practice cursor, and a walk
        # already in _WARMING would drop that rotated ask. Analysis still
        # warms from 1 in _finish_job: a new paper has no cursor yet.
        # design/129 — sentences/meta only; PNGs via /figures/window (fail-closed empty src).
        data = session.to_public_dict(
            include_images=False,
            supplementary_merged=bool(info.get("supplementary_merged")),
        )
        data["ok"] = True
        data["session_id"] = session_id
        data["debone"] = bool(info.get("debone"))
        data["from_cache"] = True
        data["cache_id"] = cache_id
        data["pipeline_version"] = str(info.get("pipeline_version") or "")
        data["current_pipeline"] = PIPELINE_VERSION
        data["stale"] = bool(info.get("stale"))
        data["has_source"] = bool(info.get("has_source")) or get_source_path(cache_id) is not None
        data["lazy_figures"] = True
        if info.get("content_hash"):
            data["content_hash"] = info["content_hash"]
        data["doc_role"] = str(info.get("doc_role") or "main")
        data["supplementary_merged"] = bool(info.get("supplementary_merged"))
        if info.get("supplementary_cache_id"):
            data["supplementary_cache_id"] = info["supplementary_cache_id"]
        # WHY: stale 도 열어 노트(cache:id) 유지 — 원본 있으면 재분석, 없으면 파일 재업로드
        warnings = list(info.get("warnings") or [])
        if info.get("stale"):
            warnings.insert(0, "stale_pipeline")
        data["warnings"] = list(dict.fromkeys(warnings))
        data["ingest_quality"] = info.get("ingest_quality") or {}
        data["translate_pending"] = translate_pending
        # design/169o — surface residual progress + resume if stuck pending.
        try:
            from sentence_reading.llm import harmonize_residual as hr
            from sentence_reading.llm.env import harmonize_residual_enabled

            idx = get_index_entry(cache_id) or {}
            harm = hr.index_harmonize_fields(idx)
            data.update(harm)
            if (
                harmonize_residual_enabled()
                and harm.get("harmonize_pending")
                and not hr.residual_inflight(cache_id)
            ):
                owner = _request_user(request)
                _spawn_harmonize_residual(
                    cache_id,
                    job_id="",
                    owner_uid=owner.uid if owner is not None else "",
                    content_hash=str(info.get("content_hash") or ""),
                    attempt_n=int(harm.get("harmonize_attempt_n") or 0) + 1,
                )
        except Exception:  # noqa: BLE001
            data.setdefault("harmonize_pending", False)
        # design/169c — open KO visibility for agents (no sentence text).
        try:
            from sentence_reading.llm import evidence_bus as eb
            from sentence_reading.llm.translate_section import ko_counts
            from sentence_reading.cache.paper_cache import cache_root

            ko_s, ko_f = ko_counts(session.sentences, session.figures)
            owner = _request_user(request)
            owner_uid = owner.uid if owner is not None else ""
            ch = str(info.get("content_hash") or "")
            figure_file_rel_n = 0
            session_gen = None
            session_hash16 = ""
            try:
                from sentence_reading.llm import artifact_ids as aid

                sess_path = cache_root() / str(cache_id) / "session.json"
                session_hash16, _bn = aid.hash16_file(sess_path)
                meta_o = json.loads(sess_path.read_text(encoding="utf-8"))
                if isinstance(meta_o, dict):
                    try:
                        session_gen = int(meta_o.get("artifact_gen") or 0) or None
                    except (TypeError, ValueError):
                        session_gen = None
                    for f in meta_o.get("figures") or []:
                        if not isinstance(f, dict):
                            continue
                        rel = str(f.get("file") or "").strip().replace("\\", "/")
                        if rel.startswith("figures/") and ".." not in rel.split("/"):
                            figure_file_rel_n += 1
            except (OSError, json.JSONDecodeError, TypeError, ValueError):
                pass
            # design/288 — densify open with doc_role snake token (no titles).
            _role_raw = str(info.get("doc_role") or "").strip().lower()
            if _role_raw in ("supplementary", "si", "supp"):
                doc_role_tok = "supplementary"
            elif _role_raw == "merged":
                doc_role_tok = "merged"
            elif _role_raw in ("main",):
                doc_role_tok = "main"
            elif _role_raw:
                doc_role_tok = "".join(
                    c if c.isalnum() or c == "_" else "_" for c in _role_raw
                )[:32] or "empty"
            else:
                doc_role_tok = "empty"
            role_empty = 0 if doc_role_tok and doc_role_tok != "empty" else 1
            sent_n = len(session.sentences or [])
            open_details = {
                "sentence_n": sent_n,
                "ko_sentence_n": int(ko_s),
                "figure_n": len(session.figures or []),
                "ko_figure_n": int(ko_f),
                "figure_file_rel_n": figure_file_rel_n,
                "translate_pending": bool(translate_pending),
                "backfill_spawned": bool(backfill_spawned),
                "translate_poll": bool(translate_poll),
                "doc_role": doc_role_tok,
                "role_empty": role_empty,
            }
            if session_gen is not None:
                open_details["session_gen"] = session_gen
            if session_hash16:
                open_details["session_hash16"] = session_hash16
            # design/169g phase 4 — reading_ready → cache_open consumer
            hid = eb.emit_handoff(
                from_stage="reading_ready",
                to_stage="cache_open",
                cache_id=cache_id,
                owner_uid=owner_uid,
                content_hash=ch,
                stage="open",
                in_n=sent_n,
                out_n=int(ko_s),
            )
            if hid:
                open_details["handoff_id"] = hid
            eb.emit(
                "open_ko_summary",
                severity="boundary",
                cache_id=cache_id,
                session_id=session_id,
                owner_uid=owner_uid,
                content_hash=ch,
                stage="open",
                route="cache_open",
                details=open_details,
                ok=True,
                code="open_ko_summary",
            )
            # design/288 E6 — title/role pipeline empty sensor
            if role_empty or (int(ko_s) == 0 and sent_n > 0):
                eb.emit(
                    "title_pipeline_empty",
                    severity="consistency",
                    cache_id=cache_id,
                    session_id=session_id,
                    owner_uid=owner_uid,
                    content_hash=ch,
                    stage="open",
                    route="cache_open",
                    details={
                        "ko_s": int(ko_s),
                        "sent_n": sent_n,
                        "doc_role": doc_role_tok,
                        "role_empty": role_empty,
                    },
                    ok=False,
                    code="title_pipeline_empty",
                )
            # design/169i I1 — open observes session bytes (hash only).
            try:
                from sentence_reading.llm import artifact_ids as aid

                sess_path = cache_root() / str(cache_id) / "session.json"
                h16, bn = aid.hash16_file(sess_path)
                gen = session_gen
                if gen is None:
                    try:
                        meta_o = json.loads(sess_path.read_text(encoding="utf-8"))
                        if isinstance(meta_o, dict):
                            gen = int(meta_o.get("artifact_gen") or 0) or None
                    except (OSError, json.JSONDecodeError, TypeError, ValueError):
                        gen = None
                aid.emit_artifact_observe(
                    locator=aid.locator_local_session(cache_id),
                    artifact_kind="session_json",
                    content_hash=h16,
                    bytes_n=bn or None,
                    gen=gen,
                    role="read",
                    activity="cache_open",
                    cache_id=cache_id,
                    owner_uid=owner_uid,
                    extra={"artifact_id": aid.artifact_id_session(cache_id, gen or 0)},
                )
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001
            pass
        return JSONResponse(data)
    except Exception as exc:  # noqa: BLE001
        # design/111 — never leave clients with bare HTML 500 / empty body.
        # EDGE: do not echo paths, stacks, or paper titles.
        log = __import__("logging").getLogger("sentence_reading.api")
        log.warning("cache_open failed: %s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={
                "ok": False,
                "error": "cache_open_failed",
                "message": "논문을 열지 못했습니다. 잠시 후 다시 시도해 주세요.",
            },
        )


@app.post("/api/cache/papers/{cache_id}/merge-supplementary")
async def cache_merge_supplementary(request: Request, cache_id: str) -> JSONResponse:
    """design/152 — append paired SI session into main cache entry."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    from sentence_reading.api.supplementary_merge import merge_supplementary

    result = await asyncio.to_thread(merge_supplementary, cache_id)
    code = 200 if result.get("ok") else 400
    if result.get("error") == "cache_not_found":
        code = 404
    elif result.get("error") in ("session_missing", "merge_save_failed"):
        code = 502
    return JSONResponse(status_code=code, content=result)


@app.post("/api/cache/papers/{cache_id}/attach")
async def cache_attach_parts(request: Request, cache_id: str) -> JSONResponse:
    """design/492 — attach other documents behind this one, in order."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    parts = body.get("parts") if isinstance(body, dict) else None
    from sentence_reading.api.supplementary_merge import attach_parts

    result = await asyncio.to_thread(attach_parts, cache_id, parts or [])
    code = 200 if result.get("ok") else 400
    if result.get("error") == "cache_not_found":
        code = 404
    elif result.get("error") in ("session_missing", "merge_save_failed"):
        code = 502
    return JSONResponse(status_code=code, content=result)


@app.post("/api/import/title-verify")
async def import_title_verify(request: Request, file: UploadFile = File(...)) -> JSONResponse:
    """Import-card switch. Runs only when the user flips an empty side."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    raw = await file.read()
    if not raw:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "empty", "title": "", "doi": ""},
        )
    if len(raw) > _MAX_UPLOAD_BYTES:
        return JSONResponse(
            status_code=413,
            content={"ok": False, "error": "too_large", "title": "", "doi": ""},
        )
    from sentence_reading.title_verify import verify_bytes

    result = await asyncio.to_thread(verify_bytes, raw, file.filename or "paper.pdf")
    code = 200 if result.get("ok") else 422
    return JSONResponse(status_code=code, content=result)


@app.post("/api/cache/papers/{cache_id}/reanalyze")
async def cache_reanalyze(request: Request, cache_id: str) -> JSONResponse:
    """보관된 원본(source.pdf|docx)으로 파이프라인 재실행. 같은 cache_id 유지."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    cid = (cache_id or "").strip()
    prior_png_count = 0
    figures_pulled = 0
    try:
        from sentence_reading.llm.papers_gcs import (
            download_paper_cache,
            ensure_paper_local,
            gcs_papers_ready,
        )
        from sentence_reading.cache.paper_cache import cache_root

        ensure_paper_local(cid)
        # WHY: Cloud Run open is lazy on PNGs — reanalyze save must snapshot
        # prior figures or rmtree drops them (fig 3+ → 이미지 없음).
        if gcs_papers_ready():
            download_paper_cache(cid, include_figures=True, include_source=True)
            figures_pulled = 1
        elif get_source_path(cid) is None:
            download_paper_cache(cid, include_figures=False, include_source=True)
        fig_dir = cache_root() / cid / "figures"
        if fig_dir.is_dir():
            prior_png_count = sum(
                1
                for p in fig_dir.iterdir()
                if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
                and p.stat().st_size > 0
            )
    except Exception:
        pass
    try:
        from sentence_reading.llm import evidence_bus as eb

        eb.emit(
            "figures_prior_pull",
            severity="boundary",
            cache_id=cid,
            stage="reanalyze",
            details={
                "prior_png_count": int(prior_png_count),
                "figures_pulled": int(figures_pulled),
            },
            ok=True,
            code="figures_prior_pull",
        )
    except Exception:  # noqa: BLE001
        pass
    src = get_source_path(cid)
    if src is None:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "source_missing",
                "message": "원본 파일이 없어 재분석할 수 없습니다. PDF/Word를 다시 열어 주세요.",
            },
        )
    kind = "docx" if src.name.lower().endswith(".docx") else "pdf"
    suffix = ".docx" if kind == "docx" else ".pdf"
    try:
        raw = src.read_bytes()
    except OSError as exc:
        return JSONResponse(
            status_code=500,
            content={
                "ok": False,
                "error": "source_read_failed",
                "message": f"원본을 읽지 못했습니다: {exc}",
            },
        )
    if not raw:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "source_missing",
                "message": "원본 파일이 비어 있습니다.",
            },
        )

    job_id = f"job_{uuid.uuid4().hex[:12]}"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(raw)
        tmp_path = Path(tmp.name)

    filename = src.name
    user = _request_user(request)
    owner_uid = user.uid if user is not None else ""
    from sentence_reading.llm import ingest_jobs_gcs as ij
    from sentence_reading.llm import ops_events as oev

    content_hash = await asyncio.to_thread(_file_sha256, tmp_path)
    want_tr = _want_translate(request)
    trace_id = oev.new_trace_id()
    _JOBS[job_id] = {
        "percent": 1,
        "stage": "queued",
        "message": "재분석 시작",
        "done": False,
        "error": None,
        "result": None,
        "owner_uid": owner_uid,
        "content_hash": content_hash or "",
        "filename": ij.safe_filename(filename),
        "trace_id": trace_id,
        # WHY: mobile Settings translate opt-in must apply to reanalyze ingest (design/99).
        "want_translate": want_tr,
        # WHY: reanalyze must overwrite the same cache row (not title_key guess).
        "target_cache_id": cid,
    }
    if owner_uid:
        _persist_job(job_id, _JOBS[job_id], force=True)
    oev.emit(
        "ingest_started",
        trace_id=trace_id,
        job_id=job_id,
        cache_id=cid,
        owner_uid=owner_uid,
        content_hash=content_hash or "",
        stage="queued",
        percent=1,
        details={
            "filename_len": len(ij.safe_filename(filename)),
            "bytes": len(raw),
            "want_translate": bool(want_tr),
            "reanalyze": True,
        },
    )
    try:
        from sentence_reading.llm import evidence_bus as eb

        # design/169g phase 4 — reanalyze request → ingest worker
        eb.emit_handoff(
            from_stage="client_reanalyze",
            to_stage="ingest_started",
            trace_id=trace_id,
            job_id=job_id,
            cache_id=cid,
            owner_uid=owner_uid,
            content_hash=content_hash or "",
            stage="queued",
            in_n=len(raw),
        )
        eb.emit(
            "reanalyze_start",
            source="server",
            severity="lifecycle",
            trace_id=trace_id,
            job_id=job_id,
            cache_id=cid,
            owner_uid=owner_uid,
            content_hash=content_hash or "",
            stage="queued",
            percent=1,
            details={
                "want_translate": 1 if want_tr else 0,
                "reanalyze": 1,
                "bytes": len(raw),
                "prior_png_count": int(prior_png_count),
                "figures_pulled": int(figures_pulled),
            },
            ok=True,
        )
    except Exception:  # noqa: BLE001
        pass
    _spawn_ingest_worker(
        job_id,
        tmp_path,
        filename,
        kind,
        owner_uid=owner_uid,
        skip_cache=True,
        content_hash=content_hash,
    )
    return JSONResponse(
        {
            "ok": True,
            "job_id": job_id,
            "cache_id": cid,
            "percent": 1,
            "message": "재분석 시작",
            "trace_id": trace_id,
        }
    )


@app.post("/api/cache/papers/{cache_id}/extend-retention")
def cache_extend_retention(request: Request, cache_id: str) -> JSONResponse:
    """design/144 — +90d when within warn window (30d before expiry)."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    from sentence_reading.llm.paper_retention import (
        extend_retention,
        retention_enabled,
        retention_public,
    )

    if not retention_enabled():
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "retention_disabled",
                "message": "보관 기한 기능이 꺼져 있습니다.",
            },
        )
    cid = (cache_id or "").strip()
    entry = get_index_entry(cid)
    if not entry:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "cache_not_found",
                "message": "보관된 논문을 찾지 못했습니다.",
            },
        )
    try:
        updated = extend_retention(entry)
    except ValueError:
        return JSONResponse(
            status_code=409,
            content={
                "ok": False,
                "error": "extend_not_allowed",
                "message": "지금은 연장할 수 없습니다 (만료 30일 전부터 가능).",
            },
        )
    patched = patch_index_entry(
        cid,
        {
            "expires_at": updated.get("expires_at"),
            "retention_extended_count": updated.get("retention_extended_count"),
            "last_extended_at": updated.get("last_extended_at"),
            "reading_grace_from": None,
        },
    )
    if patched is None:
        return JSONResponse(
            status_code=500,
            content={
                "ok": False,
                "error": "index_patch_failed",
                "message": "연장 저장에 실패했습니다.",
            },
        )
    # WHY: patch may omit null keys — re-read for response.
    row = get_index_entry(cid) or patched
    return JSONResponse(
        {
            "ok": True,
            "cache_id": cid,
            "expires_at": row.get("expires_at"),
            "retention": retention_public(row),
        }
    )


def _client_handoff_id(request: Request) -> str:
    """design/177 — join mobile delete span to server emits."""
    raw = (
        request.headers.get("x-asr-handoff-id")
        or request.headers.get("X-Asr-Handoff-Id")
        or ""
    )
    hid = str(raw).strip()
    if hid.startswith("hf_") and len(hid) <= 40:
        return hid
    return ""


def _active_ingest_jobs_for_cache(cache_id: str) -> list[dict]:
    """design/177 — in-memory jobs still targeting cache_id (counts only)."""
    cid = (cache_id or "").strip()
    if not cid:
        return []
    out: list[dict] = []
    for jid, job in list(_JOBS.items()):
        if not isinstance(job, dict):
            continue
        if job.get("_discarded") or job.get("done"):
            continue
        tc = str(job.get("target_cache_id") or job.get("cache_id") or "").strip()
        if tc != cid:
            continue
        out.append(
            {
                "job_id_prefix": str(jid)[:16],
                "stage": str(job.get("stage") or job.get("status") or "")[:40],
                "percent": int(job.get("percent") or 0),
            }
        )
    return out


def _emit_paper_delete_evidence(
    request: Request,
    deleted: dict,
    *,
    client_handoff_id: str = "",
    elapsed_ms: int = 0,
    conflict_n: int = 0,
) -> str:
    """design/169g phase 4 + design/177 densify. Never raises. Returns handoff id."""
    hid_out = ""
    try:
        from sentence_reading.llm import evidence_bus as eb

        owner = _request_user(request)
        owner_uid = owner.uid if owner is not None else ""
        cid = str(deleted.get("id") or "")[:64]
        client_hid = (client_handoff_id or "").strip()
        hid = eb.emit_handoff(
            from_stage="client_delete",
            to_stage="gcs_deleted",
            cache_id=cid,
            owner_uid=owner_uid,
            stage="delete",
            in_n=int(deleted.get("_gcs_object_n") or 0),
            out_n=int(deleted.get("_gcs_figure_n") or 0),
            ok=bool(int(deleted.get("_gcs_ok") or 0)),
            extra={
                "gcs_ok": int(deleted.get("_gcs_ok") or 0),
                "gcs_skipped": int(deleted.get("_gcs_skipped") or 0),
                "had_local": int(deleted.get("_had_local") or 0),
                "residual_n": int(deleted.get("_gcs_residual_n") or 0),
                "elapsed_ms": int(elapsed_ms or 0),
                "conflict_n": int(conflict_n or 0),
                **({"client_handoff_id": client_hid} if client_hid else {}),
            },
        )
        hid_out = client_hid or (hid or "")
        eb.emit(
            "paper_delete",
            source="server",
            severity="lifecycle",
            cache_id=cid,
            owner_uid=owner_uid,
            stage="ok",
            details={
                **({"handoff_id": hid_out} if hid_out else {}),
                **({"server_handoff_id": hid} if hid else {}),
                "object_n": int(deleted.get("_gcs_object_n") or 0),
                "figure_n": int(deleted.get("_gcs_figure_n") or 0),
                "gcs_ok": int(deleted.get("_gcs_ok") or 0),
                "gcs_skipped": int(deleted.get("_gcs_skipped") or 0),
                "residual_n": int(deleted.get("_gcs_residual_n") or 0),
                "had_local": int(deleted.get("_had_local") or 0),
                "elapsed_ms": int(elapsed_ms or 0),
                "conflict_n": int(conflict_n or 0),
                "source_kind": eb.stage_token(str(deleted.get("source") or "pdf")),
            },
            ok=True,
            code="paper_delete",
        )
    except Exception:  # noqa: BLE001
        pass
    return hid_out




@app.get("/api/cache/papers/{cache_id}/handoff-manifest")
def cache_handoff_manifest(request: Request, cache_id: str) -> JSONResponse:
    """design/185 — build sha256 manifest for device handoff pull."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    try:
        from sentence_reading.llm.paper_handoff import (
            build_handoff_manifest,
            handoff_enabled,
        )
        from sentence_reading.llm import evidence_bus as eb

        if not handoff_enabled():
            return JSONResponse(
                status_code=404,
                content={"ok": False, "error": "handoff_disabled"},
            )
        eb.emit(
            "paper_handoff_start",
            ok=True,
            cache_id=str(cache_id or "").strip()[:64],
            stage="manifest",
        )
        out = build_handoff_manifest(cache_id)
        if not out.get("ok"):
            code = str(out.get("error") or "fail")
            status = 409 if code == "already_acked" else 404
            return JSONResponse(status_code=status, content=out)
        return JSONResponse(content=out)
    except Exception as e:  # noqa: BLE001
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "manifest_error", "message": str(e)[:120]},
        )


@app.get("/api/cache/papers/{cache_id}/handoff/file")
def cache_handoff_file(
    request: Request, cache_id: str, path: str = ""
) -> Response:
    """design/185 — download one paper artifact for handoff (auth required)."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    try:
        from sentence_reading.llm.paper_handoff import handoff_enabled, read_handoff_file

        if not handoff_enabled():
            return JSONResponse(
                status_code=404, content={"ok": False, "error": "handoff_disabled"}
            )
        raw, err = read_handoff_file(cache_id, path)
        if err or raw is None:
            status = 409 if err == "already_acked" else 404
            return JSONResponse(
                status_code=status, content={"ok": False, "error": err or "missing"}
            )
        ctype = "application/octet-stream"
        rel = (path or "").replace("\\", "/").lower()
        if rel.endswith(".json"):
            ctype = "application/json"
        elif rel.endswith(".png"):
            ctype = "image/png"
        elif rel.endswith(".pdf"):
            ctype = "application/pdf"
        return Response(
            content=raw,
            media_type=ctype,
            headers={"Cache-Control": "private, no-store"},
        )
    except Exception as e:  # noqa: BLE001
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "file_error", "message": str(e)[:120]},
        )


@app.post("/api/cache/papers/{cache_id}/handoff-ack")
async def cache_handoff_ack(request: Request, cache_id: str) -> JSONResponse:
    """design/185 — client verified local copy; wipe cloud papers/ when enabled."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    try:
        from sentence_reading.llm.paper_handoff import apply_handoff_ack, handoff_enabled

        if not handoff_enabled():
            return JSONResponse(
                status_code=404, content={"ok": False, "error": "handoff_disabled"}
            )
        body = {}
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        out = apply_handoff_ack(
            cache_id,
            content_hash=str(body.get("content_hash") or ""),
            artifact_gen=str(body.get("artifact_gen") or ""),
            file_count=int(body.get("file_count") or 0),
            ok=body.get("ok", True) is not False,
            job_id=str(body.get("job_id") or ""),
            trace_id=str(body.get("trace_id") or ""),
        )
        if not out.get("ok"):
            return JSONResponse(status_code=409, content=out)
        return JSONResponse(content=out)
    except Exception as e:  # noqa: BLE001
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "ack_error", "message": str(e)[:120]},
        )


@app.get("/api/transfer-packs")
def transfer_packs_list(request: Request) -> JSONResponse:
    """design/186 — list owner packs (metadata only; no file bodies)."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    try:
        from sentence_reading.llm.transfer_pack_gcs import (
            list_public_packs,
            transfer_pack_enabled,
        )

        if not transfer_pack_enabled():
            return JSONResponse(
                status_code=404, content={"ok": False, "error": "disabled"}
            )
        return JSONResponse(content={"ok": True, "packs": list_public_packs()})
    except Exception as e:  # noqa: BLE001
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "list_error", "message": str(e)[:120]},
        )


@app.post("/api/transfer-packs")
async def transfer_packs_create(request: Request) -> JSONResponse:
    """design/186 — create pending pack crate."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    try:
        from sentence_reading.llm.transfer_pack_gcs import create_pack, transfer_pack_enabled

        if not transfer_pack_enabled():
            return JSONResponse(
                status_code=404, content={"ok": False, "error": "disabled"}
            )
        body = {}
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        out = create_pack(
            cache_id=str(body.get("cache_id") or ""),
            title=str(body.get("title") or ""),
            declared_bytes=int(body.get("declared_bytes") or 0),
        )
        if not out.get("ok"):
            code = str(out.get("error") or "fail")
            status = 409 if code in ("bytes_quota", "active_quota") else 400
            return JSONResponse(status_code=status, content=out)
        return JSONResponse(content=out)
    except Exception as e:  # noqa: BLE001
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "create_error", "message": str(e)[:120]},
        )


@app.put("/api/transfer-packs/{pack_id}/file")
async def transfer_packs_put_file(request: Request, pack_id: str) -> JSONResponse:
    """design/186 — put one file or one chunk (auth body; path query)."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    try:
        from sentence_reading.llm.transfer_pack_gcs import (
            put_file,
            put_file_chunk,
            transfer_pack_enabled,
        )

        if not transfer_pack_enabled():
            return JSONResponse(
                status_code=404, content={"ok": False, "error": "disabled"}
            )
        path = str(request.query_params.get("path") or "").strip()
        data = await request.body()
        part_raw = request.query_params.get("part")
        parts_raw = request.query_params.get("parts")
        if part_raw is not None or parts_raw is not None:
            try:
                part_i = int(part_raw if part_raw is not None else 0)
                part_n = int(parts_raw if parts_raw is not None else 1)
            except ValueError:
                return JSONResponse(
                    status_code=400, content={"ok": False, "error": "bad_part"}
                )
            out = put_file_chunk(
                pack_id,
                path,
                data,
                part_index=part_i,
                part_total=part_n,
                final_sha256=str(request.query_params.get("sha256") or ""),
            )
        else:
            out = put_file(pack_id, path, data)
        if not out.get("ok"):
            err = str(out.get("error") or "fail")
            status = 413 if err in ("bytes_quota", "piece_too_large", "need_chunk") else 400
            if err == "missing":
                status = 404
            return JSONResponse(status_code=status, content=out)
        return JSONResponse(content=out)
    except Exception as e:  # noqa: BLE001
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "put_error", "message": str(e)[:120]},
        )


@app.post("/api/transfer-packs/{pack_id}/complete")
async def transfer_packs_complete(request: Request, pack_id: str) -> JSONResponse:
    """design/186 — stamp ready + expires_at after sha verify."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    try:
        from sentence_reading.llm.transfer_pack_gcs import (
            complete_pack,
            transfer_pack_enabled,
        )

        if not transfer_pack_enabled():
            return JSONResponse(
                status_code=404, content={"ok": False, "error": "disabled"}
            )
        body = {}
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        files = body.get("files")
        if not isinstance(files, dict):
            files = {}
        out = complete_pack(pack_id, files)
        if not out.get("ok"):
            return JSONResponse(status_code=409, content=out)
        return JSONResponse(content=out)
    except Exception as e:  # noqa: BLE001
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "complete_error", "message": str(e)[:120]},
        )


@app.post("/api/transfer-packs/{pack_id}/lease")
def transfer_packs_lease(request: Request, pack_id: str) -> JSONResponse:
    """design/186 — download lease blocks TTL purge while pulling."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    try:
        from sentence_reading.llm.transfer_pack_gcs import (
            load_manifest,
            load_meta,
            public_meta,
            touch_download_lease,
            transfer_pack_enabled,
        )
        from sentence_reading.llm import evidence_bus as eb

        if not transfer_pack_enabled():
            return JSONResponse(
                status_code=404, content={"ok": False, "error": "disabled"}
            )
        out = touch_download_lease(pack_id)
        if not out.get("ok"):
            return JSONResponse(status_code=404, content=out)
        meta = load_meta(pack_id) or {}
        man = load_manifest(pack_id) or {}
        try:
            eb.emit(
                "transfer_pack_download",
                ok=True,
                cache_id=str(meta.get("cache_id") or "")[:64],
                stage="lease",
                details={"pack_id_hash16": str(pack_id)[:16]},
            )
        except Exception:
            pass
        return JSONResponse(
            content={
                "ok": True,
                "meta": public_meta(meta),
                "files": man.get("files") if isinstance(man.get("files"), dict) else {},
                "download_lease_until": out.get("download_lease_until"),
            }
        )
    except Exception as e:  # noqa: BLE001
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "lease_error", "message": str(e)[:120]},
        )


@app.get("/api/transfer-packs/{pack_id}/file")
def transfer_packs_get_file(request: Request, pack_id: str) -> Response:
    """design/186 — download one file or a byte slice (owner auth)."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    try:
        from sentence_reading.llm.transfer_pack_gcs import (
            read_file_bytes,
            read_file_slice,
            transfer_pack_enabled,
        )

        if not transfer_pack_enabled():
            return JSONResponse(
                status_code=404, content={"ok": False, "error": "disabled"}
            )
        path = str(request.query_params.get("path") or "").strip()
        offset_raw = request.query_params.get("offset")
        limit_raw = request.query_params.get("limit")
        if offset_raw is not None or limit_raw is not None:
            try:
                off = int(offset_raw or 0)
            except ValueError:
                off = 0
            try:
                lim = int(limit_raw) if limit_raw is not None else None
            except ValueError:
                lim = None
            out = read_file_slice(pack_id, path, offset=off, limit=lim)
            if not out.get("ok"):
                return JSONResponse(status_code=404, content=out)
            data = out.get("data") or b""
            return Response(
                content=data,
                media_type="application/octet-stream",
                headers={
                    "Cache-Control": "private, no-store",
                    "X-Asr-Pack-Offset": str(out.get("offset") or 0),
                    "X-Asr-Pack-Size": str(out.get("size") or 0),
                    "X-Asr-Pack-Total": str(out.get("total") or 0),
                    "X-Asr-Pack-Eof": "1" if out.get("eof") else "0",
                    "X-Asr-Pack-Sha256": str(out.get("sha256") or ""),
                },
            )
        raw = read_file_bytes(pack_id, path)
        if raw is None:
            return JSONResponse(
                status_code=404, content={"ok": False, "error": "missing"}
            )
        if len(raw) > 4 * 1024 * 1024:
            return JSONResponse(
                status_code=413,
                content={"ok": False, "error": "need_slice", "total": len(raw)},
            )
        ctype = "application/octet-stream"
        rel = path.replace("\\", "/").lower()
        if rel.endswith(".json"):
            ctype = "application/json"
        elif rel.endswith(".png"):
            ctype = "image/png"
        elif rel.endswith(".pdf"):
            ctype = "application/pdf"
        return Response(
            content=raw,
            media_type=ctype,
            headers={"Cache-Control": "private, no-store"},
        )
    except Exception as e:  # noqa: BLE001
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "file_error", "message": str(e)[:120]},
        )


@app.delete("/api/transfer-packs/{pack_id}")
def transfer_packs_delete(request: Request, pack_id: str) -> JSONResponse:
    """design/186 — owner deletes a pack early (after successful import)."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    try:
        from sentence_reading.llm.transfer_pack_gcs import delete_pack, transfer_pack_enabled
        from sentence_reading.llm import evidence_bus as eb

        if not transfer_pack_enabled():
            return JSONResponse(
                status_code=404, content={"ok": False, "error": "disabled"}
            )
        out = delete_pack(pack_id)
        if not out.get("ok"):
            return JSONResponse(status_code=404, content=out)
        try:
            eb.emit(
                "transfer_pack_deleted",
                ok=True,
                code="owner_delete",
                details={"pack_id_hash16": str(pack_id)[:16]},
            )
        except Exception:
            pass
        return JSONResponse(content=out)
    except Exception as e:  # noqa: BLE001
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "delete_error", "message": str(e)[:120]},
        )


@app.delete("/api/cache/papers/{cache_id}")
def cache_delete(request: Request, cache_id: str) -> JSONResponse:
    """보관(증류)본 삭제 — 로컬·GCS 논문 + 같은 uid 사용자 기록 (design/102+177)."""
    import time as _time

    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    t0 = _time.perf_counter()
    cid = (cache_id or "").strip()
    client_hid = _client_handoff_id(request)
    owner = _request_user(request)
    owner_uid = owner.uid if owner is not None else ""
    try:
        from sentence_reading.llm import evidence_bus as eb

        eb.emit(
            "paper_delete_start",
            source="server",
            severity="lifecycle",
            cache_id=cid[:64],
            owner_uid=owner_uid,
            stage="start",
            details={
                **({"handoff_id": client_hid} if client_hid else {}),
                "timeout_budget_ms": 60000,
            },
            ok=True,
            code="paper_delete_start",
        )
    except Exception:  # noqa: BLE001
        pass

    active = _active_ingest_jobs_for_cache(cid)
    conflict_n = len(active)
    if conflict_n:
        try:
            from sentence_reading.llm import evidence_bus as eb

            sample = active[0] if active else {}
            eb.emit(
                "paper_delete_conflict",
                source="server",
                severity="error",
                cache_id=cid[:64],
                owner_uid=owner_uid,
                stage="conflict",
                details={
                    **({"handoff_id": client_hid} if client_hid else {}),
                    "active_job_n": conflict_n,
                    "sample_stage": eb.stage_token(str(sample.get("stage") or "unknown")),
                    "sample_percent": int(sample.get("percent") or 0),
                },
                ok=False,
                code="paper_delete_conflict",
            )
        except Exception:  # noqa: BLE001
            pass

    deleted = delete_cached_paper(cache_id=cid)
    elapsed_ms = int((_time.perf_counter() - t0) * 1000)
    if deleted is None:
        try:
            from sentence_reading.llm import evidence_bus as eb

            eb.emit(
                "paper_delete",
                source="server",
                severity="lifecycle",
                cache_id=cid[:64],
                owner_uid=owner_uid,
                stage="not_found",
                details={
                    **({"handoff_id": client_hid} if client_hid else {}),
                    "elapsed_ms": elapsed_ms,
                    "conflict_n": conflict_n,
                },
                ok=False,
                code="cache_not_found",
            )
        except Exception:  # noqa: BLE001
            pass
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "cache_not_found",
                "message": "삭제할 보관본을 찾지 못했습니다.",
                "elapsed_ms": elapsed_ms,
                **({"handoff_id": client_hid} if client_hid else {}),
            },
        )
    hid = _emit_paper_delete_evidence(
        request,
        deleted,
        client_handoff_id=client_hid,
        elapsed_ms=elapsed_ms,
        conflict_n=conflict_n,
    )
    return JSONResponse(
        {
            "ok": True,
            "deleted_id": deleted.get("id"),
            "title": deleted.get("title"),
            "source": deleted.get("source"),
            "elapsed_ms": elapsed_ms,
            "gcs_ok": bool(int(deleted.get("_gcs_ok") or 0)),
            "residual_n": int(deleted.get("_gcs_residual_n") or 0),
            "conflict_n": conflict_n,
            **({"handoff_id": hid} if hid else {}),
        }
    )


@app.post("/api/cache/delete")
async def cache_delete_by_meta(request: Request, payload: dict = Body(...)) -> JSONResponse:
    """cache_id 없거나 모를 때 title+source 로 삭제."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    cache_id = str(payload.get("cache_id") or "").strip() or None
    title = str(payload.get("title") or "").strip() or None
    source = str(payload.get("source") or "").strip() or None
    if not cache_id and not title:
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "missing_key",
                "message": "cache_id 또는 title 이 필요합니다.",
            },
        )
    deleted = delete_cached_paper(cache_id=cache_id, title=title, source=source)
    if deleted is None:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "cache_not_found",
                "message": "삭제할 보관본을 찾지 못했습니다.",
            },
        )
    _emit_paper_delete_evidence(request, deleted)
    return JSONResponse(
        {
            "ok": True,
            "deleted_id": deleted.get("id"),
            "title": deleted.get("title"),
            "source": deleted.get("source"),
        }
    )


@app.get("/api/session/{session_id}")
def session_get(session_id: str) -> JSONResponse:
    if session_id == "ses_mock":
        data = build_mock_session().to_public_dict()
        data["ok"] = True
        data["session_id"] = "ses_mock"
        return JSONResponse(data)
    session = _SESSIONS.get(session_id)
    if session is None:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "session_not_found",
                "message": "세션을 찾을 수 없습니다.",
            },
        )
    data = session.to_public_dict(include_images=False)
    data["ok"] = True
    data["session_id"] = session_id
    return JSONResponse(data)


@app.get("/api/session/{session_id}/figures/window")
def session_figures_window(
    session_id: str,
    center: int = 0,
    span: int = 1,
    cache_id: str = "",
) -> JSONResponse:
    """design/129 — return PNG data-URLs for center±span only (default ±1).

    AuthZ: session must exist in memory (same capability model as session_get).
    Uses _SESSION_CACHE_IDS bound at open. When the in-memory session expired
    (Cloud Run restart), optional ``cache_id`` reloads figures from GCS.
    """
    from sentence_reading.cache.paper_cache import (
        figure_data_url_with_reason,
        load_cached_session,
    )

    # EDGE: refuse absurd windows (cost / abuse).
    try:
        center_i = int(center)
        span_i = int(span)
    except (TypeError, ValueError):
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "bad_window",
                "message": "center/span 이 올바르지 않습니다.",
            },
        )
    if span_i < 0 or span_i > 2:
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "bad_span",
                "message": "span 은 0–2 만 허용합니다.",
            },
        )
    if session_id == "ses_mock":
        session = build_mock_session()
        cache_id = ""
    else:
        session = _SESSIONS.get(session_id)
        if session is None:
            cid = (cache_id or "").strip()
            if cid and re.fullmatch(r"[a-zA-Z0-9]{8,32}", cid):
                from sentence_reading.llm.papers_gcs import refresh_paper_for_open

                try:
                    refreshed, _code = refresh_paper_for_open(cid)
                except Exception:
                    refreshed = False
                if refreshed:
                    loaded = load_cached_session(cid, load_images=False)
                    if loaded is not None:
                        session, _info = loaded
                        cache_id = cid
            if session is None:
                return JSONResponse(
                    status_code=404,
                    content={
                        "ok": False,
                        "error": "session_not_found",
                        "message": "세션을 찾을 수 없습니다.",
                    },
                )
        else:
            cache_id = _SESSION_CACHE_IDS.get(session_id) or ""

    n = len(session.figures)
    if n < 1:
        return JSONResponse({"ok": True, "session_id": session_id, "figures": []})
    # Clamp center into range (fail-closed empty if totally empty already handled).
    center_i = max(0, min(center_i, n - 1))
    out: list[dict] = []
    empty_reasons: dict[str, int] = {}
    sample_empty_ids: list[str] = []
    for i in range(center_i - span_i, center_i + span_i + 1):
        if i < 0 or i >= n:
            continue
        fig = session.figures[i]
        src = (fig.image_src or "").strip()
        miss_reason = ""
        if not src and cache_id:
            src, miss_reason = figure_data_url_with_reason(cache_id, fig.id)
            src = src or ""
        row = {
            "index": i,
            "id": fig.id,
            "image_src": src,
            "caption": fig.caption,
            "caption_ko": fig.caption_ko or "",
            "caption_ko_stage": fig.caption_ko_stage or "",
        }
        if not src.strip():
            reason = miss_reason or ("inline_empty" if not cache_id else "unknown")
            empty_reasons[reason] = empty_reasons.get(reason, 0) + 1
            if len(sample_empty_ids) < 3:
                sample_empty_ids.append(str(fig.id or ""))
            row["miss_reason"] = reason
        out.append(row)
    # design/168d G1.3 — ok response with stubs that never got bytes.
    empty_all = bool(out) and all(
        not str(row.get("image_src") or "").strip() for row in out
    )
    empty_n = sum(1 for row in out if not str(row.get("image_src") or "").strip())
    if empty_all:
        window_details = {
            "center": center_i,
            "span": span_i,
            "window_n": len(out),
            "empty_n": int(empty_n),
            "session_n": n,
        }
        if empty_reasons:
            window_details["empty_reasons"] = empty_reasons
        if sample_empty_ids:
            window_details["sample_empty_ids"] = sample_empty_ids
        try:
            from sentence_reading.llm import ops_events as oev

            oev.emit(
                "figure_window_empty",
                cache_id=(cache_id or "").strip(),
                session_id=session_id if str(session_id).startswith("ses_") else "",
                details={
                    "center": center_i,
                    "span": span_i,
                    "window_n": len(out),
                    "session_n": n,
                    **({"empty_reasons": empty_reasons} if empty_reasons else {}),
                },
            )
        except Exception:  # noqa: BLE001
            pass
        try:
            from sentence_reading.llm import evidence_bus as eb

            eb.emit(
                "figure_window_empty",
                severity="consistency",
                cache_id=(cache_id or "").strip(),
                session_id=session_id if str(session_id).startswith("ses_") else "",
                stage="figures_window",
                route="figures_window",
                details=window_details,
                ok=False,
                code="figure_window_empty",
            )
        except Exception:  # noqa: BLE001
            pass
    response_payload = {
        "ok": True,
        "session_id": session_id,
        "center": center_i,
        "span": span_i,
        "figures": out,
    }
    if empty_reasons:
        response_payload["empty_reasons"] = empty_reasons
    if sample_empty_ids:
        response_payload["sample_empty_ids"] = sample_empty_ids
    return JSONResponse(response_payload)


@app.patch("/api/session/{session_id}/cursor")
async def session_patch_cursor(session_id: str, payload: dict = Body(...)) -> JSONResponse:
    """Update sentence/figure cursors independently (design/04 · design/63).

    INVARIANT: only the keys present in the body are applied — never force both.
    """
    if session_id == "ses_mock":
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "mock_readonly",
                "message": "mock 세션 커서는 저장하지 않습니다.",
            },
        )
    session = _SESSIONS.get(session_id)
    if session is None:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "session_not_found",
                "message": "세션을 찾을 수 없습니다.",
            },
        )
    body = payload if isinstance(payload, dict) else {}
    # EDGE: ignore unknown keys; only apply provided indices
    if "sentence_index" in body:
        try:
            session.sentence_index = int(body.get("sentence_index"))
        except (TypeError, ValueError):
            return JSONResponse(
                status_code=400,
                content={
                    "ok": False,
                    "error": "bad_sentence_index",
                    "message": "sentence_index 가 올바르지 않습니다.",
                },
            )
    if "figure_index" in body:
        try:
            session.figure_index = int(body.get("figure_index"))
        except (TypeError, ValueError):
            return JSONResponse(
                status_code=400,
                content={
                    "ok": False,
                    "error": "bad_figure_index",
                    "message": "figure_index 가 올바르지 않습니다.",
                },
            )
    session.clamp_indices()
    _paper_retention_grace_for_session(session_id)
    # design/129 — cursor ack without re-embedding PNGs (mobile ignores body).
    data = session.to_public_dict(include_images=False)
    data["ok"] = True
    data["session_id"] = session_id
    return JSONResponse(data)


async def _ingest_lease_heartbeat(job_id: str) -> None:
    """design/107 — keep lease fresh while this instance runs the worker."""
    from sentence_reading.llm import ingest_jobs_gcs as ij
    from sentence_reading.llm import ingest_lease_obs as ilo

    interval = ij.heartbeat_interval_seconds()
    hb_seq = 0
    while True:
        await asyncio.sleep(interval)
        job = _JOBS.get(job_id)
        force_exit = False
        if not job or job.get("done") or job.get("error") or job.get("_discarded"):
            force_exit = True
        elif job.get("cancel_requested"):
            force_exit = True
        elif not job.get("_local_running"):
            force_exit = True
        if force_exit:
            if job is not None and hb_seq > 0:
                try:
                    ids = ilo.job_ids(job)
                    det = {
                        "hb_seq": hb_seq,
                        "hb_interval_s": int(interval),
                        "force_exit": True,
                        **ilo.mem_snapshot(job),
                    }
                    if ilo.should_emit_heartbeat(hb_seq, force=True):
                        ilo.emit_dual(
                            "lease_heartbeat",
                            job_id=job_id,
                            severity="sample",
                            percent=int(job.get("percent") or 0),
                            details=det,
                            ok=True,
                            **ids,
                        )
                except Exception:  # noqa: BLE001
                    pass
            return
        ij.stamp_lease(job, token=str(job.get("lease_token") or "") or None)
        persist_ok = True
        try:
            _persist_job(job_id, job, force=True)
        except Exception:  # noqa: BLE001
            persist_ok = False
        hb_seq += 1
        try:
            # design/284 ingest_lease_dual (kind emitted inside helper)
            ilo.maybe_emit_lease_dual(job_id, job, hb_seq=hb_seq)
        except Exception:  # noqa: BLE001
            pass
        if ilo.should_emit_heartbeat(hb_seq):
            try:
                ids = ilo.job_ids(job)
                det = {
                    "hb_seq": hb_seq,
                    "hb_interval_s": int(interval),
                    "persist_ok": persist_ok,
                    **ilo.mem_snapshot(job),
                }
                age = ilo.lease_age_sec(job)
                if age is not None:
                    det["lease_age_sec"] = age
                ilo.emit_dual(
                    "lease_heartbeat",
                    job_id=job_id,
                    severity="sample",
                    percent=int(job.get("percent") or 0),
                    details=det,
                    ok=persist_ok,
                    **ids,
                )
            except Exception:  # noqa: BLE001
                pass


async def _reclaim_ingest_job_from_gcs(job_id: str, owner_uid: str) -> bool:
    """
    Restart processing from GCS upload blob when the prior worker lease expired.
    WHY: root fix for orphaned 12% jobs — not a fake percent bump.
    EDGE: no blob → False (fail-closed, no empty success).
    design/168e — emit reclaim_attempt on every exit path.
    design/169m — dual-bus + mem/gcs lease ages.
    """
    from sentence_reading.llm import ingest_jobs_gcs as ij
    from sentence_reading.llm import ingest_lease_obs as ilo

    existing = _JOBS.get(job_id)

    def _emit(reason: str, *, extra: dict | None = None) -> None:
        try:
            ids = ilo.job_ids(existing)
            if not ids.get("owner_uid"):
                ids["owner_uid"] = owner_uid
            det: dict = {
                "reason": str(reason or "unknown")[:64],
                **ilo.mem_snapshot(existing),
                **ilo.gcs_snapshot(job_id, owner_uid),
            }
            if extra:
                det.update(extra)
            ilo.emit_dual(
                "reclaim_attempt",
                job_id=job_id,
                severity="boundary",
                percent=int((existing or {}).get("percent") or 0),
                details=det,
                ok=reason in ("claimed", "already_local", "reclaimed"),
                **ids,
            )
            # Stash for sweeper terminal enrichment (same dict as _JOBS entry).
            stash = existing if existing is not None else _JOBS.get(job_id)
            if isinstance(stash, dict):
                stash["_last_reclaim_reason"] = str(reason or "")[:64]
        except Exception:  # noqa: BLE001
            pass

    if not ij.ingest_job_reclaim_enabled():
        _emit("reclaim_disabled")
        return False
    # design/173c — API does not claim/run; wake worker service.
    if not ij.ingest_inline_enabled():
        if existing is not None and existing.get("_local_running"):
            _emit("already_local")
            return False
        meta_pre = ij.load_ingest_job(job_id, owner_uid=owner_uid) or {}
        if meta_pre.get("cancel_requested"):
            _wipe_ingest_artifacts(
                job_id,
                owner_uid=owner_uid,
                filename=str(meta_pre.get("filename") or ""),
            )
            _emit("cancelled")
            return False
        if meta_pre.get("done") or meta_pre.get("error"):
            _emit("job_already_done")
            return False
        if meta_pre.get("queue_waiting"):
            _emit("queue_waiting")
            return False
        if not ij.lease_expired(meta_pre):
            _emit("gcs_lease_alive")
            return False
        from sentence_reading.llm import ingest_worker_wake as iww

        wake = await iww.wake_ingest_worker(
            job_id,
            owner_uid,
            wake_path="reclaim",
            trace_id=str((existing or {}).get("trace_id") or ""),
        )
        stash = existing if existing is not None else _JOBS.get(job_id)
        iww.stash_wake_on_job(stash if isinstance(stash, dict) else None, wake)
        _emit(
            "worker_wake" if wake.ok else "worker_wake_failed",
            extra=wake.details(),
        )
        return wake.ok
    # WHY: this instance already has an active worker — do not double-start.
    if existing is not None and existing.get("_local_running"):
        _emit("already_local")
        return False
    # design/132 — cancelled jobs must not restart on another instance.
    if existing is not None and (
        existing.get("cancel_requested") or existing.get("_discarded")
    ):
        _emit("cancelled")
        return False
    meta_pre = ij.load_ingest_job(job_id, owner_uid=owner_uid) or {}
    if meta_pre.get("cancel_requested"):
        # WHY: wipe leftovers so poll stays 404 and cost does not resume.
        _wipe_ingest_artifacts(
            job_id,
            owner_uid=owner_uid,
            filename=str(meta_pre.get("filename") or ""),
        )
        _emit("cancelled")
        return False
    token, claim_reason = ij.try_claim_lease_with_reason(job_id, owner_uid=owner_uid)
    if not token:
        _emit(claim_reason or "lease_claim_failed")
        return False
    raw = ij.load_ingest_upload(job_id, owner_uid=owner_uid, suffix=".pdf")
    kind = "pdf"
    suffix = ".pdf"
    if not raw:
        raw = ij.load_ingest_upload(job_id, owner_uid=owner_uid, suffix=".docx")
        kind = "docx"
        suffix = ".docx"
    if not raw:
        # EDGE: lease claimed but bytes gone — leave job as-is; next poll can retry.
        _emit("upload_missing")
        return False
    try:
        meta = ij.load_ingest_job(job_id, owner_uid=owner_uid) or {}
        filename = ij.safe_filename(str(meta.get("filename") or f"reclaim{suffix}"))
        content_hash = str(meta.get("content_hash") or "").strip() or None
        # design/110·112 — accept/discard checkpoint; load payload for skip when enabled.
        cp_raw = meta.get("checkpoint")
        cp_ok, cp_reason = ij.checkpoint_is_valid(
            cp_raw,
            content_hash=content_hash or "",
            pipeline_version=PIPELINE_VERSION,
        )
        kept_cp = cp_raw if cp_ok and isinstance(cp_raw, dict) else None
        resume_payload = None
        if kept_cp is not None and ij.ingest_resume_skip_enabled():
            loaded_pl = ij.load_ingest_payload(job_id, owner_uid=owner_uid)
            pl_ok, pl_reason = ij.payload_is_valid(
                loaded_pl,
                content_hash=content_hash or "",
                pipeline_version=PIPELINE_VERSION,
            )
            if pl_ok:
                resume_payload = loaded_pl
                reclaim_msg = ij.checkpoint_resume_message(kept_cp)
                cp_reason = "ok"
            else:
                # WHY: envelope without usable payload → honest full restart.
                kept_cp = None
                reclaim_msg = "처리 다시 시작"
                cp_reason = pl_reason
                try:
                    ij.delete_ingest_payload(job_id, owner_uid=owner_uid)
                except Exception:  # noqa: BLE001
                    pass
        elif kept_cp is not None:
            reclaim_msg = ij.checkpoint_resume_message(kept_cp)
        else:
            reclaim_msg = "처리 다시 시작"
            kept_cp = None
        if (
            kept_cp is None
            and meta.get("queue_member")
            and int(meta.get("percent") or 0) <= 1
        ):
            reclaim_msg = "시작해요"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(raw)
            tmp_path = Path(tmp.name)
        seed_stage = str(
            (resume_payload or {}).get("completed")
            or (kept_cp or {}).get("stage")
            or meta.get("stage")
            or "queued"
        )
        seed_pct = max(
            ij.stage_percent_floor(seed_stage),
            int(meta.get("percent") or 1),
        )
        # design/112 — keep partial result only when translating from ready payload.
        keep_result = None
        if isinstance(meta.get("result"), dict) and str(
            (resume_payload or {}).get("completed") or ""
        ) in ("ready", "translate"):
            keep_result = meta.get("result")
        job = {
            "percent": seed_pct,
            "stage": seed_stage if seed_stage != "queued" else str(meta.get("stage") or "queued"),
            "message": reclaim_msg,
            "done": False,
            "error": None,
            "result": keep_result,
            "owner_uid": owner_uid,
            "content_hash": content_hash or "",
            "filename": filename,
            "want_shadowing_chunks": bool(meta.get("want_shadowing_chunks", False)),
            "want_translate": bool(meta.get("want_translate", True)),
            "lease_token": token,
            "lease_until": meta.get("lease_until"),
            "checkpoint": kept_cp,
            "_checkpoint_reclaim": cp_reason,
            "_resume_payload": resume_payload,
            "_local_running": True,
            "trace_id": str(meta.get("trace_id") or ""),
            "queue_member": bool(meta.get("queue_member")),
            "queue_started_at": str(meta.get("queue_started_at") or ""),
        }
        tcid = str(meta.get("target_cache_id") or "").strip()
        if tcid and re.fullmatch(r"[a-zA-Z0-9]{8,32}", tcid):
            job["target_cache_id"] = tcid
        # WHY: reanalyze must not take title_key cache-hit after lease reclaim.
        skip_cache = bool(tcid)
        ij.stamp_lease(job, token=token)
        _JOBS[job_id] = job
        _persist_job(job_id, job, force=True)
        _spawn_ingest_worker(
            job_id,
            tmp_path,
            filename,
            kind,
            owner_uid=owner_uid,
            skip_cache=skip_cache,
            content_hash=content_hash,
        )
        _emit("reclaimed")
        try:
            from sentence_reading.llm import evidence_bus as eb

            eb.emit(
                "reclaim_seed",
                severity="boundary",
                job_id=job_id,
                cache_id=str(job.get("target_cache_id") or ""),
                owner_uid=owner_uid,
                content_hash=str(content_hash or ""),
                stage="reclaim",
                details={
                    "target_cache_id_present": 1 if str(job.get("target_cache_id") or "").strip() else 0,
                    "skip_cache": 1 if skip_cache else 0,
                    "kind_pdf": 1 if kind == "pdf" else 0,
                },
                ok=True,
                code="reclaim_seed",
            )
        except Exception:  # noqa: BLE001
            pass
        return True
    except Exception:  # noqa: BLE001
        _emit("reclaim_exception")
        return False


@app.get("/api/ingest/jobs/{job_id}")
async def ingest_job_status(request: Request, job_id: str) -> JSONResponse:
    """업로드·정제 진행률 폴링 (design/71 — memory then owner-scoped GCS)."""
    from sentence_reading.llm import ingest_jobs_gcs as ij

    jid = (job_id or "").strip()
    # EDGE: block path tricks (../); allow job_* memory keys used by tests.
    if not jid.startswith("job_") or "/" in jid or "\\" in jid or ".." in jid:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "job_not_found",
                "message": "작업을 찾을 수 없습니다.",
            },
        )

    user = _request_user(request)
    job = _JOBS.get(jid)
    if user is not None:
        # WHY: other Cloud Run instance — shared truth is users/{uid}/ingest_jobs.
        # design/106: also re-load when local cache is non-terminal so a stale
        # 12% quality snapshot cannot pin the poll forever after GCS advances.
        loaded = ij.load_ingest_job(jid, owner_uid=user.uid)
        if loaded is not None:
            if job is None:
                job = loaded
                _JOBS[jid] = dict(loaded)
            elif not job.get("done") and not job.get("error"):
                gcs_p = int(loaded.get("percent") or 0)
                loc_p = int(job.get("percent") or 0)
                if (
                    loaded.get("done")
                    or loaded.get("error")
                    or gcs_p > loc_p
                    or (
                        gcs_p == loc_p
                        and str(loaded.get("stage") or "")
                        != str(job.get("stage") or "")
                    )
                    or (
                        gcs_p == loc_p
                        and str(loaded.get("message") or "")
                        != str(job.get("message") or "")
                    )
                    or (
                        # design/107 — pick up fresher lease from GCS
                        str(loaded.get("lease_until") or "")
                        != str(job.get("lease_until") or "")
                    )
                ):
                    for key in (
                        "percent",
                        "stage",
                        "message",
                        "done",
                        "error",
                        "result",
                        "content_hash",
                        "filename",
                        "lease_until",
                        "lease_token",
                        "trace_id",
                        "queue_waiting",
                        "queue_member",
                        "queue_started_at",
                    ):
                        if key in loaded:
                            job[key] = loaded[key]

    if job is None:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "job_not_found",
                "message": "작업을 찾을 수 없습니다.",
            },
        )

    owner = str(job.get("owner_uid") or "").strip()
    # WHY: multi-user — never leak another account’s job by id guessing.
    if owner:
        if user is None:
            return JSONResponse(
                status_code=401,
                content={
                    "ok": False,
                    "error": "auth_required",
                    "message": "로그인이 필요합니다.",
                },
            )
        if user.uid != owner:
            return JSONResponse(
                status_code=404,
                content={
                    "ok": False,
                    "error": "job_not_found",
                    "message": "작업을 찾을 수 없습니다.",
                },
            )
        # design/107 — owner poll may restart an abandoned worker (lease expired).
        # design/132 — never reclaim a user-cancelled job.
        if (
            not job.get("done")
            and not job.get("error")
            and not job.get("cancel_requested")
            and not job.get("_local_running")
            and not job.get("queue_waiting")
            and ij.ingest_job_reclaim_enabled()
            and ij.lease_expired(job)
        ):
            await _reclaim_ingest_job_from_gcs(jid, owner)
            job = _JOBS.get(jid) or job
        if job.get("queue_waiting") and not job.get("done"):
            _kick_ingest_queue(owner, why="poll")

    # design/168e — translate stall before client idle 504.
    if job is not None and not job.get("done") and not job.get("error"):
        _maybe_fail_translate_stall(jid, job)
        job = _JOBS.get(jid) or job

    # design/256 — emit view size before serving (proves oversized poll root cause).
    # design/257 — measure the *served* slim view (not raw GCS base64).
    view = ij.public_job_view(jid, job)
    if isinstance(view, dict) and view.get("queue_waiting"):
        from sentence_reading.llm import ingest_queue as iq

        ahead = _QUEUE_AHEAD.get(owner, {}).get(jid)
        if ahead is not None:
            view["queue_ahead"] = int(ahead)
        view["message"] = iq.waiting_message(ahead)
    try:
        from sentence_reading.llm import evidence_bus as eb

        size = ij.measure_job_view_size({"result": view if isinstance(view, dict) else {}})
        raw_size = ij.measure_job_view_size(job)
        size["raw_data_url_n"] = int(raw_size.get("data_url_n") or 0)
        size["raw_est_bytes"] = int(raw_size.get("est_bytes") or 0)
        size["slimmed"] = (
            1
            if int(raw_size.get("data_url_n") or 0) > int(size.get("data_url_n") or 0)
            else 0
        )
        cache_hint = ""
        if isinstance(view, dict):
            cache_hint = str(view.get("cache_id") or "").strip()[:32]
        eb.emit(
            "ingest_job_view_size",
            job_id=jid,
            cache_id=cache_hint,
            owner_uid=str((job or {}).get("owner_uid") or "")[:64],
            trace_id=str((job or {}).get("trace_id") or ""),
            ok=size.get("oversized") != 1,
            code=str(size.get("code") or "ok"),
            route="ingest/jobs",
            details=size,
        )
    except Exception:  # noqa: BLE001
        pass

    return JSONResponse(view)


@app.post("/api/ingest/jobs/{job_id}/cancel")
async def ingest_job_cancel(request: Request, job_id: str) -> JSONResponse:
    """
    design/132 — owner cancels early ingest; discards blobs; no library row.
    Late stages (ready+) refuse so the job can finish.
    """
    from sentence_reading.llm import ingest_jobs_gcs as ij

    if not _ingest_cancel_enabled():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "cancel_disabled",
                "message": "지금은 취소를 사용할 수 없습니다.",
            },
        )

    jid = (job_id or "").strip()
    if not jid.startswith("job_") or "/" in jid or "\\" in jid or ".." in jid:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "job_not_found",
                "message": "작업을 찾을 수 없습니다.",
            },
        )

    user = _request_user(request)
    if user is None:
        return JSONResponse(
            status_code=401,
            content={
                "ok": False,
                "error": "auth_required",
                "message": "로그인이 필요합니다.",
            },
        )

    job = _JOBS.get(jid)
    loaded = ij.load_ingest_job(jid, owner_uid=user.uid)
    if loaded is not None:
        if job is None:
            job = dict(loaded)
            _JOBS[jid] = job
        else:
            # Prefer fresher cancel/stage from GCS when another instance owns it.
            for key in ("stage", "percent", "done", "error", "result", "cancel_requested", "filename"):
                if key in loaded:
                    job[key] = loaded[key]

    if job is None:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "job_not_found",
                "message": "작업을 찾을 수 없습니다.",
            },
        )

    owner = str(job.get("owner_uid") or "").strip()
    # WHY: never reveal whether another user's job_id exists.
    if not owner or owner != user.uid:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "job_not_found",
                "message": "작업을 찾을 수 없습니다.",
            },
        )

    if job.get("done") and job.get("error"):
        # WHY: already terminal failure — nothing to cancel; same 404 as missing.
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "job_not_found",
                "message": "작업을 찾을 수 없습니다.",
            },
        )

    if _ingest_job_too_late_to_cancel(job):
        return JSONResponse(
            status_code=409,
            content={
                "ok": False,
                "error": "cancel_too_late",
                "message": "거의 끝나 취소할 수 없습니다. 그대로 완료됩니다.",
            },
        )

    job["cancel_requested"] = True
    # WHY: peers must see the flag before we wipe (reclaim race).
    _persist_job(jid, job, force=True)

    if job.get("_local_running"):
        # Worker will raise IngestCancelled on next progress tick and wipe.
        return JSONResponse(
            {
                "ok": True,
                "cancelled": True,
                "pending_worker": True,
                "job_id": jid,
            }
        )

    _wipe_ingest_artifacts(
        jid,
        owner_uid=owner,
        filename=str(job.get("filename") or ""),
    )
    if job.get("queue_member"):
        _kick_ingest_queue(owner, why="cancel")
    return JSONResponse(
        {
            "ok": True,
            "cancelled": True,
            "pending_worker": False,
            "job_id": jid,
        }
    )


@app.post("/api/ingest/uploads/{upload_id}/cancel")
async def ingest_upload_cancel(request: Request, upload_id: str) -> JSONResponse:
    """design/132 — discard chunked upload session before complete (owner only)."""
    from sentence_reading.llm import ingest_chunked as ic

    if not _ingest_cancel_enabled():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "cancel_disabled",
                "message": "지금은 취소를 사용할 수 없습니다.",
            },
        )

    uid_upl = (upload_id or "").strip()
    # EDGE: path tricks → same 404 as missing (no existence leak).
    if not ic.valid_upload_id(uid_upl) or "/" in uid_upl or "\\" in uid_upl or ".." in uid_upl:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "upload_not_found",
                "message": "업로드를 찾을 수 없습니다.",
            },
        )

    user = _request_user(request)
    if user is None:
        return JSONResponse(
            status_code=401,
            content={
                "ok": False,
                "error": "auth_required",
                "message": "로그인이 필요합니다.",
            },
        )

    # WHY: get_upload is owner-scoped — wrong/missing uid → None → 404.
    view = ic.get_upload(uid_upl, owner_uid=user.uid)
    if view is None:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "upload_not_found",
                "message": "업로드를 찾을 수 없습니다.",
            },
        )

    ic.delete_upload_session(uid_upl, owner_uid=user.uid)
    return JSONResponse({"ok": True, "cancelled": True, "upload_id": uid_upl})


def _source_kind(filename: str) -> str | None:
    lower = (filename or "").lower()
    if lower.endswith(".pdf"):
        return "pdf"
    if lower.endswith(".docx"):
        return "docx"
    return None


def _file_sha256(path: Path) -> str | None:
    """원본 바이트 SHA-256 — 진행 복원 키 (design/05·21)."""
    h = hashlib.sha256()
    try:
        with path.open("rb") as f:
            while True:
                chunk = f.read(1024 * 1024)
                if not chunk:
                    break
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def _try_cache_hit(
    text: str, kind: str, *, doc_role: str = "main", content_hash: str | None = None
) -> tuple[PaperSession, dict, dict] | None:
    """보관본 히트 시 (session, info, hit_entry)."""
    hit = find_cached_by_text(text, source=kind, doc_role=doc_role)
    if not hit or not hit.get("id"):
        return None
    if str(hit.get("pipeline_version") or "") != PIPELINE_VERSION:
        return None
    # design/400 — `rich-v24` stood from 0.3.51 to 0.3.439, so a pipeline name alone
    # let an August analysis missing its Experimental section be served as current.
    # design/517 — compare the analysis code itself, not the app version: a release
    # that only touches prompts or the phone must not re-pay the Azure layout read.
    current_fp = analysis_fingerprint()
    if not current_fp or str(hit.get("analysis_fingerprint") or "") != current_fp:
        return None
    loaded = load_cached_session(str(hit["id"]))
    if loaded is None:
        return None
    session, info = loaded
    if kind == "docx" and len(session.figures) == 0:
        return None
    # design/465 — another file: its text must carry this paper's opening sentences.
    same_file = bool(content_hash) and (
        str(hit.get("content_hash") or "").strip().lower()
        == str(content_hash).strip().lower()
    )
    if not same_file:
        from sentence_reading.cache.paper_cache import opening_sentences_present

        if not opening_sentences_present([s.text for s in session.sentences], text):
            try:
                from sentence_reading.llm import evidence_bus as eb

                eb.emit(
                    "cache_title_hit_rejected",
                    severity="consistency",
                    cache_id=str(hit["id"]),
                    stage="cache",
                    ok=True,
                    code="body_mismatch",
                    details={"title_key_n": len(str(hit.get("title_key") or ""))},
                )
            except Exception:  # noqa: BLE001
                pass
            return None
    return session, info, hit


async def _backfill_cached_translations(
    job_id: str | None,
    session: PaperSession,
    *,
    kind: str,
    source_path: Path | None,
    content_hash: str | None,
    doc_role: str = "main",
    cache_id: str = "",
    incremental_upload: bool = False,
) -> tuple[PaperSession, list[str]]:
    """
    design/42 — 보관본에 KO가 없으면 번역만 채우고 같은 제목 키로 재저장.
    Gemini 없거나 실패해도 원 세션 반환 (fail-soft).
    """
    from sentence_reading.llm.translate_section import (
        enrich_session_translations,
        needs_translate_backfill,
    )

    warnings: list[str] = []
    if not needs_translate_backfill(
        session.sentences, session.figures, session.translate_digests
    ):
        return session, warnings
    if not gemini_available():
        warnings.append("translate_missing")
        warnings.append("translate_skipped_no_gemini")
        return session, warnings
    # WHY: design/43 — 백필도 문장/요지/캡션 단위로 badge 갱신
    def _bf_progress(message: str, fraction: float = 0.0) -> None:
        if not job_id:
            return
        lo, hi = 88, 93
        pct = int(lo + (hi - lo) * max(0.0, min(1.0, fraction)))
        _job_set(job_id, percent=pct, stage="translate", message=message)

    if job_id:
        _job_set(
            job_id,
            percent=88,
            stage="translate",
            message="보관본 번역 채우는 중",
        )
    def _on_item(kind: str, index: int, ko: str, stage: str) -> None:
        # design/169j — hot path only (session memory). Durable save/GCS at phase end
        # (incremental mid-item upload blocked ThreadPool → missing pool_end).
        from dataclasses import replace

        if kind == "sentence" and 0 <= index < len(session.sentences):
            session.sentences[index] = replace(
                session.sentences[index],
                text_ko=ko,
                text_ko_stage=stage,
            )
        elif kind == "figure" and 0 <= index < len(session.figures):
            session.figures[index] = replace(
                session.figures[index],
                caption_ko=ko,
                caption_ko_stage=stage,
            )
        _ = (ko, incremental_upload)

    try:
        owner_uid = ""
        job_trace = ""
        if job_id:
            j = _JOBS.get(job_id) or {}
            owner_uid = str(j.get("owner_uid") or "")
            job_trace = str(j.get("trace_id") or "")
        sentences, figures, digests, tr_warn = await asyncio.to_thread(
            enrich_session_translations,
            session.sentences,
            session.figures,
            on_progress=_bf_progress,
            on_item=_on_item,
            job_id=str(job_id or ""),
            cache_id=str(cache_id or ""),
            owner_uid=owner_uid,
            trace_id=job_trace,
            run_harmonize=True,
        )
        warnings.extend(tr_warn)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"translate_backfill_failed:{str(exc)[:80]}")
        return session, warnings

    session.sentences = sentences
    session.figures = figures
    session.translate_digests = digests
    try:
        await asyncio.to_thread(
            save_paper_session,
            session,
            debone=True,
            source=kind,
            doc_role=doc_role,
            source_path=source_path,
            content_hash=content_hash,
        )
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"translate_backfill_save_failed:{str(exc)[:80]}")
    return session, warnings


async def _upload_paper_cache_task(cache_id: str) -> None:
    """Persist local session fixes (e.g. references backfill) to GCS."""
    log = __import__("logging").getLogger("sentence_reading.api")
    cid = (cache_id or "").strip()
    if not cid:
        return
    try:
        from sentence_reading.llm.papers_gcs import upload_paper_cache

        await asyncio.to_thread(upload_paper_cache, cid)
    except Exception as exc:  # noqa: BLE001
        log.warning("paper cache upload failed: %s", type(exc).__name__)


async def _open_translate_backfill_task(
    cache_id: str,
    *,
    kind: str,
    doc_role: str,
) -> None:
    """design/99+129 — KO backfill after /open without blocking the HTTP response."""
    log = __import__("logging").getLogger("sentence_reading.api")
    cid = (cache_id or "").strip()
    if not cid:
        return

    def _emit_backfill_fail(reason: str) -> None:
        # design/168d D1.10 — ops event, not log.warning alone.
        try:
            from sentence_reading.llm import ops_events as oev

            oev.emit(
                "open_translate_backfill_fail",
                cache_id=cid,
                details={"reason": reason},
            )
        except Exception:  # noqa: BLE001
            pass

    try:
        from sentence_reading.llm.papers_gcs import (
            download_paper_cache,
            gcs_papers_ready,
            upload_paper_cache,
        )

        if gcs_papers_ready():
            await asyncio.to_thread(
                download_paper_cache, cid, include_figures=False, include_source=True
            )
        loaded = await asyncio.to_thread(load_cached_session, cid, load_images=False)
        if loaded is None:
            _emit_backfill_fail("session_load_miss")
            return
        session, info = loaded
        session, _ = await _backfill_cached_translations(
            None,
            session,
            kind=kind,
            source_path=get_source_path(cid),
            content_hash=str(info.get("content_hash") or "") or None,
            doc_role=str(info.get("doc_role") or doc_role or "main"),
            cache_id=cid,
            incremental_upload=True,
        )
        await asyncio.to_thread(upload_paper_cache, cid)
    except Exception as exc:  # noqa: BLE001
        log.warning("open translate backfill failed: %s", type(exc).__name__)
        reason = re.sub(r"[^a-z0-9_]", "", type(exc).__name__.lower())[:40] or "exception"
        if reason[0].isdigit():
            reason = f"e_{reason}"
        _emit_backfill_fail(reason)
    finally:
        _OPEN_TRANSLATE_BACKFILL_INFLIGHT.discard(cid)


def _spawn_harmonize_residual(
    cache_id: str,
    *,
    job_id: str = "",
    owner_uid: str = "",
    content_hash: str = "",
    attempt_n: int = 1,
) -> bool:
    """Start at most one residual harmonize per cache_id. Returns True if spawned."""
    from sentence_reading.llm.env import harmonize_residual_enabled
    from sentence_reading.llm import harmonize_residual as hr

    if not harmonize_residual_enabled():
        return False
    cid = (cache_id or "").strip()
    if not cid or not hr.try_mark_residual_inflight(cid):
        return False
    asyncio.create_task(
        _run_harmonize_residual(
            cid,
            job_id=str(job_id or ""),
            owner_uid=str(owner_uid or ""),
            content_hash=str(content_hash or ""),
            attempt_n=max(1, int(attempt_n or 1)),
        )
    )
    return True


async def _run_harmonize_residual(
    cache_id: str,
    *,
    job_id: str = "",
    owner_uid: str = "",
    content_hash: str = "",
    attempt_n: int = 1,
) -> None:
    """design/169o — post-ingest sentence/caption harmonize (fail-soft)."""
    from sentence_reading.llm import evidence_bus as eb
    from sentence_reading.llm import harmonize_residual as hr
    from sentence_reading.llm.progressive_writer import ProgressiveWriter
    from sentence_reading.llm.translate_section import (
        count_harmonize_targets,
        harmonize_session_residual,
        ko_counts,
    )

    log = __import__("logging").getLogger("sentence_reading.api")
    cid = (cache_id or "").strip()
    if not cid:
        return
    jid = str(job_id or "")
    uid = str(owner_uid or "")
    ch = str(content_hash or "")
    attempt = max(1, int(attempt_n or 1))
    total = 0
    done_n = 0
    failed_n = 0

    def _emit(kind: str, *, ok: bool = True, details: dict | None = None) -> None:
        try:
            eb.emit(
                kind,
                severity="boundary" if ok else "error",
                job_id=jid,
                cache_id=cid,
                owner_uid=uid,
                content_hash=ch,
                stage="harmonize_residual",
                details=details or {},
                ok=ok,
                code=kind,
            )
        except Exception:  # noqa: BLE001
            pass

    try:
        try:
            from sentence_reading.llm.papers_gcs import (
                download_paper_cache,
                gcs_papers_ready,
                upload_paper_cache,
            )

            if gcs_papers_ready():
                await asyncio.to_thread(
                    download_paper_cache, cid, include_figures=False, include_source=False
                )
        except Exception:  # noqa: BLE001
            pass

        loaded = await asyncio.to_thread(load_cached_session, cid, load_images=False)
        if loaded is None:
            _emit(
                "harmonize_residual_abort",
                ok=False,
                details={"reason": "session_load_miss", "attempt_n": attempt},
            )
            hr.patch_harmonize_index(cid, pending=False, attempt_n=attempt)
            return

        session, info = loaded
        if not ch:
            ch = str(info.get("content_hash") or "")
        digests = dict(session.translate_digests or {})
        total = count_harmonize_targets(session.sentences, session.figures, digests)
        if total < 1:
            hr.patch_harmonize_index(
                cid, pending=False, total=0, done=0, failed=0, attempt_n=attempt
            )
            _emit(
                "harmonize_residual_done",
                details={"total": 0, "done": 0, "attempt_n": attempt},
            )
            return

        hr.patch_harmonize_index(
            cid,
            pending=True,
            total=total,
            done=0,
            failed=0,
            attempt_n=attempt,
        )
        _emit(
            "harmonize_residual_start",
            details={"total": total, "attempt_n": attempt},
        )

        kind = str(info.get("source") or "pdf")
        doc_role = str(info.get("doc_role") or "main")
        debone_ok = bool(info.get("debone"))
        content_hash_save = ch or None

        def _writer_durable() -> None:
            save_paper_session(
                session,
                debone=debone_ok,
                source=kind,
                doc_role=doc_role,
                content_hash=content_hash_save,
                ingest_status="ok",
                force_cache_id=cid,
            )

        prog = ProgressiveWriter(
            publish_fn=lambda: None,
            durable_fn=_writer_durable,
            job_id=jid,
            cache_id=cid,
            owner_uid=uid,
            trace_id="",
        )
        prog.start()

        def _on_item(item_kind: str, index: int, ko: str, stage: str) -> None:
            nonlocal done_n
            hr.apply_on_item_to_session(session, item_kind, index, ko, stage)
            if str(stage or "").lower() == "harmonize":
                done_n += 1
                if done_n == 1 or done_n % 5 == 0 or done_n >= total:
                    hr.patch_harmonize_index(
                        cid,
                        pending=True,
                        total=total,
                        done=done_n,
                        failed=failed_n,
                        attempt_n=attempt,
                    )
                    _emit(
                        "harmonize_residual_progress",
                        details={
                            "total": total,
                            "done": done_n,
                            "failed": failed_n,
                            "attempt_n": attempt,
                        },
                    )
            prog.enqueue_publish(want_durable=index > 0 and index % 8 == 0)

        def _on_progress(message: str, fraction: float = 0.0) -> None:
            _ = (message, fraction)

        new_s, new_f, warn = await asyncio.to_thread(
            harmonize_session_residual,
            list(session.sentences),
            list(session.figures),
            digests,
            on_progress=_on_progress,
            on_item=_on_item,
            job_id=jid,
            cache_id=cid,
            owner_uid=uid,
        )
        session.sentences = new_s
        session.figures = new_f
        await asyncio.to_thread(prog.flush)
        _writer_durable()

        remaining = count_harmonize_targets(
            session.sentences, session.figures, digests
        )
        failed_n = max(0, remaining)
        done_n = max(0, total - failed_n)
        # One residual pass finished — do not leave pending forever on soft rejects.
        pending = False
        # If gemini missing or no digest, clear pending honestly as abort.
        if "harmonize_skipped_no_digest" in warn or "harmonize_skipped_no_gemini" in warn:
            _emit(
                "harmonize_residual_abort",
                ok=False,
                details={
                    "total": total,
                    "done": done_n,
                    "failed": failed_n,
                    "attempt_n": attempt,
                    "warn": (warn[:3] if warn else []),
                },
            )
        elif failed_n > 0:
            _emit(
                "harmonize_residual_partial",
                ok=False,
                details={
                    "total": total,
                    "done": done_n,
                    "failed": failed_n,
                    "attempt_n": attempt,
                },
            )
        else:
            _emit(
                "harmonize_residual_done",
                details={
                    "total": total,
                    "done": done_n,
                    "attempt_n": attempt,
                    "ko_sentence_n": ko_counts(session.sentences, session.figures)[0],
                },
            )
        hr.patch_harmonize_index(
            cid,
            pending=pending,
            total=total,
            done=done_n,
            failed=failed_n,
            attempt_n=attempt,
        )
        # Refresh job result if still in memory (client may have stopped polling).
        if jid:
            job = _JOBS.get(jid)
            if isinstance(job, dict) and isinstance(job.get("result"), dict):
                job["result"]["harmonize_pending"] = pending
                job["result"]["harmonize_total"] = total
                job["result"]["harmonize_done"] = done_n
                job["result"]["harmonize_failed"] = failed_n
                job["result"]["harmonize_attempt_n"] = attempt
                try:
                    _persist_job(jid, job, force=True)
                except Exception:  # noqa: BLE001
                    pass
        try:
            from sentence_reading.llm.papers_gcs import (
                gcs_papers_ready,
                upload_paper_cache,
            )

            if gcs_papers_ready():
                await asyncio.to_thread(upload_paper_cache, cid)
        except Exception:  # noqa: BLE001
            pass
    except Exception as exc:  # noqa: BLE001
        log.warning("harmonize residual failed: %s", type(exc).__name__)
        _emit(
            "harmonize_residual_abort",
            ok=False,
            details={
                "reason": type(exc).__name__[:40],
                "attempt_n": attempt,
                "total": total,
                "done": done_n,
            },
        )
        try:
            hr.patch_harmonize_index(
                cid,
                pending=True,
                total=total,
                done=done_n,
                failed=max(failed_n, 1),
                attempt_n=attempt,
            )
        except Exception:  # noqa: BLE001
            pass
    finally:
        hr.clear_residual_inflight(cid)


async def _run_ingest_job(
    job_id: str,
    tmp_path: Path,
    filename: str,
    kind: str,
    *,
    skip_cache: bool = False,
    content_hash: str | None = None,
) -> None:
    from sentence_reading.llm import ingest_jobs_gcs as ij

    warnings: list[str] = []
    job = _JOBS.get(job_id)
    if job is not None:
        job["_local_running"] = True
        job["worker_instance_id"] = ij.worker_instance_id()
        ij.stamp_lease(job)
        _persist_job(job_id, job, force=True)
    # design/174 — bind owner uid for whole pipeline (early+final save → GCS index).
    owner = str((job or {}).get("owner_uid") or "").strip()
    heartbeat = asyncio.create_task(_ingest_lease_heartbeat(job_id))
    try:
        with gcs_uid_scope(owner or None):
            await _run_ingest_job_body(
                job_id,
                tmp_path,
                filename,
                kind,
                skip_cache=skip_cache,
                content_hash=content_hash,
                warnings=warnings,
            )
    finally:
        heartbeat.cancel()
        try:
            await heartbeat
        except asyncio.CancelledError:
            pass
        fin = _JOBS.get(job_id)
        if fin is not None:
            fin["_local_running"] = False
        if (fin or job or {}).get("queue_member") and owner:
            _kick_ingest_queue(owner, why="job_end")


# design/493 — owners with a server queue seen by this instance (sweeper walks them).
_QUEUE_UIDS: set[str] = set()
# owner → {job_id: live jobs ahead}, refreshed on every advance.
_QUEUE_AHEAD: dict[str, dict[str, int]] = {}
_QUEUE_KICK_AT: dict[str, float] = {}
_QUEUE_LOCKS: dict[str, asyncio.Lock] = {}
_QUEUE_POLL_KICK_S = 15.0


def _kick_ingest_queue(uid: str, *, why: str) -> None:
    import time as _time

    u = (uid or "").strip()
    if not u:
        return
    if why == "poll":
        now = _time.monotonic()
        if now - _QUEUE_KICK_AT.get(u, 0.0) < _QUEUE_POLL_KICK_S:
            return
        _QUEUE_KICK_AT[u] = now
    try:
        asyncio.get_running_loop().create_task(_advance_ingest_queue(u, why=why))
    except RuntimeError:
        pass


async def _advance_ingest_queue(uid: str, *, why: str = "") -> dict:
    """design/493 — start the owner's next waiting job when nothing ahead is alive."""
    from datetime import datetime as _dt, timezone as _tz

    from sentence_reading.llm import ingest_jobs_gcs as ij
    from sentence_reading.llm import ingest_queue as iq

    u = (uid or "").strip()
    if not u or not iq.server_queue_enabled() or not ij.ingest_jobs_gcs_enabled():
        return {"action": "off"}
    lock = _QUEUE_LOCKS.setdefault(u, asyncio.Lock())
    async with lock:
        items = iq.load_queue(u)
        if not items:
            _QUEUE_UIDS.discard(u)
            _QUEUE_AHEAD.pop(u, None)
            return {"action": "empty"}
        _QUEUE_UIDS.add(u)
        seen: dict[str, dict] = {}

        def _load(jid: str) -> dict | None:
            loaded = ij.load_ingest_job(jid, owner_uid=u)
            if loaded is None:
                return None
            job = dict(loaded)
            mem = _JOBS.get(jid)
            if isinstance(mem, dict) and mem.get("_local_running"):
                job["_local_running"] = True
            seen[jid] = job
            return job

        plan = iq.plan_advance(items, _load)
        if plan["drop"]:
            iq.drop_jobs(u, set(plan["drop"]))
        _QUEUE_AHEAD[u] = iq.ahead_counts(items, plan["drop"])
        action = str(plan["action"])
        jid = str(plan["job_id"])
        started = False
        if action == "start":
            job = seen.get(jid) or {}
            job.pop("_local_running", None)
            flip = {
                "queue_waiting": False,
                "queue_started_at": _dt.now(_tz.utc).isoformat(),
                "stage": "queued",
                "message": "시작해요",
            }
            job.update(flip)
            if ij.save_ingest_job(jid, job):
                mem = _JOBS.get(jid)
                if isinstance(mem, dict):
                    mem.update(flip)
                started = await _reclaim_ingest_job_from_gcs(jid, u)
        elif action == "reclaim":
            started = await _reclaim_ingest_job_from_gcs(jid, u)
        try:
            from sentence_reading.llm import evidence_bus as eb

            eb.emit(
                "ingest_queue_advance",
                job_id=jid,
                owner_uid=u,
                stage=action,
                ok=action != "start" or bool(started),
                details={
                    "why": str(why or "")[:24],
                    "action": action,
                    "started": 1 if started else 0,
                    "queue_n": len(items),
                    "drop_n": len(plan["drop"]),
                    "live_n": int(plan["live_n"]),
                },
            )
        except Exception:  # noqa: BLE001
            pass
        return {**plan, "started": started}


def _spawn_ingest_worker(
    job_id: str,
    tmp_path: Path,
    filename: str,
    kind: str,
    *,
    owner_uid: str = "",
    skip_cache: bool = False,
    content_hash: str | None = None,
) -> None:
    """design/173c — inline create_task or external worker wake."""
    from sentence_reading.llm import ingest_jobs_gcs as ij
    from sentence_reading.llm import ingest_worker_wake as iww

    uid = (owner_uid or str((_JOBS.get(job_id) or {}).get("owner_uid") or "")).strip()

    if ij.ingest_inline_enabled():
        asyncio.create_task(
            _run_ingest_job(
                job_id,
                tmp_path,
                filename,
                kind,
                skip_cache=skip_cache,
                content_hash=content_hash,
            )
        )
        return

    try:
        Path(tmp_path).unlink(missing_ok=True)
    except OSError:
        pass

    async def _wake() -> None:
        if not uid:
            return
        job = _JOBS.get(job_id)
        wake = await iww.wake_ingest_worker(
            job_id,
            uid,
            wake_path="spawn",
            trace_id=str((job or {}).get("trace_id") or ""),
        )
        iww.stash_wake_on_job(job if isinstance(job, dict) else None, wake)

    asyncio.create_task(_wake())


async def _run_ingest_job_body(
    job_id: str,
    tmp_path: Path,
    filename: str,
    kind: str,
    *,
    skip_cache: bool = False,
    content_hash: str | None = None,
    warnings: list[str],
) -> None:
    try:
        from sentence_reading.llm import ingest_jobs_gcs as ij
        from sentence_reading.llm import ingest_resume_payload as irp

        label = "PDF" if kind == "pdf" else "Word"
        if not content_hash:
            content_hash = await asyncio.to_thread(_file_sha256, tmp_path)

        # design/136 — keep first article only; ambiguous multi-PDF → fail closed.
        if kind == "pdf":
            from sentence_reading.pdf.adjacent_articles import (
                AdjacentArticlesError,
                prepare_pdf_first_article,
            )

            try:
                trimmed_path, adj_plan = await asyncio.to_thread(
                    prepare_pdf_first_article, tmp_path
                )
            except AdjacentArticlesError as exc:
                raise RuntimeError(str(exc)) from exc
            except ValueError as exc:
                if str(exc) == "encrypted_pdf":
                    raise RuntimeError("암호로 보호된 PDF는 열 수 없습니다.") from exc
                raise
            if trimmed_path != tmp_path:
                # WHY: ingest must hash/process the cut PDF, not the foreign pages.
                try:
                    Path(tmp_path).unlink(missing_ok=True)
                except OSError:
                    pass
                tmp_path = Path(trimmed_path)
                content_hash = await asyncio.to_thread(_file_sha256, tmp_path)
                warnings.append("adjacent_articles_trimmed")
                _job_set(
                    job_id,
                    percent=4,
                    stage="extract",
                    message="첫 논문만 남기는 중",
                )
            elif adj_plan.reason == "single_article":
                pass
            _ = adj_plan


        job0 = _JOBS.get(job_id) or {}
        resume_pl = job0.get("_resume_payload")
        if not isinstance(resume_pl, dict):
            resume_pl = None
        # design/112 — if reclaim handed a payload, skip prior Gemini stages.
        resume_completed = str((resume_pl or {}).get("completed") or "")
        skip_vision = resume_completed in {
            "vision",
            "debone",
            "ready",
            "translate",
        }
        skip_debone = resume_completed in {"debone", "ready", "translate"}
        jump_ready = resume_completed in {"ready", "translate"}
        # WHY: completed=translate means KO already in payload — skip Gemini enrich.
        skip_translate = resume_completed == "translate"
        vision_resume = None
        if resume_completed == "vision_partial" and isinstance(resume_pl, dict):
            vision_resume = {
                "decision": resume_pl.get("decision") or {},
                "vision_indices": resume_pl.get("vision_indices") or [],
                "vision_done": int(resume_pl.get("vision_done") or 0),
                "pages": resume_pl.get("pages"),
                "warnings": resume_pl.get("warnings") or [],
            }

        def _owner() -> str:
            return str((_JOBS.get(job_id) or {}).get("owner_uid") or "")

        def _save_payload(doc: dict) -> None:
            owner = _owner()
            if not owner or not ij.ingest_resume_skip_enabled():
                return
            doc = dict(doc)
            doc.setdefault("job_id", job_id)
            doc.setdefault("owner_uid", owner)
            doc.setdefault("content_hash", str(content_hash or ""))
            doc.setdefault("pipeline_version", PIPELINE_VERSION)
            doc["updated_at"] = irp.utc_now_iso()
            ok = ij.save_ingest_payload(job_id, doc, owner_uid=owner)
            if not ok:
                return
            j = _JOBS.get(job_id)
            if j is not None:
                # WHY: envelope points at server-minted relative key only.
                pref = f"{job_id}.json"
                cur = j.get("checkpoint") if isinstance(j.get("checkpoint"), dict) else {}
                j["checkpoint"] = ij.build_checkpoint(
                    stage=str(j.get("stage") or doc.get("completed") or "vision"),
                    content_hash=str(content_hash or ""),
                    pipeline_version=PIPELINE_VERSION,
                    cursor=(cur or {}).get("cursor")
                    if isinstance((cur or {}).get("cursor"), dict)
                    else None,
                    payload_ref=pref,
                )
                _persist_job(job_id, j, force=True)

        def _discard_resume(reason: str) -> None:
            # Product: resume failure → discard + continue as full restart.
            j = _JOBS.get(job_id)
            if j is not None:
                j.pop("_resume_payload", None)
                j["checkpoint"] = None
            owner = _owner()
            if owner:
                try:
                    ij.delete_ingest_payload(job_id, owner_uid=owner)
                except Exception:  # noqa: BLE001
                    pass
            _ = reason  # machine reason kept out of user-facing copy

        text_pre_filter = ""
        # design/337 — captured beside the figure extract, not re-read hundreds of
        # lines later where a concurrent ingest could have replaced it.
        _layout_artifacts_early: dict | None = None
        # design/331 — set when the Azure reading-order path runs.
        _azure_refs_text = ""
        # design/481 — the display equations that path dropped from the text.
        _equation_boxes: list = []
        if resume_pl and (
            skip_vision or vision_resume is not None
        ) and isinstance(resume_pl.get("pages"), list):
            # WHY: vision_partial also reuses pages so we do not re-extract then overwrite.
            pdf_pages = [str(p or "") for p in resume_pl["pages"]]
            text = str(resume_pl.get("text") or pdf_extract.join_page_texts(pdf_pages))
            warnings.extend(str(w) for w in (resume_pl.get("warnings") or []) if w)
            floor = ij.stage_percent_floor(
                "vision" if vision_resume is not None else "vision"
            )
            _job_set(
                job_id,
                percent=max(floor, int((_JOBS.get(job_id) or {}).get("percent") or floor)),
                stage="vision",
                message=str(
                    (_JOBS.get(job_id) or {}).get("message")
                    or (
                        "비전 이어받는 중"
                        if vision_resume is not None
                        else "이어받는 중"
                    )
                ),
            )
        else:
            _job_set(job_id, percent=5, stage="extract", message=f"{label} 읽는 중")
            pdf_pages = None
            try:
                if kind == "pdf":
                    pdf_pages = await asyncio.to_thread(
                        pdf_extract.extract_text_by_page, tmp_path
                    )
                    text = pdf_extract.join_page_texts(pdf_pages)
                else:
                    text = await asyncio.to_thread(docx_extract.extract_text, tmp_path)
            except ValueError as exc:
                if str(exc) == "encrypted_pdf":
                    raise RuntimeError("암호로 보호된 PDF는 열 수 없습니다.") from exc
                raise
            except Exception as exc:
                raise RuntimeError(f"{label} 텍스트 추출 실패: {exc}") from exc
            # design/321 — vision OCR and section_flow overwrite `text`, and debone
            # coverage is measured against that overwrite. This is the only copy
            # that can price what extraction dropped. A vision resume starts from
            # already-filtered pages, so it stays empty and reports no census
            # rather than a false 1.0.
            text_pre_filter = text

        from sentence_reading.pdf.supplementary_detect import (
            detect_doc_role_detailed,
            normalize_doc_role,
        )

        def _emit_doc_role_detect(det, *, stage: str, prior_role: str = "") -> None:
            # design/222 — overkill role sensors (no paper text / paths in details).
            try:
                from sentence_reading.llm import evidence_bus as eb

                if not eb.evidence_bus_enabled():
                    return
                eb.record(
                    "doc_role_detect_start",
                    severity="lifecycle",
                    stage=stage,
                    job_id=job_id,
                    content_hash=str(content_hash or ""),
                    details={
                        "head_len": int(det.head_len),
                        "filename_si_hint": 1 if det.filename_si_hint else 0,
                    },
                )
                eb.record(
                    "doc_role_detect_done",
                    severity="boundary",
                    stage=stage,
                    job_id=job_id,
                    content_hash=str(content_hash or ""),
                    ok=True,
                    details={
                        "role": det.role,
                        "reason": det.reason,
                        "marker_hit": 1 if det.marker_hit else 0,
                        "filename_si_hint": 1 if det.filename_si_hint else 0,
                        "page_label_hit": 1 if det.page_label_hit else 0,
                        "stripped_format": 1 if det.stripped_format else 0,
                        "override": 1 if det.override else 0,
                        "head_len": int(det.head_len),
                        **(
                            {"prior_role": prior_role, "changed": 1 if prior_role and prior_role != det.role else 0}
                            if prior_role
                            else {}
                        ),
                    },
                )
            except Exception:
                pass

        job_doc_override = str((_JOBS.get(job_id) or {}).get("doc_role") or "").strip()
        _fn_for_role = str(filename or "")
        det0 = detect_doc_role_detailed(
            text,
            filename=_fn_for_role,
            override=job_doc_override or None,
        )
        doc_role = det0.role
        _emit_doc_role_detect(det0, stage="pre_vision")

        # WHY: 파일명 말고 논문 제목 — 원문 앞부분에 캐시 제목이 있으면 즉시 로드
        # 재분석(skip_cache) 또는 원본 백필은 히트 경로에서도 진행
        if not skip_cache and not jump_ready:
            _job_set(job_id, percent=10, stage="cache", message="제목으로 보관본 찾는 중")
            cached = await asyncio.to_thread(
                _try_cache_hit, text, kind, doc_role=doc_role, content_hash=content_hash
            )
            if cached is not None:
                # design/132 — cancel before binding an existing library id to this job.
                _ensure_ingest_not_cancelled(job_id)
                session, info, hit = cached
                await asyncio.to_thread(
                    attach_source_file, str(hit["id"]), tmp_path, source=kind
                )
                want_tr = bool(
                    (_JOBS.get(job_id) or {}).get("want_translate", True)
                )
                bf_warn: list[str] = []
                if want_tr:
                    session, bf_warn = await _backfill_cached_translations(
                        job_id,
                        session,
                        kind=kind,
                        source_path=tmp_path,
                        content_hash=content_hash,
                        doc_role=str(hit.get("doc_role") or doc_role),
                    )
                else:
                    bf_warn = ["translate_skipped_opt_out"]
                session_id = _remember_session(session)
                data = session.to_public_dict(include_images=False)
                data["ok"] = True
                data["session_id"] = session_id
                data["debone"] = bool(info.get("debone"))
                data["from_cache"] = True
                data["cache_id"] = hit["id"]
                data["source"] = kind
                data["has_source"] = get_source_path(str(hit["id"])) is not None
                if content_hash:
                    data["content_hash"] = content_hash
                data["warnings"] = list(bf_warn)
                _finish_job(job_id, data, message="보관본에서 불러옴")
                return

        # WHY: PDF만 적응형 vision — 스캔·손상 페이지 복구 후 캐시 재조회
        if kind == "pdf" and pdf_pages is not None and not skip_vision:

            def on_recover(
                stage: str, done: int, total: int, message: str
            ) -> None:
                if stage == "quality":
                    pct = 12 + (8 if total and done >= total else 4)
                elif stage == "vision" and total > 0:
                    # Seed near resume floor when mid-vision reclaim.
                    base = 20
                    if vision_resume is not None:
                        base = max(
                            20,
                            int((_JOBS.get(job_id) or {}).get("percent") or 20),
                        )
                    pct = base + int(18 * (done / total))
                    pct = min(38, pct)
                else:
                    pct = 18
                cur = {"done": done, "total": total} if total > 0 else None
                _job_set(
                    job_id,
                    percent=pct,
                    stage=stage,
                    message=message,
                    cursor=cur,
                )

            def on_vision_checkpoint(snap: dict) -> None:
                # Persist vision_partial under owner only — never on public poll.
                dec = snap.get("decision")
                _save_payload(
                    {
                        **irp.base_payload(
                            job_id=job_id,
                            owner_uid=_owner(),
                            content_hash=str(content_hash or ""),
                            completed="vision_partial",
                        ),
                        "pages": list(snap.get("pages") or []),
                        "text": pdf_extract.join_page_texts(
                            list(snap.get("pages") or [])
                        ),
                        "warnings": list(snap.get("warnings") or []),
                        "decision": irp.decision_to_dict(dec),
                        "vision_indices": list(snap.get("vision_indices") or []),
                        "vision_done": int(snap.get("vision_done") or 0),
                    }
                )

            if vision_resume is not None:
                _job_set(
                    job_id,
                    percent=max(20, int((_JOBS.get(job_id) or {}).get("percent") or 20)),
                    stage="vision",
                    message="비전 이어받는 중",
                )
            else:
                _job_set(job_id, percent=12, stage="quality", message="추출 품질 보는 중")
            recovered = await asyncio.to_thread(
                recover_pdf_text,
                tmp_path,
                pdf_pages,
                on_progress=on_recover,
                resume=vision_resume,
                on_checkpoint=on_vision_checkpoint,
            )
            text = recovered.text
            pdf_pages = recovered.pages
            warnings.extend(recovered.warnings)
            # design/331 — carry Azure's bibliography to the recall denominator.
            _azure_refs_text = getattr(recovered, "references_text", "") or ""
            # design/352 — the boxes' own offsets, so a sentence's position never has to
            # be guessed by searching the paper for six of its words.
            _box_marks = list(getattr(recovered, "box_marks", None) or [])
            _equation_boxes = list(getattr(recovered, "equations", None) or [])
            # design/222 — vision may surface SI cover text that pre-vision head missed.
            if not job_doc_override:
                prior = doc_role
                det_v = detect_doc_role_detailed(text, filename=_fn_for_role)
                if det_v.role != doc_role:
                    try:
                        from sentence_reading.llm import evidence_bus as eb

                        if eb.evidence_bus_enabled():
                            eb.record(
                                "doc_role_redetect_after_vision",
                                severity="lifecycle",
                                stage="post_vision",
                                job_id=job_id,
                                content_hash=str(content_hash or ""),
                                ok=True,
                                details={
                                    "prior_role": prior,
                                    "role": det_v.role,
                                    "reason": det_v.reason,
                                    "changed": 1,
                                },
                            )
                    except Exception:
                        pass
                doc_role = det_v.role
                _emit_doc_role_detect(det_v, stage="post_vision", prior_role=prior)
            # design/112 — durable vision boundary for later reclaim skip.
            _save_payload(
                {
                    **irp.base_payload(
                        job_id=job_id,
                        owner_uid=_owner(),
                        content_hash=str(content_hash or ""),
                        completed="vision",
                    ),
                    "pages": list(pdf_pages or []),
                    "text": text,
                    "warnings": list(warnings),
                    "vision_pages": list(recovered.vision_pages or []),
                    "decision": irp.decision_to_dict(recovered.decision),
                    "vision_indices": list(recovered.vision_pages or []),
                    "vision_done": len(recovered.vision_pages or []),
                }
            )
            if recovered.vision_pages and not skip_cache:
                # 복구 후 제목이 보이면 보관본 재사용
                _job_set(job_id, percent=40, stage="cache", message="복구 후 보관본 확인")
                cached = await asyncio.to_thread(
                    _try_cache_hit, text, kind, doc_role=doc_role, content_hash=content_hash
                )
                if cached is not None:
                    session, info, hit = cached
                    await asyncio.to_thread(
                        attach_source_file, str(hit["id"]), tmp_path, source=kind
                    )
                    want_tr = bool(
                        (_JOBS.get(job_id) or {}).get("want_translate", True)
                    )
                    bf_warn = []
                    if want_tr:
                        session, bf_warn = await _backfill_cached_translations(
                            job_id,
                            session,
                            kind=kind,
                            source_path=tmp_path,
                            content_hash=content_hash,
                        )
                    else:
                        bf_warn = ["translate_skipped_opt_out"]
                    session_id = _remember_session(session)
                    data = session.to_public_dict(include_images=False)
                    data["ok"] = True
                    data["session_id"] = session_id
                    data["debone"] = bool(info.get("debone"))
                    data["from_cache"] = True
                    data["cache_id"] = hit["id"]
                    data["source"] = kind
                    data["has_source"] = get_source_path(str(hit["id"])) is not None
                    if content_hash:
                        data["content_hash"] = content_hash
                    data["warnings"] = list(warnings) + list(bf_warn)
                    _finish_job(job_id, data, message="보관본에서 불러옴")
                    return

        _job_set(job_id, percent=42, stage="figures", message="그림 찾는 중")
        try:
            if kind == "pdf":
                figures = await asyncio.to_thread(
                    pdf_extract.extract_figures, tmp_path, doc_role=doc_role
                )
            else:
                figures = await asyncio.to_thread(
                    docx_extract.extract_figures, tmp_path, doc_role=doc_role
                )
        except Exception as exc:
            from sentence_reading.pdf.caption_lumps import CaptionLumpError

            if isinstance(exc, CaptionLumpError):
                raise RuntimeError(str(exc)) from exc
            figures = []
            if kind == "docx":
                warnings.append("docx_figures_partial")

        # design/317 — Azure fail-closed is swallowed inside extract_figures.
        azure_layout_msg = ""
        try:
            azure_layout_msg = pdf_extract.apply_azure_layout_failed_warning(warnings)
        except Exception:  # noqa: BLE001
            azure_layout_msg = ""
        if azure_layout_msg:
            _job_set(
                job_id,
                percent=42,
                stage="figures",
                message=azure_layout_msg,
            )

        # design/288 E5 — figure extract outcome (counts only).
        try:
            from sentence_reading.llm import evidence_bus as eb

            _role = str(doc_role or "").strip().lower()
            if _role in ("supplementary", "si", "supp"):
                _role_tok = "supplementary"
                _supp = 1
            elif _role == "merged":
                _role_tok = "merged"
                _supp = 0
            elif _role:
                _role_tok = "main" if _role == "main" else _role[:32]
                _supp = 0
            else:
                _role_tok = "empty"
                _supp = 0
            _census = {
                "blip_n": 0,
                "imagedata_n": 0,
                "caption_n": 0,
                "vml_unseen_n": 0,
                "table_grid_n": 0,
                "table_max_rows": 0,
                "table_over_png_cap_n": 0,
            }
            _az = {}
            try:
                _az = pdf_extract.get_last_figure_extract_status()
            except Exception:  # noqa: BLE001
                _az = {}
            # design/321 — Azure bodies vs carousel slots; 0 when not the v2 path.
            _slot_census: dict[str, int] = {}
            try:
                from sentence_reading.pdf.extract_figures_v2 import (
                    get_last_slot_census,
                )

                _slot_census = get_last_slot_census(tmp_path) or {}
            except Exception:  # noqa: BLE001
                _slot_census = {}
            # design/337 — capture the geometry here, next to the extract that
            # produced it. Reading it ~500 lines and many awaits later left a
            # window for a concurrent ingest to overwrite the module globals, and
            # the value is persisted, so a crossed read is a data defect.
            if kind == "pdf":
                try:
                    from sentence_reading.pdf.extract_figures_v2 import (
                        get_last_layout_artifacts,
                    )

                    _layout_artifacts_early = get_last_layout_artifacts(tmp_path)
                except Exception:  # noqa: BLE001
                    _layout_artifacts_early = None
            if kind == "docx":
                try:
                    _census = docx_extract.figure_source_census(tmp_path)
                except Exception:  # noqa: BLE001
                    pass
            eb.emit(
                "figure_extract_done",
                severity="boundary",
                job_id=job_id,
                stage="figures",
                details={
                    "doc_role": _role_tok,
                    "fig_n": len(figures or []),
                    "supplementary": _supp,
                    "empty": 1 if len(figures or []) == 0 else 0,
                    "blip_n": int(_census.get("blip_n") or 0),
                    "imagedata_n": int(_census.get("imagedata_n") or 0),
                    "caption_n": int(_census.get("caption_n") or 0),
                    "vml_unseen_n": int(_census.get("vml_unseen_n") or 0),
                    # design/327 — grids that went to a slot, not to sentences.
                    "table_grid_n": int(_census.get("table_grid_n") or 0),
                    # design/329 — rows the table PNG cannot show.
                    "table_max_rows": int(_census.get("table_max_rows") or 0),
                    "table_over_png_cap_n": int(
                        _census.get("table_over_png_cap_n") or 0
                    ),
                    "slot_s_n": sum(
                        1
                        for f in (figures or [])
                        if str(getattr(f, "slot_key", "") or "")
                        .strip()
                        .lower()
                        .startswith(("fig:s", "table:s"))
                    ),
                    "azure_outcome": str(_az.get("outcome") or "")[:32],
                    "azure_failed": 1
                    if str(_az.get("warning") or "")
                    == pdf_extract.AZURE_LAYOUT_FAILED_WARNING
                    else 0,
                    "body_n": int(_slot_census.get("body_n") or 0),
                    "slot_n": int(_slot_census.get("slot_n") or 0),
                    "empty_n": int(_slot_census.get("empty_n") or 0),
                    "partial_n": int(_slot_census.get("partial_n") or 0),
                    "filled_n": int(_slot_census.get("filled_n") or 0),
                    "unused_body_n": int(_slot_census.get("unused_body_n") or 0),
                },
                ok=True,
                code="figure_extract_done",
            )
        except Exception:  # noqa: BLE001
            pass

        # WHY: 캡션의 ◦C 등 lookalike — 문장 경로와 동일 정규화
        if figures:
            figures = [
                Figure(
                    id=f.id,
                    image_src=f.image_src,
                    caption=normalize_scientific_glyphs(f.caption),
                    page_index=f.page_index,
                    slot_key=f.slot_key or "",
                )
                for f in figures
            ]

        debone_ok = False
        _split_via = ""
        _title_guess = ""
        # design/343 — empty unless the survey proposed names that passed the gate.
        _speak_terms: dict[str, str] = {}
        ingest_quality: dict | None = None
        sentences: list = []
        references: list = []
        document_citation: dict = {}
        title = Path(filename).stem or "Untitled"
        digests: dict = {}
        resumed_debone = False
        text_for_sentences = text
        _heading_marks: list = []
        if skip_debone and isinstance(resume_pl, dict) and resume_pl.get("sentences"):
            try:
                restored = []
                for row in resume_pl.get("sentences") or []:
                    s = irp.sentence_from_dict(row) if isinstance(row, dict) else None
                    if s is not None:
                        restored.append(s)
                if not restored:
                    raise ValueError("empty_sentences")
                sentences = restored
                debone_ok = bool(resume_pl.get("debone_ok"))
                title = str(resume_pl.get("title") or title)
                references = list(resume_pl.get("references") or [])
                from sentence_reading.document_citation import public_document_citation

                document_citation = public_document_citation(
                    resume_pl.get("document_citation")
                )
                digests = dict(resume_pl.get("translate_digests") or {})
                warnings.extend(
                    str(w) for w in (resume_pl.get("warnings") or []) if w
                )
                iq_raw = resume_pl.get("ingest_quality")
                if isinstance(iq_raw, dict):
                    ingest_quality = iq_raw
                resumed_debone = True
                floor = ij.stage_percent_floor("debone")
                _job_set(
                    job_id,
                    percent=max(
                        floor, int((_JOBS.get(job_id) or {}).get("percent") or floor)
                    ),
                    stage="debone",
                    message=str(
                        (_JOBS.get(job_id) or {}).get("message") or "다듬기 이어받음"
                    ),
                )
            except Exception:  # noqa: BLE001
                _discard_resume("debone_load")
                skip_debone = False
                jump_ready = False
                skip_translate = False
                resumed_debone = False
                sentences = []

        if not resumed_debone:
            from sentence_reading.cite_refs import (
                bibliography_public,
                cut_bibliography_for_sentences,
                extract_bibliography,
                filter_bibliography_sentences,
            )

            # design/263 — refs from full text; SI sentence stream cuts bib region.
            references = bibliography_public(extract_bibliography(text))
            text_for_sentences = text
            if doc_role == "supplementary" and references:
                cut = cut_bibliography_for_sentences(text)
                if cut.strip() and cut != text:
                    text_for_sentences = cut

            if gemini_available() and text_for_sentences.strip():

                _debone_prog_done = -1
                _debone_chunk_t0 = __import__("time").monotonic()

                def on_progress(done: int, total: int) -> None:
                    nonlocal _debone_prog_done, _debone_chunk_t0
                    if total <= 0:
                        return
                    pct = 48 + int(44 * (done / total))
                    force_persist = False
                    if done <= 0:
                        msg = "논문 훑는 중"
                        _debone_prog_done = done
                        _debone_chunk_t0 = __import__("time").monotonic()
                    elif done == 1 and total > 1:
                        msg = "다듬기 시작"
                        _debone_prog_done = done
                        _debone_chunk_t0 = __import__("time").monotonic()
                    else:
                        chunk_done = max(0, done - 1)
                        chunk_total = max(1, total - 1)
                        # Heartbeat: same done re-fired mid-Gemini — vary message + force GCS
                        # so client hang (design/134 msgUp) resets across worker isolation.
                        if done == _debone_prog_done:
                            elapsed = max(
                                1, int(__import__("time").monotonic() - _debone_chunk_t0)
                            )
                            msg = f"다듬는 중 {chunk_done}/{chunk_total} · {elapsed}초"
                            force_persist = True
                        else:
                            msg = f"다듬는 중 {chunk_done}/{chunk_total}"
                            _debone_prog_done = done
                            _debone_chunk_t0 = __import__("time").monotonic()
                    _job_set(
                        job_id,
                        percent=pct,
                        stage="debone",
                        message=msg,
                        cursor={"done": done, "total": total},
                        force_persist=force_persist,
                    )

                _job_set(job_id, percent=48, stage="debone", message="논문 훑는 중")
                _heading_marks = _box_marks if text_for_sentences == text else []
                result: DeboneResult = await asyncio.to_thread(
                    debone_sentences,
                    text_for_sentences,
                    on_progress,
                    _heading_marks,
                )
                if result.ok and result.sentences:
                    sentences = result.sentences
                    debone_ok = True
                    _title_guess = str(result.title_guess or "")
                    # design/343 — this paper's verified compound names travel with
                    # the paper, not in a module global (design/337).
                    _speak_terms = dict(result.speak_terms or {})
                    if result.warnings:
                        warnings.extend(result.warnings)
                    elif result.warning:
                        warnings.extend(
                            x for x in result.warning.split(";") if x.strip()
                        )
                    ingest_quality = result.ingest_quality
                else:
                    warnings.append(result.warning or "gemini_debone_failed")
                    if result.warnings:
                        warnings.extend(result.warnings)
                    ingest_quality = result.ingest_quality
                    _job_set(job_id, percent=90, stage="split", message="기본 문장 나누기")
                    sentences, _split_via = await asyncio.to_thread(
                        split_into_sentences_detailed, text_for_sentences
                    )
            else:
                if not gemini_available() and "gemini_key_missing" not in warnings:
                    warnings.append("gemini_key_missing")
                _job_set(job_id, percent=70, stage="split", message="문장 나누는 중")
                sentences, _split_via = await asyncio.to_thread(
                    split_into_sentences_detailed, text_for_sentences
                )
            if sentences and _split_via:
                try:
                    from sentence_reading.llm import evidence_bus as eb
                    from sentence_reading.pdf.sentences import split_stub_stats

                    _stats = split_stub_stats(sentences, splitter=_split_via)
                    eb.emit(
                        "sentence_split_done",
                        severity="boundary",
                        job_id=job_id,
                        stage="split",
                        details={
                            "splitter": str(_stats.get("splitter") or ""),
                            "sentence_n": int(_stats.get("sentence_n") or 0),
                            "stub_caption_n": int(_stats.get("stub_caption_n") or 0),
                        },
                        ok=True,
                        code="sentence_split_done",
                    )
                except Exception:  # noqa: BLE001
                    pass

            # design/433 — the PDF's own sub/superscripts, word by word, over whatever
            # the model restored.
            if kind == "pdf" and sentences:
                from dataclasses import replace

                from sentence_reading.pdf.drawn_glyphs import (
                    apply_script_forms,
                    script_forms_for_path,
                )

                _forms = await asyncio.to_thread(script_forms_for_path, tmp_path)
                _forms_hit = 0
                _marked: list[str] = []
                for s in sentences:
                    _t, _n = apply_script_forms(s.text, _forms)
                    _marked.append(_t)
                    _forms_hit += _n
                sentences = [
                    replace(s, text=t) if t != s.text else s
                    for s, t in zip(sentences, _marked)
                ]
                if _forms:
                    warnings.append(f"script_forms:{len(_forms)}")
                    warnings.append(f"script_forms_applied:{_forms_hit}")

            # WHY: debone 경로도 apply_glossary가 이미 정규화함 — 폴백·누락 lookalike 한 번 더
            sentences = [
                Sentence(
                    id=s.id,
                    text=repair_dollar_cite_artifacts(
                        normalize_scientific_glyphs(s.text)
                    ),
                    section=s.section,
                    start_char=s.start_char,
                    end_char=s.end_char,
                    text_ko=getattr(s, "text_ko", "") or "",
                    text_ko_stage=getattr(s, "text_ko_stage", "") or "",
                    quality_flags=getattr(s, "quality_flags", ()) or (),
                )
                for s in sentences
            ]
            if doc_role == "supplementary" and references:
                sentences = filter_bibliography_sentences(sentences, references)


            from sentence_reading.title_replay import (
                align_title_sentences,
                docx_core_title,
                docx_paragraph_text,
                docx_styled_title,
                pdf_info_title,
                pdf_styled_title,
                pick_session_title,
                title_class,
            )

            _info = ""
            _styled = ""
            _title_text = text
            try:
                if kind == "pdf":
                    _info = pdf_info_title(tmp_path)
                    _styled = pdf_styled_title(tmp_path)
                elif kind == "docx":
                    _info = docx_core_title(tmp_path)
                    _styled = docx_styled_title(tmp_path)
                    _title_text = docx_paragraph_text(tmp_path) or text
            except Exception:  # noqa: BLE001
                _info, _styled, _title_text = "", "", text
            title, _title_src = pick_session_title(
                info_title=_info,
                filename=filename,
                text=_title_text,
                sentences=sentences,
                title_guess=_title_guess,
                styled_title=_styled,
            )
            # WHY: "absent" used to cover both "no title card at all" and "SI, so
            # alignment never ran", so evidence could not tell them apart.
            _title_card = "skipped_si" if doc_role == "supplementary" else "absent"
            if doc_role != "supplementary":
                sentences, _title_card = align_title_sentences(sentences, title)
            try:
                from sentence_reading.llm import evidence_bus as eb

                eb.emit(
                    "title_pick_done",
                    severity="boundary",
                    job_id=job_id,
                    stage="title",
                    details={
                        "title_source": _title_src,
                        "title_class": title_class(title),
                        "char_n": len(title),
                        "doc_role": str(doc_role or "")[:32],
                        "title_card": _title_card,
                    },
                    ok=True,
                    code="title_pick_done",
                )
            except Exception:  # noqa: BLE001
                pass
            from sentence_reading.document_citation import extract_document_citation

            title_sents = [
                plain_text(s.text)
                for s in sentences
                if s.section == "title" and plain_text(s.text)
            ]
            document_citation = extract_document_citation(
                full_text=text,
                pdf_pages=pdf_pages,
                title=title,
                title_section_sentences=title_sents,
            )
            digests = {}
            _save_payload(
                {
                    **irp.base_payload(
                        job_id=job_id,
                        owner_uid=_owner(),
                        content_hash=str(content_hash or ""),
                        completed="debone",
                    ),
                    "pages": list(pdf_pages or []),
                    "text": text,
                    "warnings": list(warnings),
                    "ingest_quality": ingest_quality or {},
                    "sentences": [irp.sentence_to_dict(s) for s in sentences],
                    "debone_ok": debone_ok,
                    "title": title,
                    "references": references,
                    "document_citation": document_citation,
                }
            )
        else:
            # resumed — still normalize glyphs on EN text
            sentences = [
                Sentence(
                    id=s.id,
                    text=repair_dollar_cite_artifacts(
                        normalize_scientific_glyphs(s.text)
                    ),
                    section=s.section,
                    start_char=s.start_char,
                    end_char=s.end_char,
                    text_ko=s.text_ko or "",
                    text_ko_stage=s.text_ko_stage or "",
                )
                for s in sentences
            ]
            if doc_role != "supplementary":
                from sentence_reading.title_replay import align_title_sentences

                sentences, _ = align_title_sentences(sentences, title)

        # design/321 — price the extraction stage, not just debone.
        # design/355 — outside the `resumed_debone` branch, because it used to sit
        # inside it. A resumed paper therefore emitted no `sentences_ready` handoff at
        # all: its warnings survived in the payload, but the twelve measured values
        # behind them were missing from the evidence stream for that paper. And the
        # report's own failure was `except Exception: pass`, so a paper whose quality
        # could not be measured looked exactly like a paper with nothing to report.
        try:
            from sentence_reading.llm import evidence_bus as eb
            from sentence_reading.llm.debone_quality import (
                coverage_excluding_references,
                drop_caption_text,
                order_warnings,
                practice_text_only,
                practice_token_n,
                quiet_headingless_body,
                source_coverage_warnings,
                source_order_stats,
                text_coverage,
            )

            # A resume starts from already-filtered pages, so there is no copy of the
            # text as it was before extraction. Say so and measure what is here,
            # rather than reporting nothing.
            _has_pre = bool((text_pre_filter or "").strip())
            _refs_text = _azure_refs_text
            _src_cov = 0.0
            _denom_n = 0
            _practice = ""
            _src_text = ""
            _src_tc = 1.0
            _src_missing: list[str] = []
            if _has_pre:
                # design/399 — captions live in the figure viewer.
                _src_text = drop_caption_text(
                    text_pre_filter, [f.caption or "" for f in figures or []]
                )
                # design/330/331 — references are never practice text. Azure knows
                # where they are even when the raw text's columns hide the header.
                _practice = practice_text_only(_src_text)
                _src_cov = coverage_excluding_references(
                    _src_text,
                    sentences,
                    references_text=_refs_text,
                )
                _denom_n = practice_token_n(_src_text, _refs_text)
                _src_tc, _src_missing = text_coverage(_src_text, sentences)
                warnings.extend(
                    source_coverage_warnings(
                        source_coverage=_src_cov,
                        debone_coverage=float(
                            (ingest_quality or {}).get("coverage_ratio") or 0.0
                        ),
                        denom_tokens=_denom_n,
                        source_text_coverage=_src_tc,
                    )
                )
            else:
                warnings.append("source_coverage_unavailable:resume")
            _post_cov = float((ingest_quality or {}).get("coverage_ratio") or 0.0)
            # design/322 — reading order is invisible behind one sentence.
            # design/351 — anchored in the text the sentences were made from. It
            # used to be `text_pre_filter`, which is the raw page order; the
            # sentences come from the reading-order text, so on a two-column paper
            # every place the two orders differ registered as a backward step. That
            # alone reported 44% on a paper whose order is 99% correct.
            _ord = source_order_stats(text_for_sentences, sentences)
            warnings.extend(order_warnings(_ord))
            warnings[:] = quiet_headingless_body(warnings)
            eb.emit_handoff(
                from_stage="extract_text",
                to_stage="sentences_ready",
                job_id=job_id,
                owner_uid=_owner(),
                content_hash=str(content_hash or ""),
                stage="split",
                in_n=len(text_pre_filter or ""),
                out_n=len(text_for_sentences or ""),
                extra={
                    "source_coverage": round(_src_cov, 4),
                    "debone_coverage": round(_post_cov, 4),
                    "sentence_n": len(sentences or []),
                    # design/330 — what the denominator actually was.
                    "practice_chars": len(_practice or ""),
                    # design/399 — the text ruler on the pre-filter copy.
                    "caption_chars_dropped": max(
                        0, len(text_pre_filter or "") - len(_src_text or "")
                    )
                    if _has_pre
                    else 0,
                    "source_text_coverage": round(float(_src_tc), 4),
                    "source_text_missing_n": len(_src_missing),
                    "refs_share": round(
                        1 - len(_practice or "") / max(1, len(text_pre_filter or "")),
                        3,
                    ),
                    # design/331 — the bibliography Azure isolated, and the
                    # token count the ratio was actually divided by.
                    "azure_refs_chars": len(_refs_text or ""),
                    "practice_token_n": _denom_n,
                    "order_anchored_n": int(_ord.get("anchored_n") or 0),
                    "order_backward_n": int(_ord.get("backward_n") or 0),
                    "order_backward_pct": float(_ord.get("backward_pct") or 0.0),
                    # design/355 — which of the two shapes this report is.
                    "resumed": bool(resumed_debone),
                    "pre_filter_available": _has_pre,
                },
            )
        except Exception as exc:  # noqa: BLE001
            # design/355 — a report that cannot run says so. `pass` made an
            # unmeasurable paper indistinguishable from a clean one.
            warnings.append(f"quality_report_failed:{type(exc).__name__}")

        if doc_role != "supplementary" and not document_citation:
            from sentence_reading.document_citation import extract_document_citation

            title_sents = [
                plain_text(s.text)
                for s in sentences
                if s.section == "title" and plain_text(s.text)
            ]
            document_citation = extract_document_citation(
                full_text=text,
                pdf_pages=pdf_pages,
                title=title,
                title_section_sentences=title_sents,
            )

        if doc_role == "supplementary":
            sentences = [
                Sentence(
                    id=s.id,
                    text=s.text,
                    section="supplementary",
                    start_char=s.start_char,
                    end_char=s.end_char,
                    text_ko=s.text_ko or "",
                    text_ko_stage=s.text_ko_stage or "",
                )
                for s in sentences
            ]

        _headings: list = []
        if doc_role != "supplementary" and _heading_marks:
            try:
                from sentence_reading.paper_headings import heading_anchors

                _headings = heading_anchors(sentences, _heading_marks, title=title)
                warnings.append(f"headings:{sum(1 for h in _headings if h['text'])}")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"headings_failed:{type(exc).__name__}")

        if _equation_boxes and sentences:
            try:
                sentences, _eq_census = await asyncio.to_thread(
                    attach_equations, tmp_path, sentences, _equation_boxes
                )
                warnings.append(
                    f"equations:{_eq_census['placed']}/{_eq_census['found']}"
                )
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"equations_failed:{type(exc).__name__}")

        # WHY: design/45 — 번역 전에 영어 세션을 먼저 열어 읽기 시작
        session = PaperSession(
            title=title,
            figures=figures,
            sentences=sentences,
            translate_digests=digests,
            references=references,
            document_citation=document_citation if doc_role != "supplementary" else {},
            speak_terms=_speak_terms,
            headings=_headings,
        )
        session_id = _remember_session(session)

        def _pack(*, pending: bool) -> dict:
            # design/257 — never embed figure PNGs in job.result (poll 500 root).
            d = session.to_public_dict(include_images=False)
            d["ok"] = True
            d["session_id"] = session_id
            d["debone"] = debone_ok
            d["warnings"] = list(dict.fromkeys(warnings))
            d["ingest_quality"] = ingest_quality or {}
            d["from_cache"] = False
            d["source"] = kind
            d["translate_pending"] = pending
            if content_hash:
                d["content_hash"] = content_hash
            d["doc_role"] = doc_role
            return d

        # design/132 — last cancel gate before marking ready / library publish.
        _ensure_ingest_not_cancelled(job_id)
        # design/99 — read opt-in before early save so ingest_status is honest (168c).
        job_meta = _JOBS.get(job_id) or {}
        want_translate = bool(job_meta.get("want_translate", True))
        # design/194 — paper local SoT: finish ingest without Gemini KO/shadowing.
        defer_enrich = _enrich_after_handoff_enabled()
        translate_deferred = False
        _job_set(
            job_id,
            percent=88,
            stage="ready",
            message=(
                "읽기 시작"
                if (not want_translate or defer_enrich)
                else "읽기 시작 · 번역 준비"
            ),
        )
        early = _pack(pending=True)
        # design/337 — captured beside the extract; see the note at the capture.
        layout_artifacts = _layout_artifacts_early if kind == "pdf" else None
        # design/168c — partial while translate pending; ok when opted out or deferred.
        early_status = (
            "partial" if (want_translate and not defer_enrich) else "ok"
        )
        forced_cid = _ingest_force_cache_id(job_id)
        from sentence_reading.pdf.doc_kind import detect_doc_kind, paper_sign_count

        doc_kind = detect_doc_kind(text)
        try:
            from sentence_reading.llm import evidence_bus as eb

            if eb.evidence_bus_enabled():
                eb.record(
                    "doc_kind_detect",
                    severity="lifecycle",
                    stage="save",
                    job_id=job_id,
                    content_hash=str(content_hash or ""),
                    ok=True,
                    details={
                        "kind": doc_kind,
                        "doc_role": str(doc_role or ""),
                        "paper_signs": paper_sign_count(text),
                        "text_len": len(text or ""),
                    },
                )
        except Exception:
            pass
        cache_entry = await asyncio.to_thread(
            save_paper_session,
            session,
            debone=debone_ok,
            warnings=list(dict.fromkeys(warnings)),
            ingest_quality=ingest_quality,
            source=kind,
            doc_role=doc_role,
            source_path=tmp_path,
            content_hash=content_hash,
            layout_artifacts=layout_artifacts,
            ingest_status=early_status,
            force_cache_id=forced_cid or None,
            analyzed_build=app.version,
            analysis_fingerprint=analysis_fingerprint(),
            doc_kind=doc_kind,
            source_name=filename,
        )
        # design/174 — auth+GCS Live: index miss must not look like library success.
        if (
            isinstance(cache_entry, dict)
            and cache_entry.get("_gcs_listed") is False
        ):
            warnings.append("cache_gcs_upload_failed")
            cache_entry = None
        if (
            cache_entry is None
            and debone_ok
            and "cache_gcs_upload_failed" not in warnings
        ):
            warnings.append("cache_skip_short_title")
        early_cache_id = str((cache_entry or {}).get("id") or "")
        if cache_entry:
            early["cache_id"] = cache_entry.get("id")
            early["cached"] = True
            early["has_source"] = bool(cache_entry.get("has_source"))
            _save_payload(
                {
                    **irp.base_payload(
                        job_id=job_id,
                        owner_uid=_owner(),
                        content_hash=str(content_hash or ""),
                        completed="ready",
                    ),
                    "pages": list(pdf_pages or []),
                    "text": text,
                    "warnings": list(warnings),
                    "sentences": [irp.sentence_to_dict(s) for s in session.sentences],
                    "debone_ok": debone_ok,
                    "title": title,
                    "references": references,
                    "document_citation": document_citation,
                    "translate_digests": dict(session.translate_digests or {}),
                    "cache_id": str(cache_entry.get("id") or ""),
                }
            )
        _job_publish_partial(
            job_id,
            early,
            message=(
                "읽기 가능"
                if (not want_translate or defer_enrich)
                else "읽기 가능 · 번역 중"
            ),
        )

        # design/99 — skip Gemini KO when client opted out (mobile Settings).
        if skip_translate and want_translate:
            # design/112 — payload already carried KO; do not re-bill Gemini.
            floor = ij.stage_percent_floor("translate")
            _job_set(
                job_id,
                percent=max(
                    floor, int((_JOBS.get(job_id) or {}).get("percent") or floor)
                ),
                stage="translate",
                message="번역 이어받음",
            )
            packed = _pack(pending=False)
            if cache_entry:
                packed["cache_id"] = cache_entry.get("id")
                packed["cached"] = True
                packed["has_source"] = bool(cache_entry.get("has_source"))
            _job_publish_partial(job_id, packed, message="번역 이어받음")
        elif want_translate and defer_enrich:
            # design/194 — device handoff owns KO backfill; do not bill ingest Gemini.
            translate_deferred = True
            warnings.append("translate_deferred_post_handoff")
            early_cid = str((cache_entry or {}).get("id") or "")
            job_trace = _job_trace_id(job_id)
            try:
                from sentence_reading.llm import evidence_bus as eb
                from sentence_reading.llm.env import translate_backend

                eb.emit(
                    "translate_phase_enter",
                    severity="boundary",
                    trace_id=job_trace,
                    job_id=job_id,
                    cache_id=early_cid,
                    owner_uid=_owner(),
                    content_hash=str(content_hash or ""),
                    stage="translate",
                    percent=90,
                    details={
                        "want_translate": True,
                        "deferred_post_handoff": 1,
                        "sentence_n": len(session.sentences or []),
                        "figure_n": len(session.figures or []),
                        "backend": str(translate_backend() or "gemini")[:64],
                    },
                    ok=True,
                    code="deferred_post_handoff",
                )
                eb.emit(
                    "translate_phase_exit",
                    severity="boundary",
                    trace_id=job_trace,
                    job_id=job_id,
                    cache_id=early_cid,
                    owner_uid=_owner(),
                    content_hash=str(content_hash or ""),
                    stage="translate",
                    percent=90,
                    details={"deferred_post_handoff": 1},
                    ok=True,
                    code="deferred_post_handoff",
                )
            except Exception:  # noqa: BLE001
                pass
            packed = _pack(pending=True)
            if cache_entry:
                packed["cache_id"] = cache_entry.get("id")
                packed["cached"] = True
                packed["has_source"] = bool(cache_entry.get("has_source"))
            _job_publish_partial(
                job_id, packed, message="논문 준비 완료 · 번역은 기기에서"
            )
        elif want_translate and gemini_available():
            _job_set(
                job_id,
                percent=90,
                stage="translate",
                message="섹션 번역·요지 정리 중",
            )
            from dataclasses import replace as dc_replace

            from sentence_reading.llm import evidence_bus as eb
            from sentence_reading.llm.env import translate_backend
            from sentence_reading.llm.translate_section import (
                enrich_session_translations,
                ko_counts,
                should_sample_translate_item,
            )

            early_cid = str((cache_entry or {}).get("id") or "")
            job_trace = _job_trace_id(job_id)
            try:
                eb.emit(
                    "translate_phase_enter",
                    severity="boundary",
                    trace_id=job_trace,
                    job_id=job_id,
                    cache_id=early_cid,
                    owner_uid=_owner(),
                    content_hash=str(content_hash or ""),
                    stage="translate",
                    percent=90,
                    details={
                        "want_translate": True,
                        "sentence_n": len(session.sentences or []),
                        "figure_n": len(session.figures or []),
                        "backend": str(translate_backend() or "gemini")[:64],
                    },
                    ok=True,
                    code="translate_phase_enter",
                )
            except Exception:  # noqa: BLE001
                pass

            def _tr_progress(message: str, fraction: float = 0.0) -> None:
                lo, hi = 90, 97
                pct = int(lo + (hi - lo) * max(0.0, min(1.0, fraction)))
                _job_set(job_id, percent=pct, stage="translate", message=message)

            from sentence_reading.llm.progressive_writer import ProgressiveWriter

            def _writer_publish() -> None:
                packed = _pack(pending=True)
                if cache_entry:
                    packed["cache_id"] = cache_entry.get("id")
                    packed["cached"] = True
                    packed["has_source"] = bool(cache_entry.get("has_source"))
                _job_publish_partial(job_id, packed)

            def _writer_durable() -> None:
                _save_payload(
                    {
                        **irp.base_payload(
                            job_id=job_id,
                            owner_uid=_owner(),
                            content_hash=str(content_hash or ""),
                            completed="translate",
                        ),
                        "pages": list(pdf_pages or []),
                        "text": text,
                        "warnings": list(warnings),
                        "sentences": [
                            irp.sentence_to_dict(s) for s in session.sentences
                        ],
                        "debone_ok": debone_ok,
                        "title": title,
                        "references": references,
                        "document_citation": document_citation,
                        "translate_digests": dict(session.translate_digests or {}),
                        "cache_id": str((cache_entry or {}).get("id") or ""),
                    }
                )
                # design/169k K2 / 169i I4 — progressive KO patch gen for causal join.
                j = _JOBS.get(job_id)
                if j is not None:
                    patch_seq = int(j.get("_translate_patch_seq") or 0) + 1
                    j["_translate_patch_seq"] = patch_seq
                else:
                    patch_seq = 1
                try:
                    from sentence_reading.llm.artifact_ids import emit_artifact_derive
                    from sentence_reading.llm.translate_section import _emit_checkpoint

                    _emit_checkpoint(
                        "patch_gen",
                        job_id=job_id,
                        cache_id=early_cid,
                        owner_uid=_owner(),
                        trace_id=job_trace,
                        index=patch_seq,
                    )
                    emit_artifact_derive(
                        activity="session_patch_ko",
                        child_id=f"patch_{job_id}_{patch_seq}",
                        parent_ids=[f"job_{job_id}"],
                        gen=patch_seq,
                        cache_id=early_cid,
                        job_id=job_id,
                        owner_uid=_owner(),
                        trace_id=job_trace,
                    )
                except Exception:  # noqa: BLE001
                    pass

            prog_writer = ProgressiveWriter(
                publish_fn=_writer_publish,
                durable_fn=_writer_durable,
                job_id=job_id,
                cache_id=early_cid,
                owner_uid=_owner(),
                trace_id=job_trace,
            )
            prog_writer.start()

            def _on_item(kind: str, index: int, ko: str, stage: str) -> None:
                # design/169k K3 — stop hot path after terminal fail (zombie worker).
                j_abort = _JOBS.get(job_id)
                if j_abort and j_abort.get("done") and j_abort.get("error"):
                    raise IngestCancelled()
                # design/169j — hot: memory + light evidence; cold via ProgressiveWriter.
                if kind == "sentence" and 0 <= index < len(session.sentences):
                    s = session.sentences[index]
                    session.sentences[index] = dc_replace(
                        s, text_ko=ko, text_ko_stage=stage
                    )
                elif kind == "figure" and 0 <= index < len(session.figures):
                    f = session.figures[index]
                    session.figures[index] = dc_replace(
                        f, caption_ko=ko, caption_ko_stage=stage
                    )
                if should_sample_translate_item(index, stage):
                    try:
                        ko_s, ko_f = ko_counts(session.sentences, session.figures)
                        item_kind = (
                            "sentence" if kind == "sentence" else "figure"
                        )
                        st = str(stage or "unknown").strip().lower()[:64] or "unknown"
                        if not re.match(r"^[a-z][a-z0-9_]{0,63}$", st):
                            st = "unknown"
                        eb.emit(
                            "translate_item_done",
                            severity="sample",
                            trace_id=job_trace,
                            job_id=job_id,
                            cache_id=early_cid,
                            owner_uid=_owner(),
                            content_hash=str(content_hash or ""),
                            stage="translate",
                            percent=int(
                                (_JOBS.get(job_id) or {}).get("percent") or 90
                            ),
                            details={
                                "item_kind": item_kind,
                                "index": int(index),
                                "stage": st,
                                "ko_len": len(ko or ""),
                                "ko_sentence_n": int(ko_s),
                                "ko_figure_n": int(ko_f),
                            },
                            ok=True,
                            code="translate_item_done",
                        )
                    except Exception:  # noqa: BLE001
                        pass
                if index % 5 == 0:
                    j = _JOBS.get(job_id)
                    if j is not None:
                        from sentence_reading.llm.ingest_stall import note_job_progress

                        note_job_progress(
                            j,
                            message=f"번역 중 · {index + 1}번째",
                        )
                want_durable = index > 0 and index % 8 == 0
                prog_writer.enqueue_publish(want_durable=want_durable)

            translate_ok = True
            tr_warn: list = []
            from sentence_reading.llm.env import harmonize_residual_enabled

            residual_on = bool(harmonize_residual_enabled())
            try:
                new_s, new_f, digests, tr_warn = await asyncio.to_thread(
                    enrich_session_translations,
                    list(session.sentences),
                    list(session.figures),
                    on_progress=_tr_progress,
                    on_item=_on_item,
                    job_id=job_id,
                    cache_id=early_cid,
                    owner_uid=_owner(),
                    trace_id=job_trace,
                    run_harmonize=not residual_on,
                )
                warnings.extend(tr_warn)
                session.sentences = new_s
                session.figures = new_f
                session.translate_digests = digests
            except IngestCancelled:
                raise
            except Exception as exc:  # noqa: BLE001
                translate_ok = False
                warnings.append(f"translate_failed:{str(exc)[:80]}")
            finally:
                # design/169j — phase exit flush (publish + durable) off critical path
                try:
                    await asyncio.to_thread(prog_writer.flush)
                except Exception:  # noqa: BLE001
                    pass
            try:
                ko_s, ko_f = ko_counts(session.sentences, session.figures)
                eb.emit(
                    "translate_phase_exit",
                    severity="error" if not translate_ok else "boundary",
                    trace_id=job_trace,
                    job_id=job_id,
                    cache_id=early_cid,
                    owner_uid=_owner(),
                    content_hash=str(content_hash or ""),
                    stage="translate",
                    details={
                        "ok": bool(translate_ok),
                        "ko_sentence_n": int(ko_s),
                        "ko_figure_n": int(ko_f),
                        "warn_n": len(tr_warn) if translate_ok else 1,
                    },
                    ok=translate_ok,
                    code="translate_phase_exit",
                )
                # design/169g phase 4 — translate done → durable KO save
                if translate_ok:
                    eb.emit_handoff(
                        from_stage="translate_phase_exit",
                        to_stage="translate_save_ko",
                        trace_id=job_trace,
                        job_id=job_id,
                        cache_id=early_cid,
                        owner_uid=_owner(),
                        content_hash=str(content_hash or ""),
                        stage="translate",
                        in_n=int(ko_s),
                        out_n=int(ko_f),
                    )
            except Exception:  # noqa: BLE001
                pass
        elif want_translate:
            warnings.append("translate_skipped_no_gemini")
        else:
            warnings.append("translate_skipped_opt_out")

        # design/169g phase 5 — always resolve job trace for save-path emits
        job_trace = _job_trace_id(job_id)

        if want_translate:
            _job_set(
                job_id,
                percent=98,
                stage="save",
                message="저장 중" if translate_deferred else "번역 저장 중",
            )
            cache_entry = await asyncio.to_thread(
                save_paper_session,
                session,
                debone=debone_ok,
                warnings=list(dict.fromkeys(warnings)),
                ingest_quality=ingest_quality,
                source=kind,
                doc_role=doc_role,
                source_path=tmp_path,
                content_hash=content_hash,
                layout_artifacts=layout_artifacts if kind == "pdf" else None,
                ingest_status="ok",
                force_cache_id=forced_cid or None,
                analyzed_build=app.version,
                analysis_fingerprint=analysis_fingerprint(),
                doc_kind=doc_kind,
                source_name=filename,
            )
            # design/174 — durable library = personal GCS index listed.
            if (
                isinstance(cache_entry, dict)
                and cache_entry.get("_gcs_listed") is False
            ):
                warnings.append("cache_gcs_upload_failed")
                cache_entry = None
            if (
                cache_entry is None
                and debone_ok
                and "cache_skip_short_title" not in warnings
                and "cache_gcs_upload_failed" not in warnings
            ):
                warnings.append("cache_skip_short_title")
            try:
                from sentence_reading.llm import evidence_bus as eb
                from sentence_reading.llm.translate_section import ko_counts

                ko_s, ko_f = ko_counts(session.sentences, session.figures)
                save_cid = str((cache_entry or {}).get("id") or early_cache_id or "")
                eb.emit(
                    "translate_save_ko",
                    severity="boundary",
                    trace_id=job_trace,
                    job_id=job_id,
                    cache_id=save_cid,
                    owner_uid=_owner(),
                    content_hash=str(content_hash or ""),
                    stage="save",
                    percent=98,
                    details={
                        "ko_sentence_n": int(ko_s),
                        "ko_figure_n": int(ko_f),
                    },
                    ok=cache_entry is not None,
                    code="translate_save_ko",
                )
                # design/169g phase 4 — save → openable reading_ready
                if cache_entry is not None:
                    eb.emit_handoff(
                        from_stage="translate_save_ko",
                        to_stage="reading_ready",
                        trace_id=job_trace,
                        job_id=job_id,
                        cache_id=save_cid,
                        owner_uid=_owner(),
                        content_hash=str(content_hash or ""),
                        stage="save",
                        in_n=int(ko_s),
                        out_n=int(ko_f),
                    )
            except Exception:  # noqa: BLE001
                pass

        data = _pack(pending=bool(translate_deferred))
        if cache_entry:
            data["cache_id"] = cache_entry.get("id")
            data["cached"] = True
            data["has_source"] = bool(cache_entry.get("has_source"))
        else:
            # design/108 — fail-closed: never terminal-success without durable cache_id.
            # WHY: client mapped bare message「완료」→「보관 저장 실패: 완료」(모순·고착).
            # EDGE: keep ingest upload blob (do not call _finish_job) so reclaim/retry can run.
            if "cache_skip_short_title" in warnings or not session.sentences:
                reason = (
                    "논문 제목이 너무 짧거나 문장이 없어 보관함에 넣지 못했습니다. "
                    "제목이 분명한 PDF인지 확인해 주세요."
                )
            elif "cache_gcs_upload_failed" in warnings:
                reason = (
                    "처리는 끝났지만 클라우드 보관함 동기화에 실패했습니다. "
                    "잠시 후 다시 시도해 주세요."
                )
            else:
                reason = (
                    "처리는 끝났지만 보관함 저장에 실패했습니다. "
                    "잠시 후 다시 시도해 주세요."
                )
            # design/168c — if early partial save exists, mark index error.
            err_cid = early_cache_id or ""
            if err_cid:
                try:
                    patch_index_entry(err_cid, ingest_status="error")
                except Exception:  # noqa: BLE001
                    pass
            job_err = _JOBS.get(job_id)
            if job_err is not None:
                job_err["done"] = True
                job_err["error"] = reason
                job_err["percent"] = int(job_err.get("percent") or 98)
                job_err["stage"] = "error"
                job_err["message"] = reason
                job_err["result"] = None
                ij.stamp_ingest_phase(job_err)
                _persist_job(job_id, job_err, force=True)
            return

        # design/80 — shadowing chunk plans (per-uid) when client opted in.
        want_chunks = bool(job_meta.get("want_shadowing_chunks"))
        cache_id = (cache_entry or {}).get("id") if cache_entry else None
        owner = str(job_meta.get("owner_uid") or "")
        if want_chunks and cache_id and owner:
            from sentence_reading.llm.shadowing_practice import (
                shadowing_practice_enabled,
            )
            from sentence_reading.llm import shadowing_chunks as sc

            if defer_enrich:
                data["shadowing_chunks"] = {
                    "status": "skipped",
                    "error": "deferred_post_handoff",
                    "sentence_count": 0,
                }
                warnings.append("shadowing_deferred_post_handoff")
                from sentence_reading.llm import evidence_bus as eb

                eb.emit(
                    "shadowing_ingest_stage",
                    job_id=job_id,
                    cache_id=str(cache_id),
                    owner_uid=owner,
                    ok=True,
                    code="deferred_post_handoff",
                    details={
                        "plan_status": "skipped",
                        "warning": "deferred_post_handoff",
                        "sentence_n": 0,
                    },
                )
            elif shadowing_practice_enabled() and gemini_available():
                _job_set(
                    job_id,
                    percent=99,
                    stage="shadowing_chunks",
                    message="쉐도잉 연습 구간 준비 중",
                )
                try:
                    # design/174 — owner already bound in _run_ingest_job; do not reset_gcs_uid.
                    rows = []
                    for i, s in enumerate(session.sentences):
                        sid = getattr(s, "id", None) or str(i)
                        text = getattr(s, "text", None) or getattr(s, "text_en", None) or ""
                        rows.append({"id": str(sid), "text": str(text)})
                    plan = await asyncio.to_thread(
                        sc.build_chunk_plan,
                        uid=owner,
                        cache_id=str(cache_id),
                        sentences=rows,
                    )
                    data["shadowing_chunks"] = {
                        "status": plan.get("status"),
                        "error": plan.get("error"),
                        "sentence_count": len(plan.get("sentences") or {}),
                        "progress": plan.get("progress"),
                    }
                    # design/169p — ingest stage snapshot.
                    from sentence_reading.llm import evidence_bus as eb

                    warn = ""
                    if plan.get("status") == "pending":
                        warnings.append("shadowing_chunks_pending")
                        warn = "shadowing_chunks_pending"
                    elif plan.get("status") != "ok":
                        warn = (
                            "shadowing_chunks_failed:"
                            + str(plan.get("error") or "error")[:80]
                        )
                        warnings.append(warn)
                    eb.emit(
                        "shadowing_ingest_stage",
                        job_id=job_id,
                        cache_id=str(cache_id),
                        owner_uid=owner,
                        ok=plan.get("status") == "ok",
                        details={
                            "plan_status": str(plan.get("status") or ""),
                            "warning": warn,
                            "sentence_n": len(plan.get("sentences") or {}),
                        },
                    )
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"shadowing_chunks_failed:{str(exc)[:80]}")
                    data["shadowing_chunks"] = {
                        "status": "error",
                        "error": "build_failed",
                        "sentence_count": 0,
                    }
                    from sentence_reading.llm import evidence_bus as eb

                    eb.emit(
                        "shadowing_ingest_stage",
                        job_id=job_id,
                        cache_id=str(cache_id),
                        owner_uid=owner,
                        ok=False,
                        code="build_failed",
                        details={
                            "plan_status": "error",
                            "warning": f"shadowing_chunks_failed:{type(exc).__name__}",
                            "sentence_n": 0,
                        },
                    )
            elif want_chunks and not shadowing_practice_enabled():
                data["shadowing_chunks"] = {
                    "status": "skipped",
                    "error": "shadowing_disabled",
                    "sentence_count": 0,
                }
                from sentence_reading.llm import evidence_bus as eb

                eb.emit(
                    "shadowing_ingest_stage",
                    job_id=job_id,
                    cache_id=str(cache_id),
                    owner_uid=owner,
                    ok=False,
                    code="shadowing_disabled",
                    details={
                        "plan_status": "skipped",
                        "warning": "shadowing_disabled",
                        "sentence_n": 0,
                    },
                )
            elif want_chunks and not gemini_available():
                data["shadowing_chunks"] = {
                    "status": "error",
                    "error": "gemini_unavailable",
                    "sentence_count": 0,
                }
                warnings.append("shadowing_chunks_failed:gemini_unavailable")
                from sentence_reading.llm import evidence_bus as eb

                eb.emit(
                    "shadowing_ingest_stage",
                    job_id=job_id,
                    cache_id=str(cache_id),
                    owner_uid=owner,
                    ok=False,
                    code="gemini_unavailable",
                    details={
                        "plan_status": "error",
                        "warning": "shadowing_chunks_failed:gemini_unavailable",
                        "sentence_n": 0,
                    },
                )

        if warnings:
            data["warnings"] = list(dict.fromkeys(list(data.get("warnings") or []) + warnings))

        # design/169o — arm post-ingest harmonize residual (draft KO already durable).
        from sentence_reading.llm.env import harmonize_residual_enabled
        from sentence_reading.llm import harmonize_residual as hr
        from sentence_reading.llm.translate_section import count_harmonize_targets

        harm_total = 0
        if (
            harmonize_residual_enabled()
            and want_translate
            and cache_entry
            and session.translate_digests
        ):
            harm_total = count_harmonize_targets(
                session.sentences,
                session.figures,
                session.translate_digests,
            )
        want_residual = bool(cache_entry) and harm_total > 0
        data["harmonize_pending"] = want_residual
        data["harmonize_total"] = int(harm_total) if want_residual else 0
        data["harmonize_done"] = 0
        data["harmonize_failed"] = 0
        data["harmonize_attempt_n"] = 1 if want_residual else 0
        if want_residual:
            try:
                hr.patch_harmonize_index(
                    str(cache_entry.get("id") or ""),
                    pending=True,
                    total=harm_total,
                    done=0,
                    failed=0,
                    attempt_n=1,
                )
            except Exception:  # noqa: BLE001
                pass

        if cache_entry and owner and cache_id:
            from sentence_reading.llm import upload_audit_log as ual

            await asyncio.to_thread(
                ual.record_upload,
                uid=owner,
                cache_id=str(cache_id),
                filename=str(job_meta.get("filename") or ""),
                job_id=job_id,
            )

        finish_message = "완료 · 제목으로 보관됨" if cache_entry else "완료"
        if pdf_extract.AZURE_LAYOUT_FAILED_WARNING in warnings:
            finish_message = pdf_extract.AZURE_LAYOUT_FAILED_USER_MESSAGE
        _finish_job(
            job_id,
            data,
            message=finish_message,
        )
        if want_residual and cache_entry:
            _spawn_harmonize_residual(
                str(cache_entry.get("id") or ""),
                job_id=job_id,
                owner_uid=str(owner or ""),
                content_hash=str(content_hash or ""),
                attempt_n=1,
            )
    except IngestCancelled:
        # design/132 — discard silently; no error row, no library entry.
        job = _JOBS.get(job_id)
        owner = str((job or {}).get("owner_uid") or "").strip()
        fn = str((job or {}).get("filename") or "")
        if owner:
            _wipe_ingest_artifacts(job_id, owner_uid=owner, filename=fn)
        else:
            _JOBS.pop(job_id, None)
    except Exception as exc:  # noqa: BLE001
        job = _JOBS.get(job_id)
        if job is not None and not job.get("_discarded"):
            job["done"] = True
            # WHY: user-facing only — no stack / paths / tokens.
            raw = str(exc).strip()
            job["error"] = raw or "처리 중 오류가 발생했습니다. 다시 시도해 주세요."
            job["percent"] = job.get("percent", 0)
            job["stage"] = "error"
            job["message"] = job["error"]
            # WHY: durable error so mobile reattach does not spin on stale queued.
            # EDGE: keep ingest_payload for reclaim mid-stage skip (not a success).
            _persist_job(job_id, job, force=True)
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        # 오래된 job 정리 (GCS copy remains for reattach until TTL/overwrite)
        while len(_JOBS) > 12:
            oldest = next(iter(_JOBS))
            if oldest == job_id:
                break
            del _JOBS[oldest]


def _begin_ingest_from_bytes(
    raw: bytes,
    filename: str,
    kind: str,
    *,
    owner_uid: str,
    want_shadowing_chunks: bool = False,
    want_translate: bool = True,
    queue: bool = False,
) -> dict:
    """Shared start path for multipart + chunked-complete (design/72)."""
    from sentence_reading.llm import ingest_jobs_gcs as ij
    from sentence_reading.llm import ingest_queue as iq
    from sentence_reading.llm import ops_events as oev

    suffix = ".pdf" if kind == "pdf" else ".docx"
    job_id = f"job_{uuid.uuid4().hex[:12]}"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(raw)
        tmp_path = Path(tmp.name)

    content_hash = hashlib.sha256(raw).hexdigest()
    safe_name = ij.safe_filename(filename)
    trace_id = oev.new_trace_id()
    _JOBS[job_id] = {
        "percent": 1,
        "stage": "queued",
        "message": "시작해요",
        "done": False,
        "error": None,
        "result": None,
        "owner_uid": owner_uid,
        "content_hash": content_hash,
        "filename": safe_name,
        "trace_id": trace_id,
        # design/80 — client opt-in only; server kill checked again at build time.
        "want_shadowing_chunks": bool(want_shadowing_chunks),
        # design/99 — default True (web); mobile sends translate=0 to skip.
        "want_translate": bool(want_translate),
    }
    use_queue = bool(
        queue
        and owner_uid
        and iq.server_queue_enabled()
        and ij.ingest_jobs_gcs_enabled()
    )
    if use_queue:
        _JOBS[job_id].update(
            {
                "stage": "waiting",
                "message": iq.WAITING_MESSAGE,
                "queue_waiting": True,
                "queue_member": True,
            }
        )
    # WHY (design/71): durable job + source blob so poll/reattach survives instance hop.
    blob_ok = False
    if owner_uid:
        try:
            blob_ok = bool(
                ij.save_ingest_upload(
                    job_id, raw, owner_uid=owner_uid, suffix=suffix
                )
            )
        except Exception:  # noqa: BLE001
            pass
        _persist_job(job_id, _JOBS[job_id], force=True)
    queue_pos = -1
    if use_queue and blob_ok:
        queue_pos = iq.append_job(
            owner_uid, job_id, filename=safe_name, content_hash=content_hash
        )
    if use_queue and queue_pos < 0:
        # EDGE: no blob or queue file → start now, as before the queue existed.
        _JOBS[job_id].update(
            {
                "stage": "queued",
                "message": "시작해요",
                "queue_waiting": False,
                "queue_member": False,
            }
        )
        _persist_job(job_id, _JOBS[job_id], force=True)
        use_queue = False
    oev.emit(
        "ingest_started",
        trace_id=trace_id,
        job_id=job_id,
        owner_uid=owner_uid,
        content_hash=content_hash,
        stage="queued",
        percent=1,
        details={"filename_len": len(safe_name), "bytes": len(raw)},
    )
    # design/169g phase 4 — upload bytes accepted → ingest worker started
    try:
        from sentence_reading.llm import evidence_bus as eb

        eb.emit_handoff(
            from_stage="client_upload",
            to_stage="ingest_started",
            trace_id=trace_id,
            job_id=job_id,
            owner_uid=owner_uid,
            content_hash=content_hash,
            stage="queued",
            in_n=len(raw),
        )
    except Exception:  # noqa: BLE001
        pass
    owner_uid = str(_JOBS[job_id].get("owner_uid") or "")
    if use_queue:
        try:
            Path(tmp_path).unlink(missing_ok=True)
        except OSError:
            pass
        try:
            from sentence_reading.llm import evidence_bus as eb

            eb.emit(
                "ingest_queue_enqueue",
                trace_id=trace_id,
                job_id=job_id,
                owner_uid=owner_uid,
                content_hash=content_hash,
                stage="waiting",
                ok=True,
                details={"queue_position": queue_pos, "bytes": len(raw)},
            )
        except Exception:  # noqa: BLE001
            pass
        _kick_ingest_queue(owner_uid, why="enqueue")
        return {
            "ok": True,
            "job_id": job_id,
            "percent": 1,
            "message": iq.WAITING_MESSAGE,
            "content_hash": content_hash,
            "trace_id": trace_id,
            "queued": True,
            "queue_position": queue_pos,
        }
    # design/307 — check leftover server objects, then start analysis anyway.
    try:
        from sentence_reading.llm.papers_gcs import sweep_index_absent_paper_prefixes

        sweep_index_absent_paper_prefixes()
    except Exception:  # noqa: BLE001
        pass
    _spawn_ingest_worker(
        job_id,
        tmp_path,
        safe_name,
        kind,
        owner_uid=owner_uid,
        content_hash=content_hash,
    )
    return {
        "ok": True,
        "job_id": job_id,
        "percent": 1,
        "message": "업로드 완료, 읽기 시작",
        "content_hash": content_hash,
        "trace_id": trace_id,
    }



@app.get("/api/shadowing/chunks/{cache_id}")
def shadowing_chunks_get(request: Request, cache_id: str) -> JSONResponse:
    """design/80 — load per-uid chunk plan (no cross-user)."""
    from sentence_reading.llm import shadowing_chunks as sc
    from sentence_reading.llm.shadowing_practice import shadowing_practice_enabled

    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    if not shadowing_practice_enabled():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "shadowing_disabled",
                "message": "쉐도잉 연습이 서버에서 꺼져 있습니다.",
            },
        )
    user = _request_user(request)
    if user is None:
        return JSONResponse(
            status_code=401,
            content={"ok": False, "error": "auth_required", "message": "로그인이 필요합니다."},
        )
    cid = sc.safe_cache_id(cache_id)
    if not cid:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "invalid_cache_id", "message": "논문 id가 올바르지 않습니다."},
        )
    try:
        set_gcs_uid(user.uid)
        plan = sc.load_chunk_plan(uid=user.uid, cache_id=cid)
    finally:
        reset_gcs_uid()
    # design/169p — GET snapshot (no plan text).
    from sentence_reading.llm import evidence_bus as eb

    sents = plan.get("sentences") if isinstance(plan, dict) else None
    prog = plan.get("progress") if isinstance(plan, dict) else None
    eb.emit(
        "shadowing_chunks_get",
        cache_id=cid,
        owner_uid=user.uid,
        route="shadowing/chunks",
        ok=True,
        details={
            "plan_status": str((plan or {}).get("status") or ""),
            "sentence_n": len(sents) if isinstance(sents, dict) else 0,
            "progress_done": int((prog or {}).get("done") or 0)
            if isinstance(prog, dict)
            else 0,
            "progress_total": int((prog or {}).get("total") or 0)
            if isinstance(prog, dict)
            else 0,
            "error": str((plan or {}).get("error") or "")[:80],
        },
    )
    return JSONResponse({"ok": True, "plan": plan})


@app.post("/api/shadowing/chunks/{cache_id}/build")
async def shadowing_chunks_build(
    request: Request, cache_id: str, payload: dict = Body(default_factory=dict)
) -> JSONResponse:
    """design/80 — backfill / retry. Requires client practice_enabled true."""
    import time

    from sentence_reading.llm import evidence_bus as eb
    from sentence_reading.llm import shadowing_chunks as sc
    from sentence_reading.llm.shadowing_practice import shadowing_practice_enabled

    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    if not shadowing_practice_enabled():
        eb.emit(
            "shadowing_chunks_build_done",
            cache_id=str(cache_id or "")[:32],
            ok=False,
            code="shadowing_disabled",
            route="shadowing/chunks/build",
            details={"error": "shadowing_disabled", "plan_status": ""},
        )
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "shadowing_disabled",
                "message": "쉐도잉 연습이 서버에서 꺼져 있습니다.",
            },
        )
    user = _request_user(request)
    if user is None:
        return JSONResponse(
            status_code=401,
            content={"ok": False, "error": "auth_required", "message": "로그인이 필요합니다."},
        )
    # WHY: mirror translate-on gate — client setting must be on; no silent build.
    if not isinstance(payload, dict) or not payload.get("practice_enabled"):
        eb.emit(
            "shadowing_chunks_build_done",
            cache_id=str(cache_id or "")[:32],
            owner_uid=user.uid,
            ok=False,
            code="practice_off",
            route="shadowing/chunks/build",
            details={"error": "practice_off", "plan_status": ""},
        )
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "practice_off",
                "message": "설정에서 쉐도잉 연습을 켠 뒤 다시 시도해 주세요.",
            },
        )
    cid = sc.safe_cache_id(cache_id)
    if not cid:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "invalid_cache_id", "message": "논문 id가 올바르지 않습니다."},
        )
    if not gemini_available():
        eb.emit(
            "shadowing_chunks_build_done",
            cache_id=cid,
            owner_uid=user.uid,
            ok=False,
            code="gemini_unavailable",
            route="shadowing/chunks/build",
            details={"error": "gemini_unavailable", "plan_status": ""},
        )
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "gemini_unavailable",
                "message": "연습 구간을 만들 수 없습니다. 잠시 후 다시 시도해 주세요.",
            },
        )
    rows = payload.get("sentences") if isinstance(payload.get("sentences"), list) else None
    prior = payload.get("prior") if isinstance(payload.get("prior"), dict) else None
    if not rows:
        # Load from cached paper session for this user (design/121 GCS-first).
        from sentence_reading.cache.paper_cache import load_cached_session
        from sentence_reading.llm.papers_gcs import refresh_paper_for_open

        try:
            set_gcs_uid(user.uid)
            refreshed, refresh_code = refresh_paper_for_open(cid)
        finally:
            reset_gcs_uid()
        if not refreshed and refresh_code == "gcs_pull_failed":
            eb.emit(
                "shadowing_chunks_build_done",
                cache_id=cid,
                owner_uid=user.uid,
                ok=False,
                code="gcs_pull_failed",
                route="shadowing/chunks/build",
                details={"error": "gcs_pull_failed", "plan_status": ""},
            )
            return JSONResponse(
                status_code=502,
                content={
                    "ok": False,
                    "error": "gcs_pull_failed",
                    "message": "클라우드에서 논문을 받지 못했습니다. 잠시 후 연습을 다시 시도해 주세요.",
                },
            )
        try:
            set_gcs_uid(user.uid)
            loaded = load_cached_session(cid)
        finally:
            reset_gcs_uid()
        if loaded is None:
            eb.emit(
                "shadowing_chunks_build_done",
                cache_id=cid,
                owner_uid=user.uid,
                ok=False,
                code="paper_not_found",
                route="shadowing/chunks/build",
                details={"error": "paper_not_found", "plan_status": ""},
            )
            return JSONResponse(
                status_code=404,
                content={
                    "ok": False,
                    "error": "paper_not_found",
                    "message": "연습을 위해 논문 데이터를 불러오지 못했습니다.",
                },
            )
        session, _info = loaded
        rows = []
        for i, s in enumerate(session.sentences):
            sid = getattr(s, "id", None) or str(i)
            text = getattr(s, "text", None) or ""
            rows.append({"id": str(sid), "text": str(text)})
    budget_s = float(sc.chunk_build_budget_seconds())
    eb.emit(
        "shadowing_chunks_build_start",
        cache_id=cid,
        owner_uid=user.uid,
        route="shadowing/chunks/build",
        details={"budget_s": int(budget_s), "sentence_n": len(rows or [])},
    )
    t0 = time.monotonic()
    try:
        set_gcs_uid(user.uid)
        plan = await asyncio.to_thread(
            sc.build_chunk_plan,
            uid=user.uid,
            cache_id=cid,
            sentences=rows,
            prior=prior,
        )
    except PermissionError:
        eb.emit(
            "shadowing_chunks_build_done",
            cache_id=cid,
            owner_uid=user.uid,
            ok=False,
            code="shadowing_disabled",
            route="shadowing/chunks/build",
            details={
                "error": "shadowing_disabled",
                "plan_status": "",
                "elapsed_ms": int((time.monotonic() - t0) * 1000),
                "budget_s": int(budget_s),
            },
        )
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "shadowing_disabled",
                "message": "쉐도잉 연습이 서버에서 꺼져 있습니다.",
            },
        )
    except ValueError as exc:
        err_code = str(exc)[:80]
        details = {
            "error": err_code,
            "plan_status": "",
            "elapsed_ms": int((time.monotonic() - t0) * 1000),
            "budget_s": int(budget_s),
            "sentence_n": len(rows or []),
            "max_n": int(getattr(sc, "MAX_SENTENCES", 400) or 400),
        }
        eb.emit(
            "shadowing_chunks_build_done",
            cache_id=cid,
            owner_uid=user.uid,
            ok=False,
            code=err_code,
            route="shadowing/chunks/build",
            details=details,
        )
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": err_code,
                "message": (
                    "이 논문은 문장이 너무 많아 연습 구간을 만들 수 없습니다."
                    if err_code == "sentences_over_max"
                    else "연습 구간 요청이 올바르지 않습니다."
                ),
                "sentence_n": details["sentence_n"],
                "max_n": details["max_n"],
            },
        )
    except Exception as exc:  # noqa: BLE001
        # design/119 — never leak stack/secrets as raw HTTP 500; fail closed.
        import logging

        logging.getLogger(__name__).warning(
            "shadowing_chunks_build failed: %s", type(exc).__name__
        )
        eb.emit(
            "shadowing_chunks_build_done",
            cache_id=cid,
            owner_uid=user.uid,
            ok=False,
            code="build_failed",
            route="shadowing/chunks/build",
            details={
                "error": "build_failed",
                "plan_status": "",
                "elapsed_ms": int((time.monotonic() - t0) * 1000),
                "budget_s": int(budget_s),
                "exc_type": type(exc).__name__,
            },
        )
        return JSONResponse(
            status_code=502,
            content={
                "ok": False,
                "continue": False,
                "plan": None,
                "error": "build_failed",
                "message": "연습 구간을 만들지 못했습니다. 다시 시도해 주세요.",
            },
        )
    finally:
        reset_gcs_uid()
    status = str(plan.get("status") or "")
    elapsed_ms = int((time.monotonic() - t0) * 1000)
    # design/113 — pending is an honest in-progress slice (HTTP 200), not gateway 504.
    if status == "pending":
        eb.emit(
            "shadowing_chunks_build_done",
            cache_id=cid,
            owner_uid=user.uid,
            ok=True,
            route="shadowing/chunks/build",
            details={
                "continue": True,
                "plan_status": "pending",
                "error": str(plan.get("error") or "")[:80],
                "elapsed_ms": elapsed_ms,
                "budget_s": int(budget_s),
                "done": int((plan.get("progress") or {}).get("done") or 0)
                if isinstance(plan.get("progress"), dict)
                else len(plan.get("sentences") or {}),
                "total": int((plan.get("progress") or {}).get("total") or 0)
                if isinstance(plan.get("progress"), dict)
                else 0,
            },
        )
        return JSONResponse(
            {
                "ok": True,
                "continue": True,
                "plan": plan,
                "error": None,
                "message": "연습 구간을 이어서 준비하는 중…",
            }
        )
    ok = status == "ok"
    eb.emit(
        "shadowing_chunks_build_done",
        cache_id=cid,
        owner_uid=user.uid,
        ok=ok,
        code="" if ok else str(plan.get("error") or "error")[:80],
        route="shadowing/chunks/build",
        details={
            "continue": False,
            "plan_status": status,
            "error": str(plan.get("error") or "")[:80],
            "elapsed_ms": elapsed_ms,
            "budget_s": int(budget_s),
            "done": int((plan.get("progress") or {}).get("done") or 0)
            if isinstance(plan.get("progress"), dict)
            else len(plan.get("sentences") or {}),
            "total": int((plan.get("progress") or {}).get("total") or 0)
            if isinstance(plan.get("progress"), dict)
            else 0,
        },
    )
    return JSONResponse(
        {
            "ok": ok,
            "continue": False,
            "plan": plan,
            "error": None if ok else (plan.get("error") or "build_failed"),
            "message": None
            if ok
            else "연습 구간을 만들지 못했습니다. 다시 시도해 주세요.",
        },
        status_code=200 if ok or plan.get("sentences") else 502,
    )




@app.get("/api/shadowing/takes/{cache_id}")
def shadowing_takes_get(request: Request, cache_id: str) -> JSONResponse:
    """design/82 — load per-uid practice takes (no cross-user)."""
    from sentence_reading.llm import shadowing_takes as st
    from sentence_reading.llm.shadowing_practice import shadowing_practice_enabled

    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    if not shadowing_practice_enabled():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "shadowing_disabled",
                "message": "쉐도잉 연습이 서버에서 꺼져 있습니다.",
            },
        )
    user = _request_user(request)
    if user is None:
        return JSONResponse(
            status_code=401,
            content={"ok": False, "error": "auth_required", "message": "로그인이 필요합니다."},
        )
    from sentence_reading.llm.shadowing_chunks import safe_cache_id as _safe_cid

    cid = _safe_cid(cache_id)
    if not cid:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "invalid_cache_id", "message": "논문 id가 올바르지 않습니다."},
        )
    try:
        set_gcs_uid(user.uid)
        takes = st.load_takes(uid=user.uid, cache_id=cid)
    finally:
        reset_gcs_uid()
    return JSONResponse({"ok": True, "takes": takes})


@app.post("/api/shadowing/takes/{cache_id}")
async def shadowing_takes_post(
    request: Request, cache_id: str, payload: dict = Body(default_factory=dict)
) -> JSONResponse:
    """design/82 — save one chunk take (recorded|skipped) or cursor. Session uid only."""
    from sentence_reading.llm import shadowing_takes as st
    from sentence_reading.llm.shadowing_chunks import safe_cache_id as _safe_cid
    from sentence_reading.llm.shadowing_practice import shadowing_practice_enabled

    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    if not shadowing_practice_enabled():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "shadowing_disabled",
                "message": "쉐도잉 연습이 서버에서 꺼져 있습니다.",
            },
        )
    user = _request_user(request)
    if user is None:
        return JSONResponse(
            status_code=401,
            content={"ok": False, "error": "auth_required", "message": "로그인이 필요합니다."},
        )
    # WHY: mirror translate-on — client must affirm practice_enabled (no silent write).
    if not isinstance(payload, dict) or not payload.get("practice_enabled"):
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "practice_off",
                "message": "설정에서 쉐도잉 연습을 켠 뒤 다시 시도해 주세요.",
            },
        )
    # EDGE: ignore client user_id if present (authz).
    cid = _safe_cid(cache_id)
    if not cid:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "invalid_cache_id", "message": "논문 id가 올바르지 않습니다."},
        )
    try:
        from sentence_reading.llm.shadowing_local_sot import (
            refuse_shadowing_cloud_write_if_local_sot as _refuse_sh,
        )
        _sh_ref = _refuse_sh()
    except Exception:
        _sh_ref = None
    if _sh_ref is not None:
        try:
            from sentence_reading.llm.evidence_bus import emit as _eb_emit
            _eb_emit(
                "shadowing_sync_refused",
                severity="lifecycle",
                ok=False,
                code="shadowing_local_sot",
                details={"route": "takes_post"},
            )
        except Exception:
            pass
        return JSONResponse(status_code=409, content=_sh_ref)
    action = str(payload.get("action") or "take").strip().lower()
    try:
        set_gcs_uid(user.uid)
        takes = st.load_takes(uid=user.uid, cache_id=cid)
        if action == "cursor":
            takes = st.set_cursor(
                takes,
                sentence_id=payload.get("sentence_id"),
                chunk_index=int(payload.get("chunk_index") or 0),
            )
        else:
            takes = st.apply_take(
                takes,
                sentence_id=str(payload.get("sentence_id") or ""),
                chunk_index=int(payload.get("chunk_index") or 0),
                chunk_count=int(payload.get("chunk_count") or 1),
                status=str(payload.get("status") or ""),
                blob_key=payload.get("blob_key"),
                mime=payload.get("mime"),
            )
        st.save_takes(uid=user.uid, cache_id=cid, takes=takes)
    except PermissionError:
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "shadowing_disabled",
                "message": "쉐도잉 연습이 서버에서 꺼져 있습니다.",
            },
        )
    except ValueError as exc:
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": str(exc)[:80],
                "message": "연습 기록 요청이 올바르지 않습니다.",
            },
        )
    finally:
        reset_gcs_uid()
    return JSONResponse({"ok": True, "takes": takes})


@app.post("/api/shadowing/takes/{cache_id}/continue")
async def shadowing_takes_continue(
    request: Request, cache_id: str, payload: dict = Body(default_factory=dict)
) -> JSONResponse:
    """design/82 — list full-pass sentence takes only (section continue-listen)."""
    from sentence_reading.llm import shadowing_takes as st
    from sentence_reading.llm.shadowing_chunks import safe_cache_id as _safe_cid
    from sentence_reading.llm.shadowing_practice import shadowing_practice_enabled

    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    if not shadowing_practice_enabled():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "shadowing_disabled",
                "message": "쉐도잉 연습이 서버에서 꺼져 있습니다.",
            },
        )
    user = _request_user(request)
    if user is None:
        return JSONResponse(
            status_code=401,
            content={"ok": False, "error": "auth_required", "message": "로그인이 필요합니다."},
        )
    if not isinstance(payload, dict) or not payload.get("practice_enabled"):
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "practice_off",
                "message": "설정에서 쉐도잉 연습을 켠 뒤 다시 시도해 주세요.",
            },
        )
    cid = _safe_cid(cache_id)
    if not cid:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "invalid_cache_id", "message": "논문 id가 올바르지 않습니다."},
        )
    ids = payload.get("sentence_ids") if isinstance(payload.get("sentence_ids"), list) else []
    ids = [str(x) for x in ids][:400]
    try:
        set_gcs_uid(user.uid)
        takes = st.load_takes(uid=user.uid, cache_id=cid)
        playlist = st.full_pass_blob_keys(takes, ids)
    finally:
        reset_gcs_uid()
    return JSONResponse({"ok": True, "playlist": playlist})


@app.post("/api/ingest/uploads")
async def ingest_upload_create(
    request: Request, payload: dict = Body(default_factory=dict)
) -> JSONResponse:
    """design/72 — start chunked upload session (all PDFs)."""
    from sentence_reading.llm import ingest_chunked as ic

    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    if not ic.chunked_upload_enabled():
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error": "chunked_upload_disabled",
                "message": "조각 업로드가 일시적으로 꺼져 있습니다.",
            },
        )
    user = _request_user(request)
    if user is None:
        return JSONResponse(
            status_code=401,
            content={
                "ok": False,
                "error": "auth_required",
                "message": "로그인이 필요합니다.",
            },
        )
    # WHY after auth: count only real session uids (not anon probes).
    limited = _ingest_rate_limited(request, "upload_create")
    if limited is not None:
        return limited
    body = payload if isinstance(payload, dict) else {}
    filename = str(body.get("filename") or "document.pdf")
    kind = _source_kind(filename)
    if kind not in ("pdf", "docx"):
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "unsupported_type",
                "message": "조각 업로드는 PDF 또는 Word(.docx)만 지원합니다.",
            },
        )
    try:
        size = int(body.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    content_hash = str(body.get("content_hash") or "").strip().lower()
    view = ic.create_upload_session(
        owner_uid=user.uid,
        content_hash=content_hash,
        filename=filename,
        size=size,
    )
    if view is None:
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "bad_upload_session",
                "message": "업로드 세션을 만들 수 없습니다. 파일 크기·해시를 확인해 주세요.",
            },
        )
    return JSONResponse(view)


@app.get("/api/ingest/uploads/{upload_id}")
def ingest_upload_status(request: Request, upload_id: str) -> JSONResponse:
    """Resume probe — returns offset + prefix_sha256 for integrity check."""
    from sentence_reading.llm import ingest_chunked as ic

    user = _request_user(request)
    if user is None:
        return JSONResponse(
            status_code=401,
            content={
                "ok": False,
                "error": "auth_required",
                "message": "로그인이 필요합니다.",
            },
        )
    view = ic.get_upload(upload_id, owner_uid=user.uid)
    if view is None:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "upload_not_found",
                "message": "업로드 세션을 찾을 수 없습니다.",
            },
        )
    return JSONResponse(view)


@app.put("/api/ingest/uploads/{upload_id}")
async def ingest_upload_put(request: Request, upload_id: str) -> JSONResponse:
    """Append one contiguous chunk (raw body). Query: offset. Header: X-Chunk-Sha256."""
    from sentence_reading.llm import ingest_chunked as ic

    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    user = _request_user(request)
    if user is None:
        return JSONResponse(
            status_code=401,
            content={
                "ok": False,
                "error": "auth_required",
                "message": "로그인이 필요합니다.",
            },
        )
    limited = _ingest_rate_limited(request, "upload_put")
    if limited is not None:
        return limited
    if not ic.valid_upload_id(upload_id):
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "upload_not_found",
                "message": "업로드 세션을 찾을 수 없습니다.",
            },
        )
    try:
        offset = int(request.query_params.get("offset") or -1)
    except (TypeError, ValueError):
        offset = -1
    if offset < 0:
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "bad_offset",
                "message": "offset 이 필요합니다.",
            },
        )
    data = await request.body()
    chunk_sha = (request.headers.get("X-Chunk-Sha256") or "").strip()
    try:
        view = ic.append_chunk(
            upload_id,
            owner_uid=user.uid,
            offset=offset,
            data=data,
            chunk_sha256=chunk_sha or None,
        )
    except LookupError:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "upload_not_found",
                "message": "업로드 세션을 찾을 수 없습니다.",
            },
        )
    except ValueError as exc:
        code = str(exc)
        return JSONResponse(
            status_code=409 if code == "offset_mismatch" else 400,
            content={
                "ok": False,
                "error": code,
                "message": "조각 업로드를 이어갈 수 없습니다. 무결성 검사 후 다시 시도해 주세요.",
            },
        )
    except Exception:  # noqa: BLE001
        return JSONResponse(
            status_code=500,
            content={
                "ok": False,
                "error": "chunk_store_failed",
                "message": "조각 저장에 실패했습니다.",
            },
        )
    return JSONResponse(view)


@app.post("/api/ingest/uploads/{upload_id}/complete")
async def ingest_upload_complete(
    request: Request, upload_id: str
) -> JSONResponse:
    """Assemble chunks → verify content_hash → start ingest job."""
    from sentence_reading.llm import ingest_chunked as ic

    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    user = _request_user(request)
    if user is None:
        return JSONResponse(
            status_code=401,
            content={
                "ok": False,
                "error": "auth_required",
                "message": "로그인이 필요합니다.",
            },
        )
    try:
        raw, meta = ic.assemble_and_verify(upload_id, owner_uid=user.uid)
    except LookupError:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "error": "upload_not_found",
                "message": "업로드 세션을 찾을 수 없습니다.",
            },
        )
    except ValueError as exc:
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": str(exc),
                "message": "업로드 조각을 검증하지 못했습니다. 처음부터 다시 올려 주세요.",
            },
        )
    except Exception:  # noqa: BLE001
        return JSONResponse(
            status_code=500,
            content={
                "ok": False,
                "error": "assemble_failed",
                "message": "업로드 조립에 실패했습니다.",
            },
        )
    filename = str(meta.get("filename") or "document.pdf")
    kind = _source_kind(filename) or "pdf"
    limited = _ingest_rate_limited(request, "ingest_start")
    if limited is not None:
        return limited
    out = _begin_ingest_from_bytes(
        raw,
        filename,
        kind,
        owner_uid=user.uid,
        want_shadowing_chunks=_want_shadowing_chunks(request),
        want_translate=_want_translate(request),
        **({"queue": True} if _want_queue(request) else {}),
    )
    try:
        ic.delete_upload_session(upload_id, owner_uid=user.uid)
    except Exception:  # noqa: BLE001
        pass
    return JSONResponse(out)


@app.post("/api/ingest")
async def ingest(request: Request, file: UploadFile = File(...)) -> JSONResponse:
    """PDF/DOCX 업로드 → 백그라운드 정제. job_id 로 진행률 폴링 (웹·호환)."""
    denied = _paid_access_denied(request)
    if denied is not None:
        return denied
    filename = file.filename or "document.pdf"
    kind = _source_kind(filename)
    if kind is None:
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": "unsupported_type",
                "message": "PDF 또는 Word(.docx)만 업로드할 수 있습니다. (옛 .doc 은 docx로 저장해 주세요)",
            },
        )

    raw = await file.read()
    if len(raw) > _MAX_UPLOAD_BYTES:
        return JSONResponse(
            status_code=413,
            content={
                "ok": False,
                "error": "file_too_large",
                "message": "파일이 너무 큽니다 (최대 100MB).",
            },
        )

    if kind == "pdf":
        if len(raw) < 5 or not raw.startswith(b"%PDF"):
            return JSONResponse(
                status_code=400,
                content={
                    "ok": False,
                    "error": "invalid_pdf",
                    "message": "유효한 PDF가 아닙니다.",
                },
            )
    else:
        # docx = ZIP (PK)
        if len(raw) < 4 or raw[:2] != b"PK":
            return JSONResponse(
                status_code=400,
                content={
                    "ok": False,
                    "error": "invalid_docx",
                    "message": "유효한 Word(.docx)가 아닙니다.",
                },
            )

    user = _request_user(request)
    owner_uid = user.uid if user is not None else ""
    limited = _ingest_rate_limited(request, "ingest_start")
    if limited is not None:
        return limited
    return JSONResponse(
        _begin_ingest_from_bytes(
            raw,
            filename,
            kind,
            owner_uid=owner_uid,
            want_shadowing_chunks=_want_shadowing_chunks(request),
            want_translate=_want_translate(request),
            **({"queue": True} if _want_queue(request) else {}),
        )
    )


_DEBUG_LOG = Path(__file__).resolve().parents[3] / "logs" / "veil_debug.log"


@app.post("/api/debug/veil-log")
async def veil_debug_log(payload: dict = Body(default_factory=dict)) -> dict:
    """에이전트가 듀얼모니터 가림 실패를 추적할 때 클라이언트가 남기는 단계 로그."""
    try:
        _DEBUG_LOG.parent.mkdir(parents=True, exist_ok=True)
        line = payload if isinstance(payload, dict) else {"raw": str(payload)}
        import json
        from datetime import datetime, timezone

        row = {"ts": datetime.now(timezone.utc).isoformat(), **line}
        with _DEBUG_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return {"ok": True}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


@app.get("/api/debug/veil-log")
def veil_debug_log_get() -> dict:
    if not _DEBUG_LOG.is_file():
        return {"ok": True, "lines": []}
    text = _DEBUG_LOG.read_text(encoding="utf-8", errors="replace")
    lines = [ln for ln in text.splitlines() if ln.strip()][-80:]
    return {"ok": True, "lines": lines, "path": str(_DEBUG_LOG)}


_ROBOTS_TXT = "User-agent: *\nDisallow: /\n"
_NO_INDEX = {"X-Robots-Tag": "noindex, nofollow"}


@app.get("/robots.txt")
def robots_txt() -> Response:
    """design/396 — every crawler visit wakes an instance from zero."""
    return Response(
        _ROBOTS_TXT,
        media_type="text/plain",
        headers={"Cache-Control": "public, max-age=86400", **_NO_INDEX},
    )


@app.get("/")
def index() -> HTMLResponse:
    # WHY: 정적 JS/CSS 캐시 무효화 — 배포 버전이 바뀌면 브라우저가 새 파일을 받음
    html = (_STATIC_DIR / "index.html").read_text(encoding="utf-8")
    html = html.replace("__ASR_ASSET_V__", app.version)
    return HTMLResponse(html, headers=_NO_INDEX)


@app.get("/privacy")
def privacy_page() -> HTMLResponse:
    """design/497 — privacy policy for the Microsoft Store listing and the app."""
    html = (_STATIC_DIR / "privacy.html").read_text(encoding="utf-8")
    return HTMLResponse(html, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/veil.html")
def veil_page() -> FileResponse:
    return FileResponse(_STATIC_DIR / "veil.html")


app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")


class _WebAppFiles(StaticFiles):
    """design/405 — Flutter web build. main.dart.js keeps its name across builds,
    so every file revalidates (ETag) instead of living in the browser cache."""

    def file_response(self, *args, **kwargs) -> Response:
        resp = super().file_response(*args, **kwargs)
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers.update(_NO_INDEX)
        return resp


_WEB_APP_DIR = Path(__file__).resolve().parent.parent / "web_app"
if (_WEB_APP_DIR / "index.html").is_file():
    app.mount("/app", _WebAppFiles(directory=_WEB_APP_DIR, html=True), name="web_app")
