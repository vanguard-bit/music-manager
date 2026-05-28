"""
Library-wide AI romanization + lyrics-only M4A embed.

Scans MUSIC_DIR for:
  - sidecar .lrc files (synced lyrics), and
  - .m4a files with embedded lyrics but no .lrc (plain / unsynced from LRCLIB)

Romanizes via Gemma, updates .lrc (creates sidecar for plain sources without fake
timestamps), and embeds only the \\xa9lyr tag. Does not use re-embed.
"""

from __future__ import annotations

import asyncio
import os
import shutil
from dataclasses import dataclass
from typing import Literal

from music_manager.config import MUSIC_DIR
from music_manager.lyrics_romanize import (
    _has_indic_letters,
    ensure_ai_romanization_marker,
    has_ai_romanization_marker,
    indic_letter_ratio,
    lrc_needs_romanization,
)
from music_manager.lyrics_romanize_ai import DEFAULT_MODEL, romanize_lrc_content_ai

_SKIP_DIR_NAMES = frozenset({".git", "__pycache__", ".pytest_cache", "node_modules"})
_SKIP_FILE_SUFFIXES = (".lrc.bak",)

LyricSource = Literal["lrc", "m4a_tag"]


@dataclass(frozen=True)
class LrcRomanizeJob:
    m4a_path: str
    lrc_path: str
    label: str
    source: LyricSource = "lrc"


def _append_job(
    jobs: list[LrcRomanizeJob],
    *,
    root: str,
    m4a_path: str,
    lrc_path: str,
    content: str,
    source: LyricSource,
    min_indic_ratio: float,
    stats: dict[str, int],
    limit: int | None,
) -> bool:
    """Return True if limit reached."""
    if has_ai_romanization_marker(content):
        stats["already_ai_marked"] += 1
        return limit is not None and len(jobs) >= limit

    if indic_letter_ratio(content) <= min_indic_ratio:
        stats["below_indic_threshold"] += 1
        return limit is not None and len(jobs) >= limit

    label = os.path.relpath(m4a_path, root)
    if source == "lrc":
        label = os.path.relpath(lrc_path, root)
    jobs.append(
        LrcRomanizeJob(
            m4a_path=m4a_path,
            lrc_path=lrc_path,
            label=label,
            source=source,
        )
    )
    if source == "m4a_tag":
        stats["from_m4a_tag"] += 1
    return limit is not None and len(jobs) >= limit


def discover_lrc_jobs(
    music_dir: str | None = None,
    *,
    limit: int | None = None,
    min_indic_ratio: float = 0.20,
) -> tuple[list[LrcRomanizeJob], dict[str, int]]:
    """
    Find .lrc and plain-in-M4A lyrics that need romanization.

    Returns (jobs, stats). Prefer sidecar .lrc when present; otherwise embedded
    lyrics on .m4a with no .lrc file (unsynced / plain LRCLIB embed).
    """
    from music_manager.metadata import read_m4a_lyrics_tag

    root = os.path.abspath(music_dir or MUSIC_DIR)
    stats = {
        "scanned_lrc": 0,
        "scanned_m4a": 0,
        "below_indic_threshold": 0,
        "already_ai_marked": 0,
        "no_m4a": 0,
        "no_lyrics_tag": 0,
        "read_error": 0,
        "from_m4a_tag": 0,
    }
    jobs: list[LrcRomanizeJob] = []
    m4a_with_lrc: set[str] = set()

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIR_NAMES]
        for filename in filenames:
            if not filename.lower().endswith(".lrc"):
                continue
            if any(filename.endswith(suffix) for suffix in _SKIP_FILE_SUFFIXES):
                continue

            stats["scanned_lrc"] += 1
            lrc_path = os.path.join(dirpath, filename)
            m4a_path = os.path.splitext(lrc_path)[0] + ".m4a"
            if not os.path.isfile(m4a_path):
                stats["no_m4a"] += 1
                continue

            m4a_with_lrc.add(os.path.abspath(m4a_path))

            try:
                with open(lrc_path, encoding="utf-8") as handle:
                    content = handle.read()
            except OSError:
                stats["read_error"] += 1
                continue

            if _append_job(
                jobs,
                root=root,
                m4a_path=m4a_path,
                lrc_path=lrc_path,
                content=content,
                source="lrc",
                min_indic_ratio=min_indic_ratio,
                stats=stats,
                limit=limit,
            ):
                return jobs, stats

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIR_NAMES]
        for filename in filenames:
            if not filename.lower().endswith(".m4a"):
                continue

            m4a_path = os.path.join(dirpath, filename)
            if os.path.abspath(m4a_path) in m4a_with_lrc:
                continue

            lrc_path = os.path.splitext(m4a_path)[0] + ".lrc"
            if os.path.isfile(lrc_path):
                continue

            stats["scanned_m4a"] += 1
            content = read_m4a_lyrics_tag(m4a_path)
            if content is None:
                stats["no_lyrics_tag"] += 1
                continue

            if _append_job(
                jobs,
                root=root,
                m4a_path=m4a_path,
                lrc_path=lrc_path,
                content=content,
                source="m4a_tag",
                min_indic_ratio=min_indic_ratio,
                stats=stats,
                limit=limit,
            ):
                return jobs, stats

    return jobs, stats


def _read_job_lyrics(job: LrcRomanizeJob) -> str:
    from music_manager.metadata import read_m4a_lyrics_tag

    if job.source == "lrc" and os.path.isfile(job.lrc_path):
        with open(job.lrc_path, encoding="utf-8") as handle:
            return handle.read()
    text = read_m4a_lyrics_tag(job.m4a_path)
    if not text:
        raise OSError("no embedded lyrics in M4A")
    return text


def _backup_lrc(lrc_path: str) -> None:
    backup_path = lrc_path + ".bak"
    if not os.path.exists(backup_path):
        shutil.copy2(lrc_path, backup_path)


def _write_lrc(lrc_path: str, content: str, *, original_had_trailing_nl: bool) -> None:
    with open(lrc_path, "w", encoding="utf-8") as handle:
        handle.write(content)
        if original_had_trailing_nl and not content.endswith("\n"):
            handle.write("\n")


def _process_job_sync(
    job: LrcRomanizeJob,
    *,
    model: str,
    dry_run: bool,
    backup: bool,
    client,
) -> dict:
    from music_manager.metadata import embed_lyrics_only

    try:
        original = _read_job_lyrics(job)
    except OSError as exc:
        return {
            "label": job.label,
            "ok": False,
            "status": "failed",
            "reason": str(exc),
        }

    if has_ai_romanization_marker(original):
        return {
            "label": job.label,
            "ok": True,
            "status": "skipped",
            "reason": "already_ai_marked",
        }

    if not lrc_needs_romanization(original):
        return {
            "label": job.label,
            "ok": True,
            "status": "skipped",
            "reason": "below_indic_threshold",
        }

    if dry_run:
        return {
            "label": job.label,
            "ok": True,
            "status": "would_update",
            "reason": None,
            "source": job.source,
        }

    romanized, _log = romanize_lrc_content_ai(
        original, model=model, batch_size=None, max_lines=None, client=client
    )

    orig_lines = original.splitlines()
    new_lines = romanized.splitlines()
    if len(new_lines) != len(orig_lines):
        return {
            "label": job.label,
            "ok": False,
            "status": "failed",
            "reason": f"line count mismatch ({len(orig_lines)} → {len(new_lines)})",
        }

    if _has_indic_letters(romanized):
        return {
            "label": job.label,
            "ok": False,
            "status": "failed",
            "reason": "romanized text still contains Indic script characters",
        }

    romanized = ensure_ai_romanization_marker(romanized)

    if backup and os.path.isfile(job.lrc_path):
        _backup_lrc(job.lrc_path)

    _write_lrc(
        job.lrc_path,
        romanized,
        original_had_trailing_nl=original.endswith("\n"),
    )
    embed_lyrics_only(job.m4a_path, romanized)

    return {
        "label": job.label,
        "ok": True,
        "status": "updated",
        "reason": None,
        "source": job.source,
    }


async def _process_job_async(
    job: LrcRomanizeJob,
    *,
    model: str,
    dry_run: bool,
    backup: bool,
    client,
    semaphore: asyncio.Semaphore,
) -> dict:
    async with semaphore:
        return await asyncio.to_thread(
            _process_job_sync,
            job,
            model=model,
            dry_run=dry_run,
            backup=backup,
            client=client,
        )


async def run_romanize_embed_library(
    *,
    music_dir: str | None = None,
    workers: int = 2,
    model: str = DEFAULT_MODEL,
    dry_run: bool = False,
    backup: bool = False,
    limit: int | None = None,
    min_indic_ratio: float = 0.20,
    progress_callback=None,
) -> dict:
    """
    Discover jobs, romanize via AI (concurrent), embed lyrics-only on each .m4a.

    progress_callback(current, total, label, event)
    events: init, done, fail, skip
    """
    from music_manager.lyrics_romanize_ai import _get_client

    jobs, discover_stats = discover_lrc_jobs(
        music_dir, limit=limit, min_indic_ratio=min_indic_ratio
    )
    total = len(jobs)
    results = {
        "discover": discover_stats,
        "selected": total,
        "updated": 0,
        "updated_lrc": 0,
        "updated_m4a_tag": 0,
        "skipped": 0,
        "would_update": 0,
        "failed": [],
    }

    if progress_callback:
        progress_callback(0, total, "", "init")

    if not jobs:
        return results

    client = None if dry_run else _get_client()
    semaphore = asyncio.Semaphore(max(1, workers))

    tasks = [
        _process_job_async(
            job,
            model=model,
            dry_run=dry_run,
            backup=backup,
            client=client,
            semaphore=semaphore,
        )
        for job in jobs
    ]

    completed = 0
    for coro in asyncio.as_completed(tasks):
        item = await coro
        completed += 1
        if progress_callback:
            progress_callback(
                completed,
                total,
                item["label"],
                "done" if item["ok"] else "fail",
            )
        if not item["ok"]:
            results["failed"].append(
                {"label": item["label"], "reason": item.get("reason", "unknown")}
            )
        elif item["status"] == "updated":
            results["updated"] += 1
            if item.get("source") == "m4a_tag":
                results["updated_m4a_tag"] += 1
            else:
                results["updated_lrc"] += 1
        elif item["status"] == "would_update":
            results["would_update"] += 1
        else:
            results["skipped"] += 1

    return results


def romanize_embed_library_sync(**kwargs) -> dict:
    """Blocking entry point for CLI."""
    return asyncio.run(run_romanize_embed_library(**kwargs))
