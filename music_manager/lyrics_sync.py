"""Duration-aware lyrics selection and sync repair helpers."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from typing import Literal

from mutagen.mp4 import MP4

LyricsSource = Literal["synced", "plain"]
ShiftKind = Literal["ok", "offset", "wrong_cut", "low_confidence", "no_lrc"]

OK_THRESHOLD_S = 5.0
OFFSET_MAX_S = 12.0
YT_DURATION_TOLERANCE_S = 8.0

_TS_RE = re.compile(
    r"\[(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\]"
)
_LINE_RE = re.compile(
    r"^((?:\[\d{1,2}:\d{2}(?:\.\d{1,3})?\])+)\s*(.*)$"
)


def parse_lrc_timestamp(ts: str) -> float | None:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?", ts.strip())
    if not m:
        return None
    mins, secs, frac = int(m.group(1)), int(m.group(2)), m.group(3) or "0"
    frac = frac.ljust(3, "0")[:3]
    return mins * 60 + secs + int(frac) / 1000.0


def format_lrc_timestamp(seconds: float) -> str:
    if seconds < 0:
        seconds = 0.0
    mins = int(seconds // 60)
    rem = seconds - mins * 60
    whole = int(rem)
    hundredths = int(round((rem - whole) * 100))
    if hundredths == 100:
        whole += 1
        hundredths = 0
    if whole == 60:
        mins += 1
        whole = 0
    return f"{mins:02d}:{whole:02d}.{hundredths:02d}"


def shift_lrc_content(content: str, delta_s: float) -> str:
    out_lines: list[str] = []
    for line in content.splitlines():
        m = _LINE_RE.match(line)
        if not m:
            out_lines.append(line)
            continue
        stamps, text = m.group(1), m.group(2)
        new_stamps: list[str] = []
        drop = False
        for sm in _TS_RE.finditer(stamps):
            raw = sm.group(0)[1:-1]
            t = parse_lrc_timestamp(raw)
            if t is None:
                continue
            nt = t + delta_s
            if nt < 0:
                drop = True
                break
            new_stamps.append(f"[{format_lrc_timestamp(nt)}]")
        if drop or not new_stamps:
            continue
        out_lines.append("".join(new_stamps) + (f" {text}" if text else ""))
    return "\n".join(out_lines) + ("\n" if content.endswith("\n") else "")


def apply_lrc_offset(
    lrc_path: str,
    m4a_path: str,
    delta_s: float,
    *,
    backup: bool = False,
    dry_run: bool = False,
) -> str:
    with open(lrc_path, encoding="utf-8") as f:
        original = f.read()
    updated = shift_lrc_content(original, delta_s)
    if dry_run:
        return updated
    if backup:
        bak = lrc_path + ".bak"
        if not os.path.exists(bak):
            shutil.copy2(lrc_path, bak)
    with open(lrc_path, "w", encoding="utf-8") as f:
        f.write(updated)
    if os.path.isfile(m4a_path):
        from music_manager.metadata import embed_lyrics_only

        embed_lyrics_only(m4a_path, updated)
    return updated


def replace_audio_keep_tags(dest_m4a: str, new_audio_m4a: str) -> None:
    """Replace audio bitstream in dest with new file's audio; keep dest tags."""
    import tempfile

    dest = MP4(dest_m4a)
    tags = dest.tags
    tag_snapshot = {k: tags[k] for k in list(tags.keys())} if tags else {}
    tmp_dir = tempfile.mkdtemp(prefix="mm-audio-")
    try:
        staged = os.path.join(tmp_dir, "new.m4a")
        shutil.copy2(new_audio_m4a, staged)
        new_audio = MP4(staged)
        if new_audio.tags is None:
            new_audio.add_tags()
        else:
            new_audio.tags.clear()
        for k, v in tag_snapshot.items():
            new_audio[k] = v
        new_audio.save()
        os.replace(staged, dest_m4a)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def pick_lyrics_from_results(
    results: list, target_duration: float | None
) -> tuple[str | None, LyricsSource | None]:
    if not results:
        return None, None
    synced_rows = [r for r in results if r.get("syncedLyrics")]
    if target_duration is not None and synced_rows:
        with_dur = []
        without_dur = []
        for r in synced_rows:
            d = r.get("duration")
            try:
                d_f = float(d) if d is not None else None
            except (TypeError, ValueError):
                d_f = None
            if d_f is not None:
                with_dur.append((abs(d_f - target_duration), r))
            else:
                without_dur.append(r)
        if with_dur:
            with_dur.sort(key=lambda x: x[0])
            return with_dur[0][1]["syncedLyrics"], "synced"
        return synced_rows[0]["syncedLyrics"], "synced"
    plain_fallback = None
    for r in results:
        if r.get("syncedLyrics"):
            return r["syncedLyrics"], "synced"
        if r.get("plainLyrics") and plain_fallback is None:
            plain_fallback = r["plainLyrics"]
    if plain_fallback:
        return plain_fallback, "plain"
    return None, None


def classify_sync(
    file_duration: float | None,
    reference_duration: float | None,
    first_lrc_s: float | None,
    last_lrc_s: float | None,
) -> tuple[ShiftKind, float | None]:
    if file_duration is None:
        return "low_confidence", None
    if reference_duration is None:
        # Heuristic from LRC span only
        if first_lrc_s is None:
            return "no_lrc", None
        if first_lrc_s > OK_THRESHOLD_S and last_lrc_s and last_lrc_s < file_duration + OK_THRESHOLD_S:
            return "low_confidence", None
        return "low_confidence", None
    delta = file_duration - reference_duration
    ad = abs(delta)
    if ad <= OK_THRESHOLD_S:
        return "ok", 0.0
    if ad <= OFFSET_MAX_S:
        return "offset", delta
    return "wrong_cut", delta


def lrc_time_bounds(content: str) -> tuple[float | None, float | None]:
    times: list[float] = []
    for sm in _TS_RE.finditer(content):
        raw = sm.group(0)[1:-1]
        t = parse_lrc_timestamp(raw)
        if t is not None:
            times.append(t)
    if not times:
        return None, None
    return min(times), max(times)


def first_timed_lyric_text(content: str) -> str | None:
    for line in content.splitlines():
        m = _LINE_RE.match(line)
        if not m:
            continue
        text = (m.group(2) or "").strip()
        if text:
            return text
    return None


def probe_audio_duration(path: str) -> float | None:
    if not path or not os.path.isfile(path):
        return None
    try:
        audio = MP4(path)
        if audio.info and getattr(audio.info, "length", None):
            return float(audio.info.length)
    except Exception:
        pass
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                path,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return float(proc.stdout.strip())
    except Exception:
        return None
    return None


def itunes_duration_seconds(match: dict | None) -> float | None:
    if not match:
        return None
    ms = match.get("trackTimeMillis")
    try:
        return float(ms) / 1000.0 if ms is not None else None
    except (TypeError, ValueError):
        return None


def compute_offset(
    file_duration: float | None,
    reference_duration: float | None,
    lrc_content: str,
    *,
    audio_path: str | None = None,
    use_asr: bool = False,
) -> tuple[ShiftKind, float | None]:
    first, last = lrc_time_bounds(lrc_content)
    kind, delta = classify_sync(file_duration, reference_duration, first, last)
    if kind in ("ok", "offset", "wrong_cut") and kind != "low_confidence":
        return kind, delta
    if use_asr and audio_path and first is not None:
        from music_manager.lyrics_sync_asr import find_first_line_offset

        text = first_timed_lyric_text(lrc_content)
        if not text:
            return "low_confidence", None
        asr_delta = find_first_line_offset(
            audio_path, text, lrc_first_time=first
        )
        if asr_delta is None:
            return "low_confidence", None
        return "offset", asr_delta
    return kind, delta


def resolve_expected_duration(artist, title, album=None) -> float | None:
    from music_manager.metadata import _lrclib_search_results, resolve_itunes_metadata

    match = None
    try:
        match = resolve_itunes_metadata(artist, title, album)
    except Exception:
        match = None
    d = itunes_duration_seconds(match)
    if d is not None:
        return d
    results = _lrclib_search_results(artist, title, album)
    best = None
    for r in results:
        try:
            rd = float(r["duration"]) if r.get("duration") is not None else None
        except (TypeError, ValueError):
            rd = None
        if rd is not None and (best is None or True):
            if r.get("syncedLyrics"):
                return rd
            if best is None:
                best = rd
    return best
