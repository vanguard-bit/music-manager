# Lyrics sync harden + repair

**Date:** 2026-08-09  
**Status:** Approved for planning  
**Repo:** music-manager

## Problem

YouTube downloads often include intros, dialogue, or MV padding. Synced lyrics from LRCLIB are timed for the studio/audio cut. Result: embedded + `.lrc` lyrics drift.

Two goals:

1. **Stop new broken syncs** — always-on duration-aware YouTube selection and LRCLIB picking during `sync` / embed.
2. **Repair existing constant drift** — `repair-lyrics` CLI: duration offset by default; optional ASR and audio-only redownload.

Out of scope: mid-song dialogue warping, full forced alignment, AudioMuse integration.

## Decisions (from brainstorm)

| Topic | Choice |
|-------|--------|
| Architecture | Shared `lyrics_sync` core used by sync and repair |
| Offset measurement | Hybrid: duration heuristic first; ASR only when confidence is low and `--asr` |
| Existing-track fix | Offset first; large duration gap → redownload when `--redownload` |
| Redownload | Replace audio only; preserve existing album art and non-lyrics metadata |
| Lyrics after redownload | Duration-matched LRCLIB refetch; offset if still off; re-romanize if AI-romanize marker present |
| CLI shape | One command: `repair-lyrics` with `--dry-run` / `--redownload` / `--asr` |
| ASR | Local `faster-whisper` via optional extra `lyrics-repair` |
| New downloads | Duration harden **always on** in `sync` (no flag) |
| `repair-lyrics` defaults | Detect + duration offset only; redownload/ASR opt-in |

## Architecture

New module: `music_manager/lyrics_sync.py`.

```
sync / embed                          repair-lyrics
    │                                       │
    ▼                                       ▼
lyrics_sync (shared)
    ├── probe_duration(audio)
    ├── pick_lrclib_by_duration(...)
    ├── youtube duration filter          (downloader only)
    ├── compute_offset(...)              (duration → optional ASR)
    ├── apply_lrc_offset(...)            (.lrc + lyrics tag only)
    ├── replace_audio_keep_tags(...)     (redownload path)
    └── maybe_reromanize(...)            (AI-romanize marker)
```

### Call sites

| Path | Uses |
|------|------|
| `download_single_track` | Prefer YT candidate ≈ iTunes/LRCLIB duration (always on) |
| `fetch_lyrics` / embed | Duration-aware LRCLIB pick (always on) |
| `repair-lyrics` | Detect → offset; optionally ASR; optionally redownload + refetch + reromanize |

## Always-on harden in `sync`

### YouTube (`downloader.py`)

1. Resolve expected duration early when possible (iTunes `trackTimeMillis`, else best LRCLIB duration for artist/title).
2. Keep existing audio-biased query suffixes (`official audio`, `lyric video`, `topic`, etc.).
3. Prefer `ytsearch3:` (or equivalent multi-result probe) over blind `ytsearch1:`. Reject candidates where `|yt_duration − expected| > ~8s`; try next query/result.
4. If nothing matches duration, download best audio-biased hit anyway (do not fail the track); log a note so `repair-lyrics` can catch it later.
5. Keep one final audio file per track.

### LRCLIB (`metadata.py` via `lyrics_sync`)

1. Fetch search results as today.
2. Among rows with `syncedLyrics`, pick closest `duration` to the **actual file** length (fallback: iTunes duration if file duration unavailable).
3. If no duration fields on results, keep current “first synced” behavior.
4. Plain lyrics fallback unchanged.

### Embed path

Initial download embed still writes full tags + artwork as today. Only lyrics **selection** changes. Artwork fetch behavior unchanged on first sync.

## `repair-lyrics` pipeline

### CLI

```text
music-manager repair-lyrics <name> [-p]
  [--dry-run]
  [--redownload]
  [--asr]
  [--backup]
  [--track TITLE ...]
  [--threads N]
```

Defaults: detect + duration-based offset only. `--redownload` and `--asr` are opt-in.

### Per-track steps

1. **Probe** — file duration; LRC first/last timestamps; best LRCLIB duration (if reachable); iTunes duration when available.
2. **Classify**
   - **OK** — within ~5s of reference duration and LRC fits file → skip.
   - **Offset candidate** — constant drift likely → compute delta.
   - **Wrong cut** — `|file − reference|` large (e.g. >12s) → needs `--redownload` to fix audio; without the flag, report only.
   - **Low confidence** — duration ambiguous → if `--asr`, Whisper first-line align; else flag.
3. **Offset apply** (unless `--dry-run`) — rewrite all LRC line timestamps (not metadata-only `[offset:]`, so players that ignore `[offset:]` still work); write `.lrc`; call `embed_lyrics_only` (no other tags touched). Optional `--backup` writes `.lrc.bak` (same idea as romanize).
4. **`--redownload`** (wrong-cut / still bad after offset)
   - Download new audio to a temp path (audio-biased search + duration filter).
   - `replace_audio_keep_tags`: swap audio into the existing `.m4a`, keep cover art and all non-lyrics metadata.
   - Re-fetch LRCLIB matched to the **new** file duration → write `.lrc` + lyrics tag only.
   - Re-run offset / ASR if still off.
   - If LRC had the AI-romanize marker → re-romanize via the existing romanize path; if lyric text is unchanged, prior romanized lines may be reused.
5. **Report** — table: track, status (`ok` / `offset` / `redownloaded` / `flagged` / `redownload_failed` / `romanize_failed`), delta seconds, notes.

## Offset measurement (hybrid)

1. Prefer duration heuristic: `file_duration − reference_duration` and/or alignment implied by first/last LRC vs file length.
2. If confidence is low and `--asr` is set: run local `faster-whisper` on the start of the track; find when the first meaningful LRC line’s words appear; use that delta.
3. If ASR finds no match: flag the track; do **not** apply a guessed offset.

## Errors and dependencies

### Optional dependency

- Extra name: `lyrics-repair` → installs `faster-whisper`.
- ffmpeg/ffprobe assumed available (already required for yt-dlp workflows).
- Without the extra: `--asr` exits with an install hint; duration offset and redownload still work.
- Default Whisper model: `base` (or `small`); override via `MUSIC_MANAGER_WHISPER_MODEL`.

### Failure behavior

| Case | Behavior |
|------|----------|
| No `.lrc` / only plain lyrics | Skip offset; still eligible for duration LRCLIB upgrade on redownload |
| Duration probe fails | Flag track; skip |
| ASR finds no first-line match | Flag; do not apply guessed offset |
| Redownload finds no better duration | Keep original audio; report `redownload_failed` |
| Romanize fails after redownload | Keep new synced native LRC; report `romanize_failed` |
| Sync duration filter finds no match | Download best audio-biased hit; log note |

## Threshold defaults

| Band | Default | Meaning |
|------|---------|---------|
| OK | ≤5s vs reference | No action |
| Offset | ~5–12s (or first-line heuristic) | Shift LRC |
| Wrong-cut | >12s | Prefer `--redownload`; without flag, report only |
| YT reject | >~8s vs expected | Skip candidate, try next |

CLI overrides for thresholds are optional follow-ups; ship with constants first.

## Testing

Unit-heavy; no real Whisper or YouTube in CI.

- LRCLIB picker chooses closest duration.
- LRC timestamp shift (including clamp / drop of lines that would go negative).
- Classify OK / offset / wrong-cut.
- `replace_audio_keep_tags` preserves cover + non-lyrics tags (fixture m4a).
- CLI: `--dry-run` writes nothing; without `--asr`, low-confidence → flagged.

## Docs

- Update `docs/metadata-and-lyrics.md` with sync harden + `repair-lyrics`.
- CLI help / `docs/cli-reference.md` entry for `repair-lyrics`.
- Optional: note in README features list.

## Non-goals (explicit)

- Perfect sync through mid-song dialogue/skits.
- Forced aligners (Aeneas / MFA) in v1.
- Using AudioMuse embeddings for timing.
- Changing romanize selection rules beyond re-running after lyric refetch.
- Full `re-embed` (tag wipe) on the repair redownload path.
