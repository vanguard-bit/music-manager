# Metadata and lyrics sources

Music Manager pulls **audio** from YouTube (yt-dlp) and **tags + lyrics** from separate public APIs during embed (`sync`) and `re-embed`.

---

## Overview

| What | Provider | Used for |
|------|----------|----------|
| Audio file | **YouTube** (via [yt-dlp](https://github.com/yt-dlp/yt-dlp)) | Download only |
| Tags & artwork | **iTunes Search API** | Title, artist, album, genre, year, track/disc, explicit, 1200×1200 cover |
| Synced lyrics | **[LRCLIB](https://lrclib.net)** | Timestamped LRC text |
| Playlist tracklist (optional) | **Spotify** (browser session) | `pull-playlist` → `playlist.csv` only |
| Romanized lyrics (optional) | **Local rules or Gemma API** | `romanize-lrc` / `romanize-embed` — see below |

No Spotify API is used for audio or lyrics. `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` in config are reserved for possible future use.

---

## iTunes Search API

**Code:** `music_manager/metadata.py` — `search_itunes`, `resolve_itunes_metadata`, `fetch_cover_for_match`, `embed_m4a_metadata`.

- Public search endpoint (no Apple Music subscription required).
- Album-scoped lookup when `tracks.album` is set from CSV (Spotify export / `playlist.csv`).
- On no match: falls back to **tracklist artist + album** from your CSV (tags only, no Apple artwork).
- Navidrome/Symphonium alignment: uniform `Album`, `AlbumArtist`, and release **year** across a release.

---

## LRCLIB (lyrics)

**Provider:** [LRCLIB](https://lrclib.net) — open API for synced (and plain) lyrics contributed by the community.

**Code:** `fetch_lyrics()` in `music_manager/metadata.py` (returns `(text, "synced"|"plain")`). Legacy synced-only helper: `fetch_synced_lyrics()`.

1. Search: `GET https://lrclib.net/api/search?track_name=…&artist_name=…` (optional `album_name`).
2. Prefer **`syncedLyrics`** (LRC with timestamps). If no synced match in that response, use **`plainLyrics`** (unsynced text) from the same results.
3. Fallback search: `?q=<artist> <title>` with the same synced-then-plain rule.

**Where lyrics are stored:**

- Always embedded in the M4A as the lyrics tag (`\xa9lyr`).
- **Synced only:** also written as `<canonical-title>.lrc` next to the audio file.
- **Plain only:** M4A tag only — **no** `.lrc` sidecar (no fake timestamps).

**When lyrics are fetched:**

- After each successful download during `sync` (embed step).
- During `re-embed` for existing files.

If LRCLIB has no match, the track still completes; you simply get no embedded/synced lyrics for that title.

**Requirements:** Outbound HTTPS to `lrclib.net`. No API key in this project.

### Sync hardening (duration-aware selection)

**Code:** `music_manager/lyrics_sync.py` — shared by `metadata.py`, `downloader.py`, and `repair-lyrics`.

During embed (`sync` / `re-embed`) and download, Music Manager uses a **reference duration** from iTunes (`trackTimeMillis`) when available, otherwise from an LRCLIB result that has synced lyrics and a `duration` field (`resolve_expected_duration()`).

| Stage | Behaviour |
|-------|-----------|
| **LRCLIB pick** | When several search hits include `syncedLyrics`, choose the row whose `duration` is **closest** to the reference (or probed audio length). If no row has duration metadata, use the first synced hit. |
| **YouTube pick** | After `ytsearch3`, keep candidates within **±8 s** of the reference duration (`YT_DURATION_TOLERANCE_S`). Pick the closest match. If none qualify, fall back to the top search hit and log a warning. |

This reduces wrong-version lyrics and off-length YouTube uploads before they land in your library.

**Mismatch thresholds** (used by `repair-lyrics` and offset logic):

| Threshold | Value | Meaning |
|-----------|-------|---------|
| `OK_THRESHOLD_S` | 5 s | File vs reference within this → sync considered OK |
| `OFFSET_MAX_S` | 12 s | Drift in this range → apply LRC timestamp shift |
| Beyond 12 s | — | Classified as **wrong cut** (needs `--redownload` to fix) |

### Indian languages and romanization

Music Manager does **not** translate lyrics. It embeds whatever LRCLIB returns (usually native script): synced when available, otherwise plain unsynced text.

| What you want | How to get it |
|---------------|----------------|
| Native script synced LRC | Default `sync` / `re-embed` (LRCLIB) |
| **Romanized** Latin (sing-along) | **`romanize-embed`** or `romanize-lrc` — see [romanize-lyrics.md](romanize-lyrics.md) |
| English translation | Not supported |

**Important:** Do **not** run `re-embed` after romanizing. It clears all M4A tags and re-fetches LRCLIB native script. Use `romanize-embed` to update both `.lrc` and the lyrics tag safely (`embed_lyrics_only()` — no other tags touched).

---

## Romanized lyrics pipeline

Full guide: **[romanize-lyrics.md](romanize-lyrics.md)**

| Step | Command |
|------|---------|
| Preview what will run | `music-manager romanize-embed --dry-run` |
| Romanize + embed lyrics only | `music-manager romanize-embed --backup --workers 2` |

**Selection:** files where **>20%** of letters are Indic script; skips English, ASCII-already-romanized, and files with the AI disclaimer tag.

**Gemma concurrency:** default **2** parallel API requests (`--workers`); **one request per song** (entire `.lrc` in one prompt).

**API auth:** set `GEMINI_API_KEY` from [AI Studio](https://aistudio.google.com/apikey). Does **not** use `gcloud` ADC. See [romanize-lyrics.md — API key](romanize-lyrics.md#api-key-required-for-ai-commands).

**AI marker** in processed LRC:

```text
[by:music-manager — AI-romanized; may not match original lyrics]
```

---

## YouTube (audio only)

**Code:** `music_manager/downloader.py` — yt-dlp subprocess.

- Search/download only; metadata from YouTube is not trusted for library tags.
- Optional `--cookies-from-browser` or `COOKIES_PATH` for rate limits.

---

## Optional: Spotify playlist pull

**Code:** `music_manager/sources/spotify_browser.py` → `playlist.csv`.

Provides **track names, artists, and albums** only. Lyrics and final tags still come from iTunes + LRCLIB at embed time.

See [spotify-browser-pull.md](spotify-browser-pull.md).

---

## Repairing lyrics sync drift (`repair-lyrics`)

**Code:** `music_manager/lyrics_sync.py` — `repair_collection_lyrics()`; optional ASR in `lyrics_sync_asr.py`.

Scans **completed** tracks with a sidecar `.lrc`, compares audio length to the reference duration, and:

1. **OK** — drift ≤ 5 s, no change.
2. **Offset** — drift 5–12 s: shift all LRC timestamps and re-embed lyrics tag only (`embed_lyrics_only()`).
3. **Wrong cut** — drift > 12 s: flagged unless `--redownload` (re-download audio with duration filter, re-fetch LRCLIB synced lyrics, preserve existing M4A tags/artwork, optional re-romanize if the file had an AI marker).
4. **Low confidence** — no reference duration and heuristics inconclusive; try `--asr` for first-line alignment.

**Default:** detect + offset only (no download, no Whisper).

**Optional ASR** (`--asr`): local `faster-whisper` aligns the first timed lyric line to transcribed speech. Requires the extra:

```bash
pip install -e ".[lyrics-repair]"
```

Optional env: `MUSIC_MANAGER_WHISPER_MODEL` (default `base`).

**Examples:**

```bash
# Preview drift report for an artist (no writes)
music-manager repair-lyrics "Pritam" --all --dry-run

# Fix timestamp drift on selected tracks
music-manager repair-lyrics "Pritam" --track "Channa Mereya" --backup

# Re-download audio when wrong-cut drift is detected
music-manager repair-lyrics "Pritam" --all --redownload --backup

# Use Whisper when duration reference is missing (install lyrics-repair first)
pip install -e ".[lyrics-repair]"
music-manager repair-lyrics "Pritam" --track "Kesariya" --asr --backup
```

Full flag reference: [cli-reference.md](cli-reference.md#repair-lyrics--detect-and-fix-lyrics-sync-drift).
