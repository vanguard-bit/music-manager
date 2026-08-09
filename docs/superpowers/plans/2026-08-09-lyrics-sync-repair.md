# Lyrics Sync Harden + Repair Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Always-on duration-aware YouTube + LRCLIB matching during `sync`, plus a `repair-lyrics` CLI that offsets (and optionally ASR-aligns / audio-only redownloads) existing drifted tracks while preserving album art and metadata.

**Architecture:** New shared module `music_manager/lyrics_sync.py` owns duration probing, LRCLIB duration picking, LRC timestamp shifting, mismatch classification, audio-preserve replace, and collection repair orchestration. `downloader.py` and `metadata.py` call into it; optional ASR lives in `lyrics_sync_asr.py` behind the `lyrics-repair` extra. CLI adds `repair-lyrics`.

**Tech Stack:** Python 3.11+, mutagen, yt-dlp, ffprobe (system), optional faster-whisper, pytest, Rich CLI (existing).

## Global Constraints

- Spec: `docs/superpowers/specs/2026-08-09-lyrics-sync-repair-design.md`
- Thresholds: OK ≤5s; offset band ~5–12s; wrong-cut >12s; YT reject >~8s
- `repair-lyrics` defaults: detect + duration offset only; `--redownload` / `--asr` / `--backup` opt-in
- Redownload must preserve cover + non-lyrics tags (no full `re-embed` wipe)
- Timestamps rewritten in `.lrc` body (not `[offset:]` alone)
- No real Whisper/YouTube network calls in CI tests
- Do not push; commit per task locally

---

## File Structure

| File | Role |
|------|------|
| `music_manager/lyrics_sync.py` | Core: constants, LRC shift, LRCLIB pick, classify, duration probe, replace audio, repair orchestration |
| `music_manager/lyrics_sync_asr.py` | Optional Whisper first-line align (`faster-whisper`) |
| `test/test_lyrics_sync.py` | Unit tests for core + classify + replace + CLI dry-run helpers |
| `test/test_lyrics_sync_asr.py` | ASR tests with mocked Whisper |
| `music_manager/metadata.py` | `fetch_lyrics(..., target_duration=...)`; use duration picker |
| `music_manager/downloader.py` | Duration-filtered YT search/download |
| `music_manager/cli.py` | `repair-lyrics` subcommand |
| `pyproject.toml` | `[project.optional-dependencies] lyrics-repair` |
| `docs/metadata-and-lyrics.md` | Document harden + repair |
| `docs/cli-reference.md` | `repair-lyrics` entry |
| `README.md` | One-line feature note |

---

### Task 1: Core LRC shift + LRCLIB duration pick + classify

**Files:**
- Create: `music_manager/lyrics_sync.py`
- Create: `test/test_lyrics_sync.py`

**Interfaces:**
- Produces:
  - `OK_THRESHOLD_S = 5.0`
  - `OFFSET_MAX_S = 12.0`
  - `YT_DURATION_TOLERANCE_S = 8.0`
  - `ShiftKind = Literal["ok", "offset", "wrong_cut", "low_confidence", "no_lrc"]`
  - `parse_lrc_timestamp(ts: str) -> float | None`
  - `format_lrc_timestamp(seconds: float) -> str`
  - `shift_lrc_content(content: str, delta_s: float) -> str` — drop lines that go negative; preserve non-timed lines
  - `pick_lyrics_from_results(results: list, target_duration: float | None) -> tuple[str | None, LyricsSource | None]`
  - `classify_sync(file_duration: float | None, reference_duration: float | None, first_lrc_s: float | None, last_lrc_s: float | None) -> tuple[ShiftKind, float | None]` — returns `(kind, suggested_delta)` where delta is `file − reference` when usable

- [ ] **Step 1: Write the failing tests**

Create `test/test_lyrics_sync.py`:

```python
from music_manager.lyrics_sync import (
    classify_sync,
    format_lrc_timestamp,
    parse_lrc_timestamp,
    pick_lyrics_from_results,
    shift_lrc_content,
)


def test_parse_and_format_roundtrip():
    assert parse_lrc_timestamp("01:02.50") == 62.5
    assert format_lrc_timestamp(62.5) == "01:02.50"


def test_shift_lrc_content_drops_negative_and_keeps_meta():
    src = "[ar:Test]\n[00:02.00] hello\n[00:10.00] world\n"
    out = shift_lrc_content(src, -3.0)
    assert "[ar:Test]" in out
    assert "hello" not in out  # would be -1.0
    assert "[00:07.00] world" in out


def test_pick_lyrics_prefers_closest_duration_synced():
    results = [
        {"duration": 200, "syncedLyrics": "[00:01.00] a\n", "plainLyrics": None},
        {"duration": 180, "syncedLyrics": "[00:01.00] b\n", "plainLyrics": None},
        {"duration": 181, "plainLyrics": "plain only"},
    ]
    text, source = pick_lyrics_from_results(results, target_duration=179.0)
    assert source == "synced"
    assert text.startswith("[00:01.00] b")


def test_pick_lyrics_falls_back_first_synced_without_duration():
    results = [
        {"syncedLyrics": "[00:01.00] first\n"},
        {"duration": 180, "syncedLyrics": "[00:01.00] second\n"},
    ]
    text, source = pick_lyrics_from_results(results, target_duration=None)
    assert text.startswith("[00:01.00] first")
    assert source == "synced"


def test_classify_ok_offset_wrong_cut():
    assert classify_sync(180.0, 179.0, 5.0, 170.0)[0] == "ok"
    kind, delta = classify_sync(190.0, 180.0, 15.0, 185.0)
    assert kind == "offset"
    assert delta == 10.0
    assert classify_sync(210.0, 180.0, 30.0, 200.0)[0] == "wrong_cut"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /mnt/hdd/music-manager && .venv/bin/pytest test/test_lyrics_sync.py -v`  
Expected: FAIL (module not found) or import error.

- [ ] **Step 3: Implement minimal `lyrics_sync.py`**

```python
"""Duration-aware lyrics selection and sync repair helpers."""
from __future__ import annotations

import re
from typing import Literal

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
```

Fix `shift_lrc_content` so the empty `for ts in _TS_RE.findall` stub is removed (use only `finditer` as shown). Keep the function coherent.

Also add helpers used by later tasks:

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest test/test_lyrics_sync.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add music_manager/lyrics_sync.py test/test_lyrics_sync.py
git commit -m "$(cat <<'EOF'
feat: add lyrics_sync core for duration pick, LRC shift, classify

EOF
)"
```

---

### Task 2: Wire `fetch_lyrics` to duration-aware pick

**Files:**
- Modify: `music_manager/metadata.py` (`_pick_lyrics_from_results`, `fetch_lyrics`, `embed_m4a_metadata`)
- Modify: `test/test_metadata.py` (add duration-pick cases; update any mocks of `_pick_lyrics_from_results`)

**Interfaces:**
- Consumes: `pick_lyrics_from_results` from `lyrics_sync`
- Produces: `fetch_lyrics(artist, title, album=None, target_duration: float | None = None)`

- [ ] **Step 1: Write / update failing tests**

In `test/test_metadata.py` add (mock `_lrclib_search_results`):

```python
from unittest.mock import patch
from music_manager.metadata import fetch_lyrics

@patch("music_manager.metadata._lrclib_search_results")
def test_fetch_lyrics_picks_closest_duration(mock_search):
    mock_search.return_value = [
        {"duration": 240, "syncedLyrics": "[00:01.00] long\n"},
        {"duration": 180, "syncedLyrics": "[00:01.00] short\n"},
    ]
    text, source = fetch_lyrics("Artist", "Song", target_duration=181)
    assert source == "synced"
    assert "short" in text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest test/test_metadata.py::test_fetch_lyrics_picks_closest_duration -v`  
Expected: FAIL (unexpected keyword or wrong pick)

- [ ] **Step 3: Implement**

In `metadata.py`:

1. Change `_pick_lyrics_from_results` to delegate:

```python
def _pick_lyrics_from_results(results, target_duration=None):
    from music_manager.lyrics_sync import pick_lyrics_from_results
    return pick_lyrics_from_results(results, target_duration)
```

2. Update `fetch_lyrics`:

```python
def fetch_lyrics(
    artist, title, album=None, target_duration: float | None = None
) -> tuple[str | None, LyricsSource | None]:
    text, source = _pick_lyrics_from_results(
        _lrclib_search_results(artist, title, album),
        target_duration=target_duration,
    )
    if text:
        return text, source
    # existing fallback q= search, also pass target_duration into _pick_lyrics_from_results
    ...
```

3. In `embed_m4a_metadata` (and tracklist embed path), before `fetch_lyrics`, probe file duration:

```python
from music_manager.lyrics_sync import probe_audio_duration  # added in Task 3 — if not yet, inline mutagen length here temporarily OR do Task 3 first
```

**Order note:** If `probe_audio_duration` is not in Task 1, either move a minimal mutagen probe into Task 2:

```python
def _file_duration_seconds(path: str) -> float | None:
    try:
        audio = MP4(path)
        return float(audio.info.length) if audio.info and audio.info.length else None
    except Exception:
        return None
```

Then pass `target_duration=_file_duration_seconds(m4a_path)` into `fetch_lyrics`. Task 3 will replace this with the shared probe.

- [ ] **Step 4: Run tests**

Run: `.venv/bin/pytest test/test_metadata.py test/test_lyrics_sync.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add music_manager/metadata.py test/test_metadata.py
git commit -m "$(cat <<'EOF'
feat: prefer LRCLIB lyrics closest to audio duration

EOF
)"
```

---

### Task 3: Shared duration probe + iTunes expected duration helper

**Files:**
- Modify: `music_manager/lyrics_sync.py`
- Modify: `test/test_lyrics_sync.py`
- Modify: `music_manager/metadata.py` — use `probe_audio_duration` instead of local helper if added in Task 2

**Interfaces:**
- Produces:
  - `probe_audio_duration(path: str) -> float | None` — mutagen `MP4.info.length`, else ffprobe subprocess
  - `itunes_duration_seconds(match: dict) -> float | None` — from `trackTimeMillis`
  - `resolve_expected_duration(artist, title, album=None) -> float | None` — iTunes first, else best LRCLIB duration among search hits

- [ ] **Step 1: Write failing tests**

```python
def test_itunes_duration_seconds():
    from music_manager.lyrics_sync import itunes_duration_seconds
    assert itunes_duration_seconds({"trackTimeMillis": 210500}) == 210.5
    assert itunes_duration_seconds({}) is None


def test_probe_audio_duration_missing():
    from music_manager.lyrics_sync import probe_audio_duration
    assert probe_audio_duration("/nonexistent/x.m4a") is None
```

For a real length test, create a tiny fixture or mock `MP4`.

- [ ] **Step 2: Run — expect FAIL**

- [ ] **Step 3: Implement**

```python
import os
import shutil
import subprocess
from mutagen.mp4 import MP4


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
                ffprobe, "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", path,
            ],
            capture_output=True, text=True, check=False,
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


def resolve_expected_duration(artist, title, album=None) -> float | None:
    from music_manager.metadata import resolve_itunes_metadata, _lrclib_search_results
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
            # prefer any duration from a synced row
            if r.get("syncedLyrics"):
                return rd
            if best is None:
                best = rd
    return best
```

Switch `embed_m4a_metadata` to `probe_audio_duration(m4a_path)`.

- [ ] **Step 4: pytest pass**

- [ ] **Step 5: Commit**

```bash
git add music_manager/lyrics_sync.py music_manager/metadata.py test/test_lyrics_sync.py
git commit -m "$(cat <<'EOF'
feat: add shared audio/iTunes/LRCLIB duration probes

EOF
)"
```

---

### Task 4: Duration-filtered YouTube download

**Files:**
- Modify: `music_manager/downloader.py`
- Modify: `test/test_downloader.py`

**Interfaces:**
- Consumes: `resolve_expected_duration`, `YT_DURATION_TOLERANCE_S`
- Produces: internal `_yt_search_entries(ytdlp_bin, query, cookies...) -> list[dict]` and download by chosen `webpage_url` / id when duration matches; fallback to current behavior

- [ ] **Step 1: Write failing tests**

```python
from music_manager.downloader import _pick_youtube_entry

def test_pick_youtube_entry_prefers_duration_match():
    entries = [
        {"id": "a", "duration": 240, "webpage_url": "https://y.t/a"},
        {"id": "b", "duration": 181, "webpage_url": "https://y.t/b"},
    ]
    picked, note = _pick_youtube_entry(entries, expected_duration=180.0)
    assert picked["id"] == "b"
    assert note is None


def test_pick_youtube_entry_fallback_when_none_match():
    entries = [
        {"id": "a", "duration": 300, "webpage_url": "https://y.t/a"},
    ]
    picked, note = _pick_youtube_entry(entries, expected_duration=180.0)
    assert picked["id"] == "a"
    assert note  # non-empty mismatch note
```

- [ ] **Step 2: Run — expect FAIL**

- [ ] **Step 3: Implement picker + integrate into `download_single_track`**

```python
def _pick_youtube_entry(entries, expected_duration):
    from music_manager.lyrics_sync import YT_DURATION_TOLERANCE_S
    if not entries:
        return None, "no search results"
    if expected_duration is None:
        return entries[0], None
    good = []
    for e in entries:
        d = e.get("duration")
        try:
            d_f = float(d) if d is not None else None
        except (TypeError, ValueError):
            d_f = None
        if d_f is None:
            continue
        if abs(d_f - expected_duration) <= YT_DURATION_TOLERANCE_S:
            good.append((abs(d_f - expected_duration), e))
    if good:
        good.sort(key=lambda x: x[0])
        return good[0][1], None
    return entries[0], (
        f"no YT candidate within {YT_DURATION_TOLERANCE_S}s of "
        f"{expected_duration:.1f}s; using best search hit"
    )
```

Change download flow:

1. Before download loop, `expected = resolve_expected_duration(lookup_artist, title, album)`.
2. For each `search_query`, run yt-dlp with `ytsearch3:{query}` and `--dump-json` / `--flat-playlist` (or `yt-dlp -J "ytsearch3:query"`) to get entries **without** downloading.
3. `_pick_youtube_entry(entries, expected)`.
4. Download that URL with existing audio extract flags to `expected_path`.
5. If all queries fail, keep punctuation fallback as today.
6. Log dim note when fallback mismatch note is set.

Keep cookies handling identical to current `_run_download`.

- [ ] **Step 4: Run downloader + lyrics_sync tests**

Run: `.venv/bin/pytest test/test_downloader.py test/test_lyrics_sync.py -v`  
Expected: PASS (mock subprocess where existing tests already mock yt-dlp)

- [ ] **Step 5: Commit**

```bash
git add music_manager/downloader.py test/test_downloader.py
git commit -m "$(cat <<'EOF'
feat: filter YouTube download candidates by expected duration

EOF
)"
```

---

### Task 5: Apply offset to files + replace audio keeping tags

**Files:**
- Modify: `music_manager/lyrics_sync.py`
- Modify: `test/test_lyrics_sync.py`

**Interfaces:**
- Produces:
  - `apply_lrc_offset(lrc_path: str, m4a_path: str, delta_s: float, *, backup: bool = False, dry_run: bool = False) -> str` — returns new content; writes unless dry_run; uses `embed_lyrics_only`
  - `replace_audio_keep_tags(dest_m4a: str, new_audio_m4a: str) -> None` — copy audio sample data from `new_audio_m4a` into `dest_m4a` while keeping `dest` tags/cover

- [ ] **Step 1: Write failing tests**

```python
import shutil
from mutagen.mp4 import MP4, MP4Cover
from music_manager.lyrics_sync import apply_lrc_offset, replace_audio_keep_tags


def test_apply_lrc_offset_dry_run_no_write(tmp_path):
    lrc = tmp_path / "t.lrc"
    lrc.write_text("[00:05.00] hi\n", encoding="utf-8")
    m4a = tmp_path / "t.m4a"
    # skip embed if no real m4a — test shift only via dry_run return
    new = apply_lrc_offset(str(lrc), str(m4a), -2.0, dry_run=True)
    assert "[00:03.00] hi" in new
    assert lrc.read_text(encoding="utf-8") == "[00:05.00] hi\n"


def test_replace_audio_keep_tags(tmp_path):
    # Build two minimal m4as if project has fixtures; else mock MP4 save/load.
    # Preferred: copy a tiny committed fixture under test/fixtures/silence.m4a twice.
    ...
```

If no fixture exists, generate with ffmpeg in test:

```python
def _make_silence_m4a(path, seconds=1):
    import subprocess
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=mono",
         "-t", str(seconds), "-c:a", "aac", str(path)],
        check=True, capture_output=True,
    )
```

Mark test `pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")`.

Set cover on dest only; after replace, assert cover still present and duration closer to source.

- [ ] **Step 2: Run — expect FAIL**

- [ ] **Step 3: Implement**

```python
def apply_lrc_offset(lrc_path, m4a_path, delta_s, *, backup=False, dry_run=False):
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
    # mutagen approach: save tags, replace file, restore tags
    tag_snapshot = {k: tags[k] for k in list(tags.keys())} if tags else {}
    # atomic replace file then restore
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
```

- [ ] **Step 4: pytest pass**

- [ ] **Step 5: Commit**

```bash
git add music_manager/lyrics_sync.py test/test_lyrics_sync.py
git commit -m "$(cat <<'EOF'
feat: apply LRC offsets and replace audio while keeping tags

EOF
)"
```

---

### Task 6: Optional ASR first-line align

**Files:**
- Create: `music_manager/lyrics_sync_asr.py`
- Create: `test/test_lyrics_sync_asr.py`
- Modify: `pyproject.toml` — add `lyrics-repair = ["faster-whisper>=1.0"]`
- Modify: `music_manager/lyrics_sync.py` — `compute_offset(..., use_asr=False)` calling ASR when `low_confidence`

**Interfaces:**
- Produces:
  - `whisper_available() -> bool`
  - `find_first_line_offset(audio_path: str, first_line_text: str, *, max_seconds: float = 60.0) -> float | None`
  - `compute_offset(file_duration, reference_duration, lrc_content, audio_path=None, use_asr=False) -> tuple[ShiftKind, float | None]`

- [ ] **Step 1: Write failing ASR tests with mocks**

```python
from unittest.mock import MagicMock, patch
from music_manager.lyrics_sync_asr import find_first_line_offset


@patch("music_manager.lyrics_sync_asr._load_model")
def test_find_first_line_offset_matches_word(mock_load):
    segment = MagicMock()
    segment.start = 12.0
    segment.text = "Feet don't fail me now"
    model = MagicMock()
    model.transcribe.return_value = ([segment], None)
    mock_load.return_value = model
    delta = find_first_line_offset(
        "/fake.m4a",
        "Feet don't fail me now",
        lrc_first_time=5.0,
    )
    # audio has line at 12s, LRC says 5s → offset +7
    assert delta == pytest.approx(7.0)
```

Define API as: return `audio_match_time - lrc_first_time` so callers add that delta to all LRC times.

- [ ] **Step 2: Run — expect FAIL**

- [ ] **Step 3: Implement `lyrics_sync_asr.py`**

```python
import os
import re

def whisper_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except ImportError:
        return False


def _normalize_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _load_model():
    from faster_whisper import WhisperModel
    name = os.environ.get("MUSIC_MANAGER_WHISPER_MODEL", "base")
    return WhisperModel(name, device="cpu", compute_type="int8")


def find_first_line_offset(
    audio_path: str,
    first_line_text: str,
    *,
    lrc_first_time: float,
    max_seconds: float = 60.0,
) -> float | None:
    if not whisper_available():
        raise RuntimeError(
            "faster-whisper not installed. Install with: pip install -e '.[lyrics-repair]'"
        )
    target = _normalize_words(first_line_text)
    if not target:
        return None
    model = _load_model()
    segments, _ = model.transcribe(
        audio_path, beam_size=1, vad_filter=True,
    )
    needle = " ".join(target[:6])  # first few words
    for seg in segments:
        if seg.start is not None and seg.start > max_seconds:
            break
        hay = " ".join(_normalize_words(seg.text or ""))
        if needle and needle in hay or (
            target and all(w in hay.split() for w in target[:3])
        ):
            return float(seg.start) - float(lrc_first_time)
    return None
```

In `lyrics_sync.compute_offset`:

```python
def compute_offset(
    file_duration,
    reference_duration,
    lrc_content: str,
    *,
    audio_path: str | None = None,
    use_asr: bool = False,
):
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
```

- [ ] **Step 4: pytest pass (mocked)**

- [ ] **Step 5: Commit**

```bash
git add music_manager/lyrics_sync_asr.py music_manager/lyrics_sync.py test/test_lyrics_sync_asr.py pyproject.toml
git commit -m "$(cat <<'EOF'
feat: optional Whisper first-line offset for lyrics repair

EOF
)"
```

---

### Task 7: Collection repair orchestration

**Files:**
- Modify: `music_manager/lyrics_sync.py` — add `repair_collection_lyrics(...)`
- Modify: `test/test_lyrics_sync.py` — orchestration tests with tmp library + mocks

**Interfaces:**
- Consumes: DB helpers like `reembed_collection` (list tracks), `parse_track_query`, download helpers
- Produces:

```python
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
    """
    Returns {
      "results": [ {"query", "status", "delta", "notes"}, ... ],
      "ok": n, "offset": n, "redownloaded": n, "flagged": n, ...
    }
    """
```

Status values per spec: `ok` | `offset` | `redownloaded` | `flagged` | `redownload_failed` | `romanize_failed` | `skipped_no_lrc`

- [ ] **Step 1: Write failing orchestration test**

Use tmp_path artist folder with `.lrc` + silence m4a; mock `resolve_expected_duration` to return file_duration-10; assert dry_run reports `offset` and does not change file; assert non-dry_run shifts LRC.

- [ ] **Step 2: Run — expect FAIL**

- [ ] **Step 3: Implement `repair_collection_lyrics`**

Algorithm per track (completed with file_path):

1. Resolve audio path + sidecar `.lrc` (skip → `skipped_no_lrc` if no timed LRC).
2. `file_d = probe_audio_duration(audio)`; `ref = resolve_expected_duration(...)`.
3. `kind, delta = compute_offset(..., use_asr=use_asr)`.
4. If `kind == "ok"`: status ok.
5. If `kind == "wrong_cut"` and not `redownload`: status flagged, notes="needs --redownload".
6. If `kind == "offset"` and delta: `apply_lrc_offset(...)` unless dry_run; status offset.
7. If `kind == "low_confidence"`: flagged (unless ASR produced offset in step 3).
8. If `redownload` and (`wrong_cut` or still flagged):
   - Download to temp via a new helper `download_audio_to_path(...)` extracted or wrapping yt-dlp (reuse Task 4 duration filter). Prefer factoring a `download_track_audio(artist, title, album, dest_path, cookies=None)` in `downloader.py`.
   - `replace_audio_keep_tags(existing, temp)`.
   - `fetch_lyrics(..., target_duration=probe_audio_duration(existing))`; write `.lrc` + `embed_lyrics_only`.
   - If AI marker was present (`has_ai_romanization_marker`), call romanize path; on failure status `romanize_failed` but keep native LRC.
   - Re-run `compute_offset` / apply if needed.
   - status `redownloaded` or `redownload_failed`.

Load tracks mirroring `reembed_collection` selection (`--track` fragments / all completed).

- [ ] **Step 4: pytest pass**

- [ ] **Step 5: Commit**

```bash
git add music_manager/lyrics_sync.py music_manager/downloader.py test/test_lyrics_sync.py
git commit -m "$(cat <<'EOF'
feat: orchestrate collection lyrics repair pipeline

EOF
)"
```

---

### Task 8: CLI `repair-lyrics`

**Files:**
- Modify: `music_manager/cli.py`
- Modify: `test/test_cli.py` (argparse smoke / help if present)

**Interfaces:**
- Consumes: `repair_collection_lyrics`
- Produces: subcommand `repair-lyrics`

- [ ] **Step 1: Write failing CLI test**

```python
def test_repair_lyrics_parser_exists():
    from music_manager.cli import build_parser  # or whatever creates the parser
    parser = build_parser()
    args = parser.parse_args(["repair-lyrics", "Lana Del Rey", "--dry-run", "--all"])
    assert args.func.__name__ == "cmd_repair_lyrics"
    assert args.dry_run is True
```

If CLI has no `build_parser` export, add a thin `build_parser()` used by `run_cli`, or test via `main` pattern already used in `test_cli.py`.

- [ ] **Step 2: Run — expect FAIL**

- [ ] **Step 3: Implement `cmd_repair_lyrics` + argparse**

Mirror `re-embed` UX:

```text
repair-lyrics <name> [-p] (--all | --track TITLE ...)
  [--dry-run] [--redownload] [--asr] [--backup] [--threads N]
```

Behavior:
- If `--asr` and not `whisper_available()`, print install hint and `sys.exit(1)` **before** scanning (fail fast).
- Print Rich table of results.
- Exit 0 even with flagged rows (like re-embed); only exit 1 on hard failures (collection missing).

Update module docstring at top of `cli.py` command list.

- [ ] **Step 4: pytest `test_cli.py` + related**

- [ ] **Step 5: Commit**

```bash
git add music_manager/cli.py test/test_cli.py
git commit -m "$(cat <<'EOF'
feat: add repair-lyrics CLI command

EOF
)"
```

---

### Task 9: Docs

**Files:**
- Modify: `docs/metadata-and-lyrics.md`
- Modify: `docs/cli-reference.md`
- Modify: `README.md`
- Modify: `docs/architecture.md` (one bullet for `lyrics_sync.py`)

- [ ] **Step 1: Update docs** (no failing test — verify by reading)

`metadata-and-lyrics.md` add sections:
- Sync harden: YT duration filter + LRCLIB closest duration
- `repair-lyrics` usage examples including `--dry-run`, `--redownload`, `--asr`, install `.[lyrics-repair]`

`cli-reference.md` document flags.

`README.md` features bullet.

- [ ] **Step 2: Commit**

```bash
git add docs/metadata-and-lyrics.md docs/cli-reference.md docs/architecture.md README.md
git commit -m "$(cat <<'EOF'
docs: document lyrics sync harden and repair-lyrics

EOF
)"
```

---

## Spec coverage checklist

| Spec requirement | Task |
|------------------|------|
| Shared `lyrics_sync` core | 1, 3, 5, 7 |
| Always-on LRCLIB duration pick | 2 |
| Always-on YT duration filter | 4 |
| Hybrid offset (duration → ASR) | 1, 6 |
| `repair-lyrics` CLI + flags | 8 |
| Defaults: offset only | 7, 8 |
| Audio-only redownload keep art/tags | 5, 7 |
| Refetch LRCLIB + re-romanize | 7 |
| `lyrics-repair` extra + Whisper env | 6 |
| Thresholds 5 / 12 / 8 | 1, 4 |
| Unit tests without real Whisper/YT | 1–8 |
| Docs | 9 |

## Self-review notes

- No TBD placeholders left in task steps.
- `pick_lyrics_from_results` lives in `lyrics_sync`; metadata wraps it — consistent naming.
- `compute_offset` return `(ShiftKind, float | None)` used by Task 7.
- Task 2 may briefly inline duration probe; Task 3 consolidates — implementers should prefer doing Task 3’s probe before finishing Task 2 embed wiring if both are in flight.
