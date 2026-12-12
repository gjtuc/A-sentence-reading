"""design/517 — reuse an archived analysis while the analysis code is unchanged."""

from __future__ import annotations

import ast
import json
import shutil
from pathlib import Path

from sentence_reading import analysis_fingerprint as af
from sentence_reading.api import app as app_mod
from sentence_reading.cache import paper_cache as pc
from sentence_reading.llm.typography import PIPELINE_VERSION
from sentence_reading.models import PaperSession, Sentence

PKG = Path(af.__file__).resolve().parent


def _session() -> PaperSession:
    return PaperSession(
        title="Fingerprint Archive Paper Title Long Enough",
        sentences=[Sentence(id="1", text="Hello world sentence one.", section="abstract")],
        figures=[],
    )


def _hit(monkeypatch, *, build: str, fingerprint: str) -> object:
    hit = {
        "id": "fp1234abcd",
        "pipeline_version": PIPELINE_VERSION,
        "analyzed_build": build,
        "analysis_fingerprint": fingerprint,
        "content_hash": "same-file",
    }
    monkeypatch.setattr(app_mod, "find_cached_by_text", lambda *_a, **_k: dict(hit))
    monkeypatch.setattr(app_mod, "load_cached_session", lambda _cid: (_session(), {}))
    return app_mod._try_cache_hit(
        "Fingerprint Archive Paper Title Long Enough", "pdf", content_hash="same-file"
    )


def test_fingerprint_is_stable_and_short() -> None:
    first = af.analysis_fingerprint()
    assert first and len(first) == 16
    af.analysis_fingerprint.cache_clear()
    assert af.analysis_fingerprint() == first


def test_archive_from_an_older_release_with_the_same_analysis_code_is_reused(monkeypatch) -> None:
    # The cost this design removes: a new app version alone dropped every archive.
    other = "0.3.1" if app_mod.app.version != "0.3.1" else "0.3.2"
    assert _hit(monkeypatch, build=other, fingerprint=af.analysis_fingerprint()) is not None


def test_changed_or_missing_fingerprint_is_not_reused(monkeypatch) -> None:
    assert _hit(monkeypatch, build=app_mod.app.version, fingerprint="0" * 16) is None
    # Archives from before design/517 carry no fingerprint: never reused.
    assert _hit(monkeypatch, build=app_mod.app.version, fingerprint="") is None


def test_unreadable_source_fails_closed(monkeypatch) -> None:
    monkeypatch.setattr(app_mod, "analysis_fingerprint", lambda: "")
    assert _hit(monkeypatch, build=app_mod.app.version, fingerprint="") is None


def test_analysis_modules_in_and_infrastructure_out() -> None:
    picked = af.ingest_functions((PKG / "api" / "app.py").read_text(encoding="utf-8"))
    mods = set(af.analysis_modules(af._function_imports(picked)))
    for must in (
        "sentence_reading.pdf.layout_map",
        "sentence_reading.pdf.section_flow",
        "sentence_reading.pdf.extract_figures_v2",
        "sentence_reading.llm.vision_ocr",
        "sentence_reading.llm.debone",
        "sentence_reading.llm.typography",
        "sentence_reading.title_replay",
    ):
        assert must in mods, must
    for never in (
        "sentence_reading.api.app",
        "sentence_reading.llm.ai_prompts",
        "sentence_reading.llm.env",
        "sentence_reading.llm.practice_gcs",
        "sentence_reading.llm.ingest_artifact_ttl",
        "sentence_reading.cache.paper_cache",
    ):
        assert never not in mods, never
    assert "_run_ingest_job_body" in picked
    assert "_try_cache_hit" in picked


def test_every_module_the_ingest_body_names_is_hashed_or_infrastructure() -> None:
    """A top-level app.py import used by the ingest code must be in the fingerprint."""
    src = (PKG / "api" / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    name_to_module: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("sentence_reading"):
            for alias in node.names:
                name_to_module[alias.asname or alias.name] = node.module
    picked = af.ingest_functions(src)
    mods = set(af.analysis_modules(af._function_imports(picked)))
    used: set[str] = set()
    for text in picked.values():
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Name) and node.id in name_to_module:
                used.add(name_to_module[node.id])
    missing = sorted(m for m in used if m not in mods and not af._SKIP.match(m))
    assert not missing, f"add to analysis_fingerprint.SEEDS: {missing}"


def test_editing_an_analysis_module_moves_the_fingerprint(tmp_path, monkeypatch) -> None:
    copy = tmp_path / "sentence_reading"
    shutil.copytree(PKG, copy, ignore=shutil.ignore_patterns("__pycache__", "web_app", "static"))
    monkeypatch.setattr(af, "_PKG", copy)
    monkeypatch.setattr(af, "_APP", copy / "api" / "app.py")
    af.analysis_fingerprint.cache_clear()
    try:
        before = af.analysis_fingerprint()
        assert before == (af.analysis_fingerprint.cache_clear() or af.analysis_fingerprint())
        # A route-only edit to app.py leaves it alone.
        app_py = copy / "api" / "app.py"
        app_py.write_text(app_py.read_text(encoding="utf-8") + "\n\ndef _route_only():\n    return 1\n", encoding="utf-8")
        af.analysis_fingerprint.cache_clear()
        assert af.analysis_fingerprint() == before
        # A non-analysis module edit leaves it alone.
        prompts = copy / "llm" / "ai_prompts.py"
        prompts.write_text(prompts.read_text(encoding="utf-8") + "\n# edit\n", encoding="utf-8")
        af.analysis_fingerprint.cache_clear()
        assert af.analysis_fingerprint() == before
        # A layout edit moves it.
        layout = copy / "pdf" / "layout_map.py"
        layout.write_text(layout.read_text(encoding="utf-8") + "\n# edit\n", encoding="utf-8")
        af.analysis_fingerprint.cache_clear()
        assert af.analysis_fingerprint() != before
    finally:
        af.analysis_fingerprint.cache_clear()


def test_save_stamps_and_resave_keeps_the_fingerprint(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(pc, "cache_root", lambda: tmp_path)
    first = pc.save_paper_session(
        _session(), source="pdf", analyzed_build="0.3.600", analysis_fingerprint="abc123abc123abc1"
    )
    assert first is not None and first["analysis_fingerprint"] == "abc123abc123abc1"
    cid = first["id"]
    again = pc.save_paper_session(_session(), source="pdf", force_cache_id=cid)
    assert again is not None and again["analysis_fingerprint"] == "abc123abc123abc1"
    meta = json.loads((tmp_path / cid / "session.json").read_text(encoding="utf-8"))
    assert meta["analysis_fingerprint"] == "abc123abc123abc1"
    assert pc.get_index_entry(cid)["analysis_fingerprint"] == "abc123abc123abc1"
