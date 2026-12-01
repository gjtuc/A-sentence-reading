# -*- coding: utf-8 -*-
"""design/515 - per-account AI ask prompts and pinned prompt ID sync."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sentence_reading.api.app import app
from sentence_reading.llm import ai_prompts
from sentence_reading.llm import auth_google as ag
from sentence_reading.llm.auth_google import AuthUser

A = "118234567890123456515"
B = "118234567890123456516"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("ASR_AUTH_SECRET", "test-secret-ai-prompts-xxxxxxxxxx")
    monkeypatch.setenv("ASR_ACCESS_GATE", "0")
    monkeypatch.setattr(ai_prompts, "_use_gcs", lambda: False)
    ai_prompts.reset_memory_for_tests()
    yield TestClient(app)
    ai_prompts.reset_memory_for_tests()


def _cookie(uid: str) -> dict[str, str]:
    user = AuthUser(uid=uid, email=f"{uid[-4:]}@example.com", name="N", picture="")
    return {ag.COOKIE_NAME: ag.issue_session_token(user)}


def test_empty_before_first_sync(client):
    r = client.get("/api/ai-prompts", cookies=_cookie(A))
    assert r.status_code == 200
    assert r.json() == {
        "ok": True,
        "rev": 0,
        "has_data": False,
        "prompts": [],
        "pinned_id": None,
        "updated_at": None,
    }


def test_put_get_and_newer_wins_including_unpin(client):
    c = _cookie(A)
    first = {
        "prompts": [
            {"id": "p1", "body": "단어 설명해줘.", "created_at": "2026-12-01T00:00:00Z"},
            {"id": "p2", "body": "발표 연습 피드백해줘.", "created_at": "2026-12-01T00:01:00Z"},
        ],
        "pinned_id": "p2",
        "updated_at": "2026-12-01T01:00:00Z",
    }
    r1 = client.put("/api/ai-prompts", json=first, cookies=c).json()
    assert r1["ok"] is True
    assert r1["applied"] is True
    assert r1["rev"] == 1
    assert r1["pinned_id"] == "p2"

    got = client.get("/api/ai-prompts", cookies=c).json()
    assert got["has_data"] is True
    assert len(got["prompts"]) == 2
    assert got["pinned_id"] == "p2"

    # Older write is rejected as stale and returns latest server state.
    stale = {**first, "pinned_id": None, "updated_at": "2026-12-01T00:30:00Z"}
    r_stale = client.put("/api/ai-prompts", json=stale, cookies=c).json()
    assert r_stale["applied"] is False
    assert r_stale["pinned_id"] == "p2"

    # Newer write clears the pin.
    unpin = {**first, "pinned_id": None, "updated_at": "2026-12-01T02:00:00Z"}
    r_unpin = client.put("/api/ai-prompts", json=unpin, cookies=c).json()
    assert r_unpin["applied"] is True
    assert r_unpin["rev"] == 2
    assert r_unpin["pinned_id"] is None


def test_invalid_pin_is_dropped_and_accounts_isolated(client):
    r = client.put(
        "/api/ai-prompts",
        json={
            "prompts": [{"id": "p1", "body": "설명해줘.", "created_at": "2026-12-01T00:00:00Z"}],
            "pinned_id": "missing_id",
            "updated_at": "2026-12-01T01:00:00Z",
        },
        cookies=_cookie(A),
    )
    assert r.status_code == 200
    assert r.json()["pinned_id"] is None

    other = client.get("/api/ai-prompts", cookies=_cookie(B)).json()
    assert other["has_data"] is False
    assert other["prompts"] == []


def test_rejects_unauthenticated_and_bad_payload(client):
    assert client.get("/api/ai-prompts").status_code == 401
    r = client.put("/api/ai-prompts", json={"prompts": "not-a-list"}, cookies=_cookie(A))
    assert r.status_code == 400