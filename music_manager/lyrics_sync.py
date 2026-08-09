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
    # Stage on the same filesystem as dest so os.replace cannot hit EXDEV
    # (e.g. /tmp → /mnt/hdd).
    dest_dir = os.path.dirname(os.path.abspath(dest_m4a)) or "."
    tmp_dir = tempfile.mkdtemp(prefix=".mm-audio-", dir=dest_dir)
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


def _lrc_has_timestamps(content: str) -> bool:
    first, _ = lrc_time_bounds(content)
    return first is not None


def _empty_repair_summary() -> dict:
    return {
        "results": [],
        "ok": 0,
        "offset": 0,
        "redownloaded": 0,
        "flagged": 0,
        "redownload_failed": 0,
        "romanize_failed": 0,
        "skipped_no_lrc": 0,
        "selected": 0,
    }


def _repair_one_track(
    track,
    collection_dir: str,
    *,
    dry_run: bool = False,
    redownload: bool = False,
    use_asr: bool = False,
    backup: bool = False,
) -> dict:
    from music_manager.database import (
        _resolve_sidecar_lrc_path,
        _resolve_source_audio_path,
        _romanize_one_lrc,
    )
    from music_manager.metadata import embed_lyrics_only, fetch_lyrics, parse_track_query

    query = track["query"]
    title = track["title"]
    album = track["album"]
    file_path = track["file_path"]
    artist, parsed_title = parse_track_query(query)
    title = title or parsed_title

    audio_path = _resolve_source_audio_path(collection_dir, file_path, query, title)
    if not audio_path:
        return {
            "query": query,
            "status": "flagged",
            "delta": None,
            "notes": "audio file not found",
        }

    lrc_path = _resolve_sidecar_lrc_path(collection_dir, file_path, query, title)
    if not lrc_path:
        return {
            "query": query,
            "status": "skipped_no_lrc",
            "delta": None,
            "notes": "no sidecar .lrc",
        }

    try:
        with open(lrc_path, encoding="utf-8") as handle:
            lrc_content = handle.read()
    except OSError as exc:
        return {
            "query": query,
            "status": "flagged",
            "delta": None,
            "notes": str(exc),
        }

    if not _lrc_has_timestamps(lrc_content):
        return {
            "query": query,
            "status": "skipped_no_lrc",
            "delta": None,
            "notes": "no timed lyrics",
        }

    had_ai_marker = False
    try:
        from music_manager.lyrics_romanize import has_ai_romanization_marker

        had_ai_marker = has_ai_romanization_marker(lrc_content)
    except Exception:
        had_ai_marker = False

    file_d = probe_audio_duration(audio_path)
    ref = resolve_expected_duration(artist, title, album)
    kind, delta = compute_offset(
        file_d,
        ref,
        lrc_content,
        audio_path=audio_path,
        use_asr=use_asr,
    )

    notes: str | None = None
    status: str

    if kind == "ok":
        status = "ok"
    elif kind == "wrong_cut" and not redownload:
        status = "flagged"
        notes = "needs --redownload"
    elif kind == "offset" and delta:
        if not dry_run:
            apply_lrc_offset(
                lrc_path,
                audio_path,
                delta,
                backup=backup,
                dry_run=False,
            )
        status = "offset"
    elif kind == "low_confidence":
        status = "flagged"
        notes = "low confidence sync"
    else:
        status = "flagged"
        notes = kind

    needs_redownload = redownload and (
        kind == "wrong_cut" or status == "flagged"
    )
    if needs_redownload:
        if dry_run:
            status = "redownloaded"
            notes = "dry_run: would redownload"
        else:
            import tempfile

            from music_manager.downloader import download_track_audio

            fd, temp_path = tempfile.mkstemp(suffix=".m4a", prefix="mm-repair-")
            os.close(fd)
            try:
                ok, err = download_track_audio(
                    artist,
                    title,
                    album,
                    temp_path,
                )
                if not ok:
                    return {
                        "query": query,
                        "status": "redownload_failed",
                        "delta": delta,
                        "notes": err or "download failed",
                    }

                new_d = probe_audio_duration(temp_path)
                lyrics_text, lyrics_source = fetch_lyrics(
                    artist,
                    title,
                    album,
                    target_duration=new_d,
                )
                if not lyrics_text or lyrics_source != "synced":
                    return {
                        "query": query,
                        "status": "redownload_failed",
                        "delta": delta,
                        "notes": "no synced lyrics after redownload",
                    }

                replace_audio_keep_tags(audio_path, temp_path)
                with open(lrc_path, "w", encoding="utf-8") as handle:
                    handle.write(lyrics_text)
                embed_lyrics_only(audio_path, lyrics_text)
                if had_ai_marker:
                    romanize_outcome = _romanize_one_lrc(
                        lrc_path,
                        dry_run=False,
                        backup=backup,
                    )
                    if not romanize_outcome.get("ok"):
                        return {
                            "query": query,
                            "status": "romanize_failed",
                            "delta": delta,
                            "notes": romanize_outcome.get("reason"),
                        }
                with open(lrc_path, encoding="utf-8") as handle:
                    lrc_content = handle.read()
                new_ref = resolve_expected_duration(artist, title, album)
                kind2, delta2 = compute_offset(
                    new_d,
                    new_ref,
                    lrc_content,
                    audio_path=audio_path,
                    use_asr=use_asr,
                )
                if kind2 == "offset" and delta2:
                    apply_lrc_offset(
                        lrc_path,
                        audio_path,
                        delta2,
                        backup=backup,
                        dry_run=False,
                    )
                    delta = delta2
                status = "redownloaded"
            finally:
                if os.path.exists(temp_path):
                    os.remove(temp_path)

    return {
        "query": query,
        "status": status,
        "delta": delta,
        "notes": notes,
    }


def repair_collection_lyrics(
    name: str,
    *,
    is_playlist: bool = False,
    track_fragments: list[str] | None = None,
    dry_run: bool = False,
    redownload: bool = False,
    use_asr: bool = False,
    backup: bool = False,
    threads: int = 1,
    progress_callback=None,
) -> dict:
    """Scan a collection and repair lyrics sync (offset / optional redownload)."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import threading

    from music_manager.database import (
        _tracks_match_selection,
        get_collection_dir,
        get_db_connection,
        init_db,
    )

    def _report(current, total, query, event):
        if progress_callback:
            progress_callback(current, total, query, event)

    init_db()
    collection_dir = get_collection_dir(name, is_playlist=is_playlist)
    if not os.path.isdir(collection_dir):
        raise FileNotFoundError(f"Collection directory not found: {collection_dir}")

    results = _empty_repair_summary()

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id FROM artists WHERE name = ? AND is_playlist = ?",
            (name, 1 if is_playlist else 0),
        )
        row = cursor.fetchone()
        if not row:
            raise LookupError(f"Collection '{name}' not found in the database.")

        cursor.execute(
            "SELECT id, query, title, album, file_path, status FROM tracks WHERE artist_id = ?",
            (row["id"],),
        )
        tracks = cursor.fetchall()

    def _eligible(track):
        if track["status"] != "completed" or not track["file_path"]:
            return False
        if track_fragments:
            return _tracks_match_selection(track, track_fragments)
        return True

    selected = [track for track in tracks if _eligible(track)]
    results["selected"] = len(selected)
    total = len(selected)
    _report(0, total, "", "init")

    def _record(outcome):
        results["results"].append(outcome)
        status = outcome["status"]
        if status in results:
            results[status] += 1

    workers = max(1, threads)
    use_parallel = workers > 1 and not dry_run and total > 1

    repair_kwargs = {
        "dry_run": dry_run,
        "redownload": redownload,
        "use_asr": use_asr,
        "backup": backup,
    }

    if not use_parallel:
        for index, track in enumerate(selected, 1):
            _report(index, total, track["query"], "start")
            outcome = _repair_one_track(track, collection_dir, **repair_kwargs)
            _record(outcome)
            _report(index, total, outcome["query"], outcome["status"])
        return results

    progress_lock = threading.Lock()
    completed = 0

    def _handle(outcome):
        nonlocal completed
        with progress_lock:
            completed += 1
            _record(outcome)
            _report(completed, total, outcome["query"], outcome["status"])

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [
            executor.submit(_repair_one_track, track, collection_dir, **repair_kwargs)
            for track in selected
        ]
        for future in as_completed(futures):
            _handle(future.result())

    return results
