# Architecture

How Music Manager is structured and how the pieces fit together.

---

## Module overview

```
music_manager/
├── __init__.py       version string
├── config.py         paths and credentials
├── database.py       SQLite schema, CRUD, bootstrap/sync logic
├── metadata.py       iTunes API, LRCLIB lyrics, Mutagen embedding
├── downloader.py     yt-dlp subprocess runner, concurrent queue
├── cli.py            argparse frontend (sync/bootstrap/status/list/remove)
└── tui.py            Rich interactive TUI
```

---

## Data flow

```
Tracklist (CSV / TXT)
        │
        ▼
  bootstrap_artist()          ← database.py
   • parse tracks
   • deduplicate
   • check disk (O(1) via filename map)
   • preserve 'completed' status of existing downloads
   • upsert into DB
   • prune stale rows (sync_delete=True)
        │
        ▼
   SQLite database             ← /mnt/hdd/music/music_manager.db
   artists / tracks tables
        │
        ▼
  run_yt_download()            ← downloader.py
   • query DB for pending tracks
   • ThreadPoolExecutor (N threads)
        │
        ├── download_single_track()
        │    • check DB (already completed?)
        │    • check iTunes canonical path (already embedded?)
        │    • check expected path (already exists?)
        │    • run yt-dlp subprocess
        │
        └── embed_track_task()      (sequential executor, 1 thread)
             • search_itunes()      ← metadata.py (lru_cache)
             • fetch artwork
             • fetch_synced_lyrics() ← LRCLIB
             • write M4A tags       ← Mutagen
             • rename to canonical title
             • write .lrc file
             • cleanup_track_artifacts()
             • UPDATE tracks SET status='completed'
```

---

## Database schema

```sql
CREATE TABLE artists (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT UNIQUE NOT NULL,
    sanitized_name TEXT NOT NULL,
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

**PRAGMA settings:** `foreign_keys = ON`, `journal_mode = WAL` (for concurrent read safety).

---

## Key design decisions

### Duplicate prevention (three-layer check)

Before triggering yt-dlp, `download_single_track` checks three things in order:

1. **Database** — if the DB row has `status = 'completed'` and `file_path` exists on disk, skip.
2. **iTunes canonical path** — call `search_itunes` to find the canonical track name, check if that file exists. Catches tracks that were renamed after embedding.
3. **Expected path** — check the sanitized output path (`{title}.m4a`). Catches partially-downloaded files.

This means it's always safe to re-run `sync`.

### Monotonic bootstrapping (status preservation)

When `bootstrap_artist` scans the disk, it matches tracks based on expected and fuzzy filename patterns. However, after a track is downloaded, embedded, and renamed to its canonical iTunes title (which may differ significantly from the tracklist entry), a simple disk check would fail to find it, risking a downgrade back to `pending`.

To prevent this:
1. `bootstrap_artist` loads all existing database rows for the artist.
2. If a track is already marked `completed` in the database and its `file_path` still exists on disk, its status is preserved as `completed` regardless of disk scan results.

This guarantees that bootstrapping is strictly monotonic and never re-schedules successfully completed tracks for download.

### iTunes search caching

`search_itunes(artist, title)` is decorated with `@lru_cache(maxsize=256)`. The same artist+title pair will only hit the iTunes API once per process, regardless of how many times it's called (e.g., duplicate-check at download time + embedding).

### Sync delete

`bootstrap_artist(sync_delete=True)` does a single SQL `SELECT` of all DB queries for the artist, builds a set difference against the current tracklist, physically deletes their associated `.m4a` and `.lrc` files from disk, and bulk-deletes stale rows in one `executemany`. This keeps both the database and the filesystem as a true representation of the active tracklist.

### Thread model

Downloads run in a `ThreadPoolExecutor(max_workers=N)`. Metadata embedding runs in a separate `ThreadPoolExecutor(max_workers=1)` — sequential, because iTunes API calls are rate-sensitive and Mutagen file writes don't benefit from parallelism.

### File cleanup

After embedding:
- `cleanup_track_artifacts` removes intermediate files (e.g. `.webp` thumbnails, `.opus` if yt-dlp downloaded a different format) using exact-stem matching to avoid deleting remixes or variants.
- `cleanup_artist_dir` removes any non-music files from the artist directory, preserving `.m4a`, `.lrc`, `.csv`, `.txt`, `.spotdl`.

---

## Configuration resolution

| Priority | Source |
|----------|--------|
| 1 (highest) | Environment variable at runtime |
| 2 | `.env` file (loaded by `python-dotenv`) |
| 3 (lowest) | Hardcoded default in `config.py` |
