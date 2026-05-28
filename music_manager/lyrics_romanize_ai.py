"""
Experimental AI romanization via Gemini API (e.g. gemma-4-31b-it).

Requires: pip install google-genai
API key: GEMINI_API_KEY (must belong to the intended GCP project — not vidyanet-staging).
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass

_LRC_TIMESTAMP = re.compile(r"(\[\d{1,2}:\d{2}(?:\.\d{2,3})?\])")
_NON_LATIN = re.compile(r"[^\x00-\x7F]")
_LATIN_OK = re.compile(r"^[A-Za-z0-9\s.,!?'\"()\-\[\]:;/&@#+*_~]+$")

DEFAULT_MODEL = "gemma-4-31b-it"
# GCP project that has a Gemini API key (display name "My First Project").
DEFAULT_GCP_PROJECT_ID = "snappy-striker-470617-t4"

SYSTEM_INSTRUCTION = """You romanize song lyrics into Latin letters for sing-along (karaoke).
Rules:
- Romanize only. Do NOT translate into English or change meaning.
- Use informal, readable spelling when natural (e.g. Hindi: tum hi ho, not tuma hii ho).
- Preserve line count and order exactly.
- Output plain text only: one romanized line per input line, no numbering, no timestamps, no markdown.
"""


@dataclass
class RomanizeLine:
    index: int
    raw_line: str
    lyric_text: str
    timestamps: list[str]


def _parse_lyric_lines(content: str) -> list[RomanizeLine]:
    """Extract lines that contain non-Latin lyric text."""
    out: list[RomanizeLine] = []
    for i, line in enumerate(content.splitlines()):
        stripped = line.strip()
        if not stripped or re.match(
            r"^\[(?:ar|al|ti|by|offset|length|re|ve|lang):", stripped, re.I
        ):
            continue
        if not _NON_LATIN.search(line):
            continue
        stamps = _LRC_TIMESTAMP.findall(line)
        text = _LRC_TIMESTAMP.sub("", line).strip()
        if not text:
            continue
        out.append(RomanizeLine(index=i, raw_line=line, lyric_text=text, timestamps=stamps))
    return out


def _get_client():
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError(
            "Set GEMINI_API_KEY (API key from Google AI Studio for project "
            f"'{DEFAULT_GCP_PROJECT_ID}', not vidyanet-staging)."
        )
    from google import genai

    return genai.Client(api_key=api_key)


def romanize_lines_ai(
    lines: list[str],
    *,
    model: str = DEFAULT_MODEL,
    client=None,
    temperature: float = 0.2,
) -> list[str]:
    """Romanize a list of lyric text strings (no timestamps)."""
    if not lines:
        return []
    if client is None:
        client = _get_client()

    from google.genai import types

    numbered = "\n".join(f"{n + 1}. {text}" for n, text in enumerate(lines))
    prompt = (
        f"Romanize each line below ({len(lines)} lines). "
        f"Reply with exactly {len(lines)} lines, same numbering format.\n\n"
        f"{numbered}"
    )

    # Gemma 4 uses internal "thoughts" tokens; keep headroom so lyric text is not truncated.
    max_out = max(2048, 200 * len(lines))

    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            temperature=temperature,
            max_output_tokens=max_out,
        ),
    )
    text = (response.text or "").strip()
    return _parse_numbered_response(text, expected=len(lines))


def _parse_numbered_response(text: str, *, expected: int) -> list[str]:
    rows: list[tuple[int, str]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^(\d+)[.)]\s*(.+)$", line)
        if m:
            rows.append((int(m.group(1)), m.group(2).strip()))
        elif rows:
            # continuation of previous line
            idx, prev = rows[-1]
            rows[-1] = (idx, prev + " " + line)
        else:
            rows.append((len(rows) + 1, line))
    if len(rows) >= expected:
        rows.sort(key=lambda x: x[0])
        return [t for _, t in rows[:expected]]
    # fallback: non-numbered lines
    plain = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(plain) == expected:
        return plain
    raise ValueError(
        f"AI returned {len(rows) or len(plain)} lines, expected {expected}. "
        f"Raw tail: {text[-200:]!r}"
    )


def validate_romanized(text: str) -> bool:
    t = text.strip()
    if not t:
        return True
    if _NON_LATIN.search(t):
        return False
    return bool(_LATIN_OK.match(t))


def romanize_lrc_content_ai(
    content: str,
    *,
    model: str = DEFAULT_MODEL,
    batch_size: int | None = None,
    delay_seconds: float = 4.5,
    max_lines: int | None = None,
    client=None,
) -> tuple[str, list[dict]]:
    """
    Romanize LRC via AI in batches. Returns (new_content, log entries per batch).

    batch_size: None = one request for all non-Latin lines in the file (recommended).
    max_lines: cap for experiments (None = entire file).
    """
    parsed = _parse_lyric_lines(content)
    if max_lines is not None:
        parsed = parsed[:max_lines]
    if not parsed:
        return content, []

    if client is None:
        client = _get_client()

    romanized_by_index: dict[int, str] = {}
    log: list[dict] = []
    chunk = batch_size if batch_size is not None else len(parsed)

    for start in range(0, len(parsed), chunk):
        batch = parsed[start : start + chunk]
        texts = [b.lyric_text for b in batch]
        try:
            results = romanize_lines_ai(texts, model=model, client=client)
        except Exception as exc:
            log.append({"batch": start, "error": str(exc), "count": len(batch)})
            raise

        for item, new_text in zip(batch, results, strict=True):
            if not validate_romanized(new_text):
                log.append(
                    {
                        "index": item.index,
                        "warning": "non-latin or odd chars in AI output",
                        "text": new_text[:80],
                    }
                )
            romanized_by_index[item.index] = new_text

        log.append({"batch": start, "ok": len(batch)})
        if start + chunk < len(parsed) and delay_seconds > 0:
            time.sleep(delay_seconds)

    out_lines = content.splitlines()
    for item in parsed:
        if item.index not in romanized_by_index:
            continue
        new_lyric = romanized_by_index[item.index]
        if item.timestamps:
            rebuilt = "".join(item.timestamps) + " " + new_lyric
        else:
            rebuilt = new_lyric
        # preserve leading whitespace from original
        prefix = item.raw_line[: len(item.raw_line) - len(item.raw_line.lstrip())]
        out_lines[item.index] = prefix + rebuilt

    return "\n".join(out_lines), log


def romanize_lrc_file_ai(
    path: str,
    *,
    model: str = DEFAULT_MODEL,
    dry_run: bool = False,
    batch_size: int | None = None,
) -> dict:
    """Romanize an on-disk .lrc via AI; overwrites the file unless dry_run."""
    with open(path, encoding="utf-8") as f:
        original = f.read()

    from music_manager.lyrics_romanize import (
        ensure_ai_romanization_marker,
        has_ai_romanization_marker,
        lrc_needs_romanization,
    )

    if has_ai_romanization_marker(original):
        return {
            "path": path,
            "modified": False,
            "skipped": "already_ai_marked",
            "changed_lines": 0,
        }

    if not lrc_needs_romanization(original):
        return {
            "path": path,
            "modified": False,
            "skipped": "below_indic_threshold",
            "changed_lines": 0,
        }

    romanized, log = romanize_lrc_content_ai(
        original, model=model, batch_size=batch_size, max_lines=None
    )
    romanized = ensure_ai_romanization_marker(romanized)
    modified = romanized != original
    if modified and not dry_run:
        with open(path, "w", encoding="utf-8") as f:
            f.write(romanized)
            if not romanized.endswith("\n") and original.endswith("\n"):
                f.write("\n")

    changed = sum(
        1
        for a, b in zip(original.splitlines(), romanized.splitlines(), strict=False)
        if a != b
    )
    return {
        "path": path,
        "modified": modified,
        "changed_lines": changed,
        "log": log,
    }
