# Architecture

How Music Manager is structured and how the pieces fit together.

---

## Module overview

```
music_manager/
├── __init__.py           version string
├── config.py             paths and credentials (MUSIC_DIR, DB_PATH, COOKIES_PATH)
├── database.py           SQLite schema, CRUD, bootstrap/sync/re-embed/repair/export
├── metadata.py           iTunes API, LRCLIB lyrics, Mutagen embedding
├── lyrics_sync.py        duration probing, LRCLIB duration pick, sync classify/shift, collection repair
├── lyrics_sync_asr.py    optional faster-whisper first-line alignment (`lyrics-repair` extra)
├── downloader.py         yt-dlp runner, reference-only playlist dedup, duration-filtered YT pick, concurrent queue
├── cli.py                argparse frontend (all subcommands except TUI)
├── tui.py                Rich interactive TUI (via main.py tui only)
├── playlist_contract.py  TrackEntry shape + write_spotify_csv() (stable contract)
├── playlist_pull.py        orchestrates optional sources → playlist.csv
└── sources/              volatile external fetchers (not imported by core paths)
    └── spotify_browser.py   Spotify Pathfinder / embed / REST fallback
```

---

## Data flow

```
Tracklist (CSV / TXT)
        │
        ▼
  bootstrap_collection()       ← database.py
   • parse tracks
   • deduplicate
   • check disk (O(1) via filename map)
   • preserve 'completed' status of existing downloads
   • upsert into DB (is_playlist flag)
   • prune stale rows (sync_delete=True)
        │
        ▼
   SQLite database             ← /mnt/hdd/music/music_manager.db
   artists / tracks tables (foreign key cascade, index optimized)
        │
        ▼
  run_yt_download()            ← downloader.py
   • query DB for pending tracks
   • build completed tracks cache (memory map by full query)
   • ThreadPoolExecutor (N threads)
        │
        ├── download_single_track()
        │    • check DB (already completed in this collection?)
        │    • reference-only playlist dedup (reuse canonical path, no duplicate file path)
        │    • check iTunes canonical path (already embedded?)
        │    • check expected path (already exists?)
        │    • run yt-dlp subprocess
        │    • punctuation-only title fallback retry with album context (single retry)
        │
        └── embed_track_task()      (sequential executor, 1 thread)
             • resolve_itunes_metadata()  ← metadata.py (album-first, lru_cache)
             • fetch_cover_for_match()    ← 1200×1200 art, cached per collectionId
             • fetch_synced_lyrics()      ← LRCLIB (lrclib.net/api/search)
             • write M4A tags             ← Mutagen
             • rename to canonical title
             • write .lrc file
             • cleanup_track_artifacts()
             • UPDATE tracks SET status='completed'
   • playlist sync auto-exports `<playlist>.m3u` + `<playlist>.missing.csv`

  reembed_collection()         ← database.py (optional ThreadPoolExecutor)
   • select tracks (--all | --track fragments)
   • _reembed_one_track() → embed_m4a_metadata() per file
   • _apply_reembed_result() → UPDATE tracks (per-thread DB connection)

  repair_collection_paths()  ← database.py
   • completed tracks only
   • resolve_itunes_metadata + rename + UPDATE file_path
```

---

## External services

| Service | Role | Module |
|---------|------|--------|
| YouTube (yt-dlp) | Audio download | `downloader.py` |
| iTunes Search API | Tags, artwork, canonical titles | `metadata.py` |
| [LRCLIB](https://lrclib.net) | Synced lyrics (LRC) | `metadata.py` → `fetch_synced_lyrics()` |
| Spotify (optional) | Playlist CSV via browser | `sources/spotify_browser.py` |

Lyrics are community-provided through LRCLIB’s API; there is no API key. See [metadata-and-lyrics.md](metadata-and-lyrics.md).

Administrative DB maintenance is **not** in `cli.py` — use `scripts/db_admin.py` ([admin-db.md](admin-db.md)).

---

## Metadata lookup (`metadata.py`)

```
resolve_itunes_metadata(artist, title, album?)
        │
        ├─ primary_artist(artist) for all iTunes API calls (joint CSV names)
        │
        ├─ album set? ──► resolve_track_on_album()
        │                    • _search_album_collections (cached)
        │                    • _get_album_tracks per matching collection (cached)
        │                    • albums_match gate + passes_match_quality
        │
        └─ miss / no album ──► search_itunes(artist, title)
                                  • quality filter, title match passes
                                  • censored-keyword album walk fallback
                                  • soundtrack/long-title normalization + safe reverse substring

embed_m4a_metadata()
        • resolve_itunes_metadata
        • on miss: _embed_tracklist_metadata (CSV artist + album from DB, LRCLIB lyrics)
        • fetch_cover_for_match()  → _fetch_album_art_cached(collectionId)
        • resolve_canonical_title (uncensored tracklist override)
        • fetch_synced_lyrics
        • MP4 tags + rename + .lrc
```

**Tracklist → DB:** `extract_tracks_from_csv()` reads `Album Name` / `album` into `tracks.album`. Bootstrap passes it to `upsert_track`; `NULL` on re-bootstrap does not wipe existing album (`COALESCE`).

---

## Database schema

```sql
CREATE TABLE artists (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT UNIQUE NOT NULL,
    sanitized_name TEXT NOT NULL,
    is_playlist   INTEGER DEFAULT 0,    -- 0 for regular artists, 1 for playlists
    created_at    DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE tracks (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    artist_id      INTEGER NOT NULL REFERENCES artists(id) ON DELETE CASCADE,
    spotify_uri    TEXT UNIQUE,
    query          TEXT NOT NULL,       -- "Artist - Title" used for yt-dlp search
    title          TEXT NOT NULL,
    album          TEXT,
    file_path      TEXT,               -- absolute path once downloaded
    status         TEXT NOT NULL,      -- pending | completed | failed
    failure_reason TEXT,
    last_attempt   DATETIME,
    created_at     DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_tracks_artist_id ON tracks(artist_id);
CREATE INDEX idx_tracks_status    ON tracks(status);
```

**PRAGMA settings:** `foreign_keys = ON`, `journal_mode = WAL` (for concurrent read/write safety).

---

## Key design decisions

### Playlists Support & Path Resolution

To keep playlists separate but structured:
- Playlists are created under `MUSIC_DIR/playlist/<playlist_name>/`.
- `get_collection_dir(name, is_playlist)` resolves folder paths dynamically based on collection type.
- CLI subcommands support `-p`/`--playlist`, filtering DB rows with `is_playlist = 1`.

### Globally unique collection names

`artists.name` is **UNIQUE** in SQLite. An artist and a playlist cannot share the same display name. `get_or_create_collection()` raises `CollectionNameConflictError` with a actionable message instead of a raw constraint error. Pick distinct names (e.g. `chill-spotify` for the playlist when an artist folder is already `chill`).

### Optional playlist sources

`pull-playlist` never imports Spotify code from `database.py` / `downloader.py`. Flow:

`sources.spotify_browser` → `playlist_contract` → `playlist/<name>/playlist.csv` → existing `bootstrap` / `sync`.

### Reference-only Playlist Deduplication (Memory Cache)

To avoid duplicate indexed paths in Navidrome/Symphonium while still avoiding re-downloads:
1. **Memory-Driven Cache:** Before starting a sync queue, `run_yt_download` builds an in-memory cache (`completed_cache`) mapping each completed track's full **`Artist - Title` query** (lowercased) to its file path — never title alone, so e.g. Billie Eilish and Lana Del Rey both having "The Greatest" cannot collide.
2. **Deduplication Hook:** During `download_single_track`, if a matching key is found in the cache:
   - In playlist sync, Music Manager reuses the canonical artist file path directly (no playlist audio copy/hardlink).
   - It updates playlist rows to `completed` with that canonical path.
   - It skips downloading and embedding.

### Duplicate prevention (Four-layer check)

Before triggering yt-dlp, `download_single_track` checks four things in order:

1. **Database** — if the DB row has `status = 'completed'` and `file_path` exists on disk for this collection, skip.
2. **Reference Cache** — if the track is completed elsewhere in the library, reuse canonical file path and skip download. Reused file names may differ from raw query title; logs call this out as canonical-title reuse.
3. **iTunes canonical path** — call `search_itunes` to find the canonical track name, check if that file exists. Catches tracks that were renamed after embedding.
4. **Expected path** — check the sanitized output path (`{title}.m4a`). Catches partially-downloaded files.

If yt-dlp returns no result for punctuation-only titles (no alphanumeric characters), downloader retries once with an album-context query (`<artist> <album> intro`) before marking failure.

### Re-embed vs sync embed

| | `sync` | `re-embed` |
|---|--------|------------|
| Downloads | Yes (yt-dlp) | No |
| Embed artist | Artist from track `query` (`parse_track_query` in `embed_track_task`) | Artist from `query` (`Artist - Title`) |
| Parallelism | Download threads; embed serial | `--threads` on embed |
| Artwork | Per track (cached per album in-process) | Same 1200×1200, cached per `collectionId` |
| Status filter | `!= completed` | Any status with a file on disk |

### Legacy note (stale behavior)

Older revisions used playlist hardlinks (`playlist/<name>/*.m4a`) for deduplication.  
That model is now stale/deprecated in favor of reference-only playlists with M3U export.

`sync` does **not** re-embed completed tracks. Use `re-embed` for tag fixes on existing files.

---

## Configuration resolution

| Priority | Source |
|----------|--------|
| 1 (highest) | Environment variable at runtime |
| 2 | `.env` file (loaded by `python-dotenv`) |
| 3 (lowest) | Hardcoded default in `config.py` |
