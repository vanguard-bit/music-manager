"""
Romanize synced LRC text: native Indic scripts → plain Latin (Velthuis-style).

Backends (in order per run):
  1. Aksharamukha → Velthuis (Tamil/Telugu/etc. and best overall quality)
  2. indic-transliteration → Velthuis, then cleaned Harvard-Kyoto fallback
  3. Optional informal pass for Devanagari (Hindi sing-along: tum, hi, na…)

Install: pip install -e ".[romanize]"
"""

from __future__ import annotations

import re
from typing import Callable

_LRC_TIMESTAMP = re.compile(r"(\[\d{1,2}:\d{2}(?:\.\d{2,3})?\])")
_NON_LATIN_LETTER = re.compile(r"[^\x00-\x7F]")
_LATIN_LETTER = re.compile(r"[A-Za-z]")

_SCRIPT_RANGES: list[tuple[int, int, str]] = [
    (0x0900, 0x097F, "devanagari"),
    (0x0980, 0x09FF, "bengali"),
    (0x0A00, 0x0A7F, "gurmukhi"),
    (0x0A80, 0x0AFF, "gujarati"),
    (0x0B00, 0x0B7F, "oriya"),
    (0x0B80, 0x0BFF, "tamil"),
    (0x0C00, 0x0C7F, "telugu"),
    (0x0C80, 0x0CFF, "kannada"),
    (0x0D00, 0x0D7F, "malayalam"),
]

# Aksharamukha script names (Velthuis target).
_AKSHARA_SOURCE: dict[str, str] = {
    "devanagari": "Devanagari",
    "bengali": "Bengali",
    "gurmukhi": "Gurmukhi",
    "gujarati": "Gujarati",
    "oriya": "Oriya",
    "tamil": "Tamil",
    "telugu": "Telugu",
    "kannada": "Kannada",
    "malayalam": "Malayalam",
}

# Scripts where indic-transliteration Velthuis is unreliable — prefer Aksharamukha.
_AKSHARA_PREFERRED = frozenset(
    {"tamil", "telugu", "kannada", "malayalam", "bengali", "gujarati", "oriya"}
)

_INFORMAL_HINDI_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\btuma\b", re.I), "tum"),
    (re.compile(r"\bhii\b", re.I), "hi"),
    (re.compile(r"\bhuu~?m\b", re.I), "hun"),
    (re.compile(r"\bhuum\b", re.I), "hun"),
    (re.compile(r"\bhuu\b", re.I), "hu"),
    (re.compile(r"\bkaa\b", re.I), "ka"),
    (re.compile(r"\bjaao\b", re.I), "jao"),
]

_aksharamukha_importable: bool | None = None

# File-level gate: only romanize when Indic letters exceed this share of all letters.
DEFAULT_MIN_INDIC_RATIO = 0.20

_LRC_TAG_LINE = re.compile(r"^\[[a-z]+:", re.I)

AI_ROMANIZATION_MARKER = (
    "[by:music-manager — AI-romanized; may not match original lyrics]"
)
AI_ROMANIZATION_MARKER_ID = "AI-romanized"


def _is_indic_letter(ch: str) -> bool:
    if not ch.isalpha():
        return False
    o = ord(ch)
    for lo, hi, _ in _SCRIPT_RANGES:
        if lo <= o <= hi:
            return True
    return False


def _has_indic_letters(text: str) -> bool:
    """True if any letter is in a supported Indic Unicode block."""
    for ch in text:
        if _is_indic_letter(ch):
            return True
    return False


def indic_letter_ratio(text: str) -> float:
    """Share of alphabetic characters that are in Indic script blocks (0.0–1.0)."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    indic = sum(1 for c in letters if _is_indic_letter(c))
    return indic / len(letters)


def has_ai_romanization_marker(text: str) -> bool:
    """True if this file was already marked as AI-romanized by music-manager."""
    return AI_ROMANIZATION_MARKER_ID in text or "[by:music-manager" in text.lower()


def ensure_ai_romanization_marker(content: str) -> str:
    """Insert the AI disclaimer [by:…] tag once, after existing metadata tags."""
    if has_ai_romanization_marker(content):
        return content

    lines = content.splitlines()
    insert_at = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if _LRC_TAG_LINE.match(stripped) and AI_ROMANIZATION_MARKER_ID not in stripped:
            insert_at = i + 1
        elif stripped and not stripped.startswith("["):
            break

    lines.insert(insert_at, AI_ROMANIZATION_MARKER)
    return "\n".join(lines)


def lrc_needs_romanization(
    text: str,
    *,
    min_indic_ratio: float = DEFAULT_MIN_INDIC_RATIO,
) -> bool:
    """
    True if this LRC should be romanized (library / collection selection).

    Requires more than ``min_indic_ratio`` (default 20%) of letters to be Indic script.
    Skips plain English, already-ASCII romanized lyrics, and files with a few Indic lines.
    Does not treat smart quotes or Latin-1 (café) as Indic.
    """
    if has_ai_romanization_marker(text):
        return False
    return indic_letter_ratio(text) > min_indic_ratio


def _needs_romanization(text: str) -> bool:
    """True if text has any non-ASCII (used when romanizing line runs)."""
    return bool(_NON_LATIN_LETTER.search(text))


def _is_mostly_latin(text: str, *, threshold: float = 0.85) -> bool:
    """Skip runs that are already romanized (e.g. some LRCLIB entries)."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return True
    latin = sum(1 for c in letters if c.isascii() and c.isalpha())
    return (latin / len(letters)) >= threshold


def _detect_script_key(text: str) -> str | None:
    counts: dict[str, int] = {}
    for ch in text:
        if ord(ch) < 128:
            continue
        o = ord(ch)
        for lo, hi, name in _SCRIPT_RANGES:
            if lo <= o <= hi:
                counts[name] = counts.get(name, 0) + 1
                break
    if not counts:
        return None
    return max(counts, key=counts.get)


def _aksharamukha_available() -> bool:
    global _aksharamukha_importable
    if _aksharamukha_importable is not None:
        return _aksharamukha_importable
    try:
        from aksharamukha import transliterate as _  # noqa: F401

        _aksharamukha_importable = True
    except ImportError:
        _aksharamukha_importable = False
    return _aksharamukha_importable


def _romanize_aksharamukha(script_key: str, text: str) -> str | None:
    if script_key not in _AKSHARA_SOURCE:
        return None
    if script_key not in _AKSHARA_PREFERRED and not _aksharamukha_available():
        pass  # still try for devanagari when available
    if not _aksharamukha_available():
        return None
    from aksharamukha import transliterate as ak_trans

    try:
        return ak_trans.process(_AKSHARA_SOURCE[script_key], "Velthuis", text)
    except Exception:
        return None


def _cleanup_latin(text: str) -> str:
    """Normalize romanized output for lyric readability."""
    text = text.lower()
    text = text.replace("~", "")
    # Velthuis anusvara / nasal markers
    text = re.sub(r"\.m\b", "m", text)
    text = re.sub(r"\.n\b", "n", text)
    # Velthuis retroflex / special consonants: maa_ri.tu → maaritu
    text = re.sub(r"\.([a-z])", r"\1", text)
    text = re.sub(r"(?<=[a-z])_(?=[a-z])", "", text)
    # HK-style trailing nukta digit
    text = re.sub(r"([a-z])2\b", r"\1", text)
    # Tamil Velthuis: naa_n → naan (common expectation)
    text = re.sub(r"aa_n\b", "naan", text)
    return text


def _romanize_indic(script_key: str, text: str) -> str:
    from indic_transliteration import sanscript
    from indic_transliteration.sanscript import transliterate

    source_map = {
        "devanagari": sanscript.DEVANAGARI,
        "bengali": sanscript.BENGALI,
        "gurmukhi": sanscript.GURMUKHI,
        "gujarati": sanscript.GUJARATI,
        "oriya": sanscript.ORIYA,
        "tamil": sanscript.TAMIL,
        "telugu": sanscript.TELUGU,
        "kannada": sanscript.KANNADA,
        "malayalam": sanscript.MALAYALAM,
    }
    src = source_map.get(script_key)
    if not src:
        return text
    try:
        return _cleanup_latin(transliterate(text, src, sanscript.VELTHUIS))
    except Exception:
        try:
            return _cleanup_latin(transliterate(text, src, sanscript.HK))
        except Exception:
            return text


def _informal_hindi(text: str) -> str:
    for pattern, repl in _INFORMAL_HINDI_PATTERNS:
        text = pattern.sub(repl, text)
    return text


def _romanize_run(text: str, script_key: str, *, informal_hindi: bool = True) -> str:
    if _is_mostly_latin(text):
        return text

    out = _romanize_aksharamukha(script_key, text)
    if out is None:
        out = _romanize_indic(script_key, text)
    else:
        out = _cleanup_latin(out)

    if informal_hindi and script_key == "devanagari":
        out = _informal_hindi(out)
    return out


def romanize_text(
    text: str,
    *,
    transliterate_fn: Callable[[str, str], str] | None = None,
    informal_hindi: bool = True,
) -> str:
    """Romanize contiguous non-Latin runs; leave ASCII/Latin segments unchanged."""
    if not text or not _needs_romanization(text):
        return text

    if transliterate_fn is not None:
        # Legacy/test hook: fn(run, script_key)
        out: list[str] = []
        last = 0
        for match in re.finditer(r"[^\x00-\x7F]+", text):
            out.append(text[last : match.start()])
            run = match.group()
            key = _detect_script_key(run) or "devanagari"
            out.append(transliterate_fn(run, key))
            last = match.end()
        out.append(text[last:])
        return "".join(out)

    out_parts: list[str] = []
    last = 0
    for match in re.finditer(r"[^\x00-\x7F]+", text):
        out_parts.append(text[last : match.start()])
        run = match.group()
        script_key = _detect_script_key(run) or "devanagari"
        out_parts.append(_romanize_run(run, script_key, informal_hindi=informal_hindi))
        last = match.end()
    out_parts.append(text[last:])
    return "".join(out_parts)


def romanize_lrc_line(
    line: str,
    *,
    transliterate_fn: Callable[[str, str], str] | None = None,
    informal_hindi: bool = True,
) -> str:
    """Romanize one LRC line, preserving all [mm:ss.xx] timestamps."""
    if not line.strip():
        return line
    stripped = line.strip()
    if re.match(r"^\[(?:ar|al|ti|by|offset|length|re|ve|lang):", stripped, re.I):
        return line

    pieces = _LRC_TIMESTAMP.split(line)
    if len(pieces) == 1:
        prefix = ""
        if line.startswith(("\t", " ")):
            prefix = line[: len(line) - len(line.lstrip())]
        return prefix + romanize_text(
            line.lstrip(),
            transliterate_fn=transliterate_fn,
            informal_hindi=informal_hindi,
        )

    result: list[str] = []
    for piece in pieces:
        if not piece:
            continue
        if piece.startswith("[") and _LRC_TIMESTAMP.fullmatch(piece):
            result.append(piece)
        else:
            result.append(
                romanize_text(
                    piece,
                    transliterate_fn=transliterate_fn,
                    informal_hindi=informal_hindi,
                )
            )
    return "".join(result)


def romanize_lrc_content(
    content: str,
    *,
    transliterate_fn: Callable | None = None,
    informal_hindi: bool = True,
) -> str:
    lines = content.splitlines()
    return "\n".join(
        romanize_lrc_line(
            line,
            transliterate_fn=transliterate_fn,
            informal_hindi=informal_hindi,
        )
        for line in lines
    )


def romanize_lrc_file(
    path: str,
    *,
    output_path: str | None = None,
    in_place: bool = False,
    dry_run: bool = False,
    informal_hindi: bool = True,
) -> dict:
    """Read LRC, romanize, optionally write."""
    with open(path, encoding="utf-8") as f:
        original = f.read()

    romanized = romanize_lrc_content(original, informal_hindi=informal_hindi)
    changed = sum(
        1
        for a, b in zip(original.splitlines(), romanized.splitlines(), strict=False)
        if a != b
    )
    if len(original.splitlines()) != len(romanized.splitlines()):
        changed = max(changed, 1)

    samples: list[tuple[str, str]] = []
    for a, b in zip(original.splitlines(), romanized.splitlines()):
        if a != b and len(samples) < 5:
            samples.append((a, b))

    dest = output_path
    if in_place:
        dest = path
    if not dry_run and dest and romanized != original:
        with open(dest, "w", encoding="utf-8") as f:
            f.write(romanized)
            if not romanized.endswith("\n") and original.endswith("\n"):
                f.write("\n")

    return {
        "path": path,
        "output_path": dest if not dry_run else None,
        "changed_lines": changed,
        "modified": romanized != original,
        "samples": samples,
    }
