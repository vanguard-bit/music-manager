# Music Discography Manager Design Specification

An advanced, modular, database-driven CLI/TUI utility to search, download, embed metadata, and sync complete music discographies from Spotify and YouTube, organizing them directly into a centralized directory `/mnt/hdd/music/`.

---

## 1. Project Context & Restructuring

Due to the growth of features (TUI, SQLite state management, custom YouTube downloaders, lyrics scraping, and concurrent executors), the application will be restructured from a single script into a professional, modular Python package named `music_manager`.

Old monolithic files (`artist_manager.py`, `metadata_embedder.py`, and `test_artist_manager.py`) will be completely archived into an `archive/` folder for reference, clearing the workspace.

---

## 2. Directory Structure

All application source code is organized within the `music_manager/` package. Songs and metadata databases reside directly in `/mnt/hdd/music/`.

```
/mnt/hdd/songs/spotify-dl/  (Project Directory)
├── .env                     # Spotify credentials
├── requirements.txt         # Package dependencies
├── main.py                  # CLI/TUI Entrypoint
├── archive/                 # Reference Archive
│   ├── artist_manager.py
│   ├── metadata_embedder.py
│   ├── test_artist_manager.py
│   └── docs/
├── test/                    # Suite of unit tests
│   ├── test_database.py
│   ├── test_downloader.py
│   └── test_metadata.py
└── music_manager/           # Main Python package
    ├── __init__.py
    ├── config.py            # Directories, settings, and venv configuration
    ├── database.py          # SQLite database schema, connections, and upserts
    ├── downloader.py        # yt-dlp downloading and concurrent executors
    ├── metadata.py          # iTunes API lookups, mutagen ID3 tagging
    ├── spotdl_client.py     # spotdl subcommand execution
    ├── cli.py               # command-line arguments wrapper
    └── tui.py               # Rich interactive TUI terminal dashboard
```

---

## 3. Database Schema (`music_manager/database.py`)

A centralized database file will be stored at `/mnt/hdd/music/music_manager.db`.

```sql
-- Artists Table
CREATE TABLE IF NOT EXISTS artists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    sanitized_name TEXT NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- Tracks Table
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artist_id INTEGER NOT NULL,
    spotify_uri TEXT UNIQUE,
    query TEXT NOT NULL,         -- e.g., "Lana Del Rey - Born To Die"
    title TEXT NOT NULL,
    album TEXT,
    file_path TEXT,             -- e.g., "/mnt/hdd/music/Lana Del Rey/Born To Die.m4a"
    status TEXT NOT NULL,       -- 'pending', 'completed', 'failed'
    failure_reason TEXT,
    last_attempt DATETIME,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (artist_id) REFERENCES artists(id) ON DELETE CASCADE
);
```

---

## 4. Component Design

### 4.1. Config Module (`music_manager/config.py`)
- Sets global constant paths:
  - `MUSIC_DIR = "/mnt/hdd/music"`
  - `DB_PATH = "/mnt/hdd/music/music_manager.db"`
  - `COOKIES_PATH = "/mnt/hdd/songs/spotify-dl/songs/ytcookies.txt"`
- Ensures that the target directories exist.
- Loads Spotify credentials from `.env` securely.

### 4.2. Database & Bootstrapper Module (`music_manager/database.py`)
- Initializes SQLite tables using connection pools/contexts.
- **Autosync Bootstrapper**:
  - Scans `/mnt/hdd/music/<Artist>/` for existing `.m4a` files.
  - Scans `/mnt/hdd/music/<Artist>/` for CSV tracklists or text tracklists.
  - Matches tracklists against physical files on disk:
    - If a track in the tracklist exists on disk (either matching the original expected name or the iTunes canonical name), it is inserted as `completed` with its active file path.
    - If a track in the tracklist is missing from disk, it is inserted as `pending`, marking it as a failed or skipped track that needs to be downloaded.

### 4.3. Downloader Module (`music_manager/downloader.py`)
- Reads the queue of `pending` tracks from the SQLite database.
- Implements parallel executing threads using `ThreadPoolExecutor`.
- Triggers a custom `yt-dlp` shell runner.
- After a successful download, submits the file to the metadata embedder thread.

### 4.4. Metadata & Lyrics Module (`music_manager/metadata.py`)
- Searches the iTunes Search API using `urllib.request`.
- Implements `functools.lru_cache` to cache search parameters, resolving canonical titles.
- Embeds metadata tags (Artwork, title, artists, collection, track/disc count, release date, lyrics) using `mutagen.mp4.MP4`.
- Searches and saves synced lyrics (`.lrc` sidecars) from LRCLIB.
- Cleans up temporary artifacts using `basename + "."` matching.

### 4.5. CLI & TUI Modules (`music_manager/cli.py` & `music_manager/tui.py`)
- Parsers for command-line options.
- TUI displays elegant dashboards using the `rich` library.
- Renders tables displaying total collection counts, percentage completed, and details of failures that can be retried.

---

## 5. Verification Plan

1. **Database Bootstrapping Test**:
   - Create a temp mock directory with a track CSV containing 3 songs (2 present on disk, 1 missing).
   - Verify that running bootstrap inserts 3 database rows, with 2 marked `completed` and 1 marked `pending`.
2. **Download & Skip Test**:
   - Run the downloader and ensure it completely skips the 2 `completed` tracks, downloading only the single `pending` track, updating its DB status to `completed` upon success.
3. **Prefix Safety Verification**:
   - Run cleanup and assert that other variant files (like remixes) sharing a common prefix are not deleted.
