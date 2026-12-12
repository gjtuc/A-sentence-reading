"""
design/517 — a fingerprint of the code that turns a PDF/DOCX into sentences and figures.

WHY: design/400 tied archive reuse to `analyzed_build == app.version`, so a stale
analysis is never served as current even when nobody bumps PIPELINE_VERSION. But
the app version moves on every release, including ones that only touch prompts,
practice or the phone, and every reopen after such a deploy re-ran the full Azure
layout analysis (paid per page). This hashes only the analysis code, so the
archive is dropped exactly when that code changes — with no hand bump to forget.

What is hashed:
- PIPELINE_VERSION (a hand bump still invalidates).
- Every module reachable by import from the analysis seeds below, plus every
  module the picked app.py ingest functions import themselves, read as source.
  Traversal stops at storage / auth / telemetry / practice modules (`_SKIP`):
  they move often and never shape the sentences or figures.
- In api/app.py, the source of `_run_ingest_job_body` and of every app.py
  top-level function it reaches by name. The rest of app.py (routes, version
  string) is left out.

Fail closed: when any source cannot be read the result is "", which never
matches a stored stamp, so the archive is not reused.
"""

from __future__ import annotations

import ast
import hashlib
import re
from functools import lru_cache
from pathlib import Path

_PKG = Path(__file__).resolve().parent
_PREFIX = "sentence_reading"
_APP = _PKG / "api" / "app.py"
_INGEST_ENTRY = "_run_ingest_job_body"

# Modules the ingest body and its top-level imports use to build an analysis.
SEEDS = (
    "sentence_reading.cite_refs",
    "sentence_reading.document_citation",
    "sentence_reading.docx",
    "sentence_reading.fig_refs",
    "sentence_reading.llm.debone",
    "sentence_reading.llm.debone_quality",
    "sentence_reading.llm.richtext",
    "sentence_reading.llm.translate_section",
    "sentence_reading.llm.tts",
    "sentence_reading.llm.typography",
    "sentence_reading.llm.vision_ocr",
    "sentence_reading.models",
    "sentence_reading.paper_headings",
    "sentence_reading.pdf",
    "sentence_reading.pdf.adjacent_articles",
    "sentence_reading.pdf.caption_lumps",
    "sentence_reading.pdf.doc_kind",
    "sentence_reading.pdf.drawn_glyphs",
    "sentence_reading.pdf.equations",
    "sentence_reading.pdf.extract_figures_v2",
    "sentence_reading.pdf.sentences",
    "sentence_reading.pdf.supplementary_detect",
    "sentence_reading.title_replay",
)

# Neither hashed nor followed: where results are stored, who may call, what is logged.
_SKIP = re.compile(
    r"^sentence_reading\.("
    r"analysis_fingerprint"
    r"|api(\..*)?"
    r"|cache(\..*)?"
    r"|worker(\..*)?"
    r"|llm\.("
    r"env|gcs_secrets|gcs_sync|.*_gcs|auth_.*|access_gate|login_required"
    r"|evidence_.*|ops_events|error_logs|usage_meter|jsonl_store"
    r"|ingest_.*|paper_handoff|paper_local_sot|paper_retention"
    r"|user_artifacts_local_sot|artifact_ids|practice_.*|shadowing_takes"
    r")"
    r")$"
)


def _module_file(module: str) -> Path | None:
    parts = module.split(".")[1:]
    base = _PKG.joinpath(*parts) if parts else _PKG
    if (base / "__init__.py").is_file():
        return base / "__init__.py"
    if base.with_suffix(".py").is_file():
        return base.with_suffix(".py")
    return None


def _imports(path: Path, module: str) -> set[str]:
    pkg = module if path.name == "__init__.py" else module.rsplit(".", 1)[0]
    out: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                base = pkg.split(".")
                base = base[: len(base) - (node.level - 1)]
                name = ".".join(base + ([node.module] if node.module else []))
            else:
                name = node.module or ""
            if not name.startswith(_PREFIX):
                continue
            out.add(name)
            for alias in node.names:
                sub = f"{name}.{alias.name}"
                if _module_file(sub) is not None:
                    out.add(sub)
        elif isinstance(node, ast.Import):
            out.update(a.name for a in node.names if a.name.startswith(_PREFIX))
    return out


def _function_imports(sources: dict[str, str]) -> set[str]:
    out: set[str] = set()
    for text in sources.values():
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.ImportFrom) and not node.level:
                name = node.module or ""
                if not name.startswith(_PREFIX):
                    continue
                out.add(name)
                for alias in node.names:
                    sub = f"{name}.{alias.name}"
                    if _module_file(sub) is not None:
                        out.add(sub)
            elif isinstance(node, ast.Import):
                out.update(a.name for a in node.names if a.name.startswith(_PREFIX))
    return out


def analysis_modules(extra_seeds: set[str] | None = None) -> list[str]:
    """Modules whose source goes into the fingerprint, sorted."""
    seen: set[str] = set()
    todo = [*SEEDS, *sorted(extra_seeds or ())]
    while todo:
        module = todo.pop()
        if module in seen or _SKIP.match(module):
            continue
        path = _module_file(module)
        if path is None:
            continue
        seen.add(module)
        todo.extend(_imports(path, module) - seen)
    return sorted(seen)


def ingest_functions(source: str) -> dict[str, str]:
    """Source of the ingest body and every app.py top-level function it reaches."""
    tree = ast.parse(source)
    funcs = {
        n.name: n
        for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    if _INGEST_ENTRY not in funcs:
        raise LookupError(_INGEST_ENTRY)
    picked: dict[str, str] = {}
    todo = [_INGEST_ENTRY]
    while todo:
        name = todo.pop()
        if name in picked:
            continue
        node = funcs[name]
        picked[name] = ast.get_source_segment(source, node) or ""
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and sub.id in funcs and sub.id not in picked:
                todo.append(sub.id)
    return picked


@lru_cache(maxsize=1)
def analysis_fingerprint() -> str:
    """Short hex digest of the analysis code; "" when it cannot be read."""
    from sentence_reading.llm.typography import PIPELINE_VERSION

    h = hashlib.sha256()
    h.update(f"pipeline={PIPELINE_VERSION}\n".encode())
    try:
        picked = ingest_functions(_APP.read_text(encoding="utf-8"))
        for module in analysis_modules(_function_imports(picked)):
            path = _module_file(module)
            if path is None:
                continue
            h.update(f"module={module}\n".encode())
            h.update(path.read_bytes())
        for name, text in sorted(picked.items()):
            h.update(f"app={name}\n".encode())
            h.update(text.encode("utf-8"))
    except (OSError, SyntaxError, LookupError, ValueError):
        # EDGE: no source in the image (zipapp/bytecode-only) → never reuse.
        return ""
    return h.hexdigest()[:16]
