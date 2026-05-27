# Architecture

How Music Manager is structured and how the pieces fit together.

---

## Module overview

```
music_manager/
├── __init__.py       version string
├── config.py         paths and credentials
├── database.py       SQLite schema, CRUD, bootstrap/sync/collection logic
├── metadata.py       iTunes API, LRCLIB lyrics, Mutagen embedding
├── downloader.py     yt-dlp subprocess runner, hardlink deduplicator, concurrent queue
├── cli.py            argparse frontend (sync/bootstrap/status/list/remove/repair-paths/re-embed)
└── tui.py            Rich interactive TUI (artists/playlists browser)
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
   • build completed tracks cache (memory map of canonical titles)
   • ThreadPoolExecutor (N threads)
        │
        ├── download_single_track()
        │    • check DB (already completed in this collection?)
        │    • try hardlink deduplication from cache (instantly skip download)
        │    • check iTunes canonical path (already embedded?)
        │    • check expected path (already exists?)
        │    • run yt-dlp subprocess
        │
        └── embed_track_task()      (sequential executor, 1 thread)
             • resolve_itunes_metadata()  ← metadata.py (album-first, lru_cache)
             • fetch_cover_for_match()    ← 1200×1200 art, cached per collectionId
             • fetch_synced_lyrics()      ← LRCLIB
             • write M4A tags             ← Mutagen
             • rename to canonical title
             • write .lrc file
             • cleanup_track_artifacts()
             • UPDATE tracks SET status='completed'

  reembed_collection()         ← database.py (optional ThreadPoolExecutor)
   • select tracks (--all | --track fragments)
   • _reembed_one_track() → embed_m4a_metadata() per file
   • _apply_reembed_result() → UPDATE tracks (per-thread DB connection)

  repair_collection_paths()  ← database.py
   • completed tracks only
   • resolve_itunes_metadata + rename + UPDATE file_path
```

---

## Metadata lookup (`metadata.py`)

```
resolve_itunes_metadata(artist, title, album?)
        │
        ├─ album set? ──► resolve_track_on_album()
        │                    • _search_album_collections (cached)
        │                    • _get_album_tracks per matching collection (cached)
        │                    • albums_match gate + passes_match_quality
        │
        └─ miss / no album ──► search_itunes(artist, title)
                                  • quality filter, title match passes
                                  • censored-keyword album walk fallback

embed_m4a_metadata()
        • resolve_itunes_metadata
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
- CLI subcommands (sync, bootstrap, status, remove) support the `-p`/`--playlist` flag, isolating DB queries by querying matching `is_playlist` values in the `artists` table.

### Space-saving Hardlink Deduplication (Memory Cache)

To save massive disk space and bypass downloads for tracks already in the library:
1. **Memory-Driven Cache:** Before starting a sync queue, `run_yt_download` builds an in-memory cache (`completed_cache`) mapping lowercase canonical titles and search queries to their absolute physical paths on disk.
2. **Deduplication Hook:** During `download_single_track`, if a matching key is found in the cache:
   - Music Manager creates a physical **hardlink** from the existing file to the playlist directory.
   - It also hardlinks the sidecar `.lrc` lyrics file if present.
   - It updates the database status to `completed` with the new expected path.
   - It completely skips downloading and embedding, taking under 1 microsecond and using **0 bytes of additional disk space**!

### Duplicate prevention (Four-layer check)

Before triggering yt-dlp, `download_single_track` checks four things in order:

1. **Database** — if the DB row has `status = 'completed'` and `file_path` exists on disk for this collection, skip.
2. **Hardlink Cache** — if the track is completed elsewhere in the library, hardlink it instantly and skip.
3. **iTunes canonical path** — call `search_itunes` to find the canonical track name, check if that file exists. Catches tracks that were renamed after embedding.
4. **Expected path** — check the sanitized output path (`{title}.m4a`). Catches partially-downloaded files.

### Re-embed vs sync embed

| | `sync` | `re-embed` |
|---|--------|------------|
| Downloads | Yes (yt-dlp) | No |
| Embed artist | Collection folder name | Artist from `query` (`Artist - Title`) |
| Parallelism | Download threads; embed serial | `--threads` on embed |
| Artwork | Per track (cached per album in-process) | Same 1200×1200, cached per `collectionId` |
| Status filter | `!= completed` | Any status with a file on disk |

`sync` does **not** re-embed completed tracks. Use `re-embed` for tag fixes on existing files.

---

## Configuration resolution

| Priority | Source |
|----------|--------|
| 1 (highest) | Environment variable at runtime |
| 2 | `.env` file (loaded by `python-dotenv`) |
| 3 (lowest) | Hardcoded default in `config.py` |
