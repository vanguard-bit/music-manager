# Modular Music Manager Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean the workspace and restructure the monolithic single-file application into a highly professional, modular, database-driven Python package named `music_manager` that downloads songs directly to `/mnt/hdd/music/` and tracks sync status in a centralized SQLite database.

**Architecture:**
- **`music_manager/config.py`**: Global constant paths, virtual environment configs, and `.env` credentials loading.
- **`music_manager/database.py`**: Centralized SQLite connections, tables schema, and the `Auto-Sync Bootstrapper` that reconciles CSV/TXT tracklists against disk files.
- **`music_manager/metadata.py`**: iTunes tag embedding, mutagen tagging, and LRCLIB sidecar synced lyrics scraping.
- **`music_manager/downloader.py`**: Concurrent downloader engine using `ThreadPoolExecutor` and `yt-dlp`.
- **`music_manager/cli.py` & `tui.py`**: Argument parsing and interactive Rich dashboards showing collection stats.
- **`main.py`**: Core entrypoint.
- **`archive/`**: Archive folder containing all old reference files.

**Tech Stack:** Python 3.13, SQLite3, pytest, mutagen, Rich, yt-dlp, spotdl

---

## File Structure Map
* **New**: [music_manager/config.py](file:///mnt/hdd/songs/spotify-dl/music_manager/config.py) — Application directory and credential configs.
* **New**: [music_manager/database.py](file:///mnt/hdd/songs/spotify-dl/music_manager/database.py) — SQLite schemas and autosync track bootstrapper.
* **New**: [music_manager/metadata.py](file:///mnt/hdd/songs/spotify-dl/music_manager/metadata.py) — iTunes caching, Mutagen embedder, and lyrics sidecars.
* **New**: [music_manager/downloader.py](file:///mnt/hdd/songs/spotify-dl/music_manager/downloader.py) — Thread pools and yt-dlp executors.
* **New**: [music_manager/cli.py](file:///mnt/hdd/songs/spotify-dl/music_manager/cli.py) — CLI parsing.
* **New**: [music_manager/tui.py](file:///mnt/hdd/songs/spotify-dl/music_manager/tui.py) — TUI Rich panels.
* **New**: [main.py](file:///mnt/hdd/songs/spotify-dl/main.py) — Application bootstrapper.
* **New**: [test/test_database.py](file:///mnt/hdd/songs/spotify-dl/test/test_database.py) — SQLite and bootstrapper tests.
* **New**: [test/test_metadata.py](file:///mnt/hdd/songs/spotify-dl/test/test_metadata.py) — Caching and tagging tests.
* **New**: [test/test_downloader.py](file:///mnt/hdd/songs/spotify-dl/test/test_downloader.py) — Download queue tests.

---

### Task 1: Scaffolding & Environment Setup

**Files:**
- Modify: `requirements.txt`
- Move: `artist_manager.py`, `metadata_embedder.py`, `test_artist_manager.py` to `archive/`
- Create: `music_manager/__init__.py`, `music_manager/config.py`, `main.py`

- [ ] **Step 1: Archive old monolithic files**
  Create directory `archive/` and move the old codebase files into it so the workspace is completely clean.
  ```bash
  mkdir -p archive
  mv artist_manager.py archive/
  mv metadata_embedder.py archive/
  mv test_artist_manager.py archive/
  mv docs archive/
  ```

- [ ] **Step 2: Create the music_manager package**
  Create the folder `music_manager` and write an empty `__init__.py`:
  ```bash
  mkdir -p music_manager
  touch music_manager/__init__.py
  ```

- [ ] **Step 3: Implement config.py**
  Create `music_manager/config.py` with default global paths and dotenv credential loader:
  ```python
  import os
  from dotenv import load_dotenv

  MUSIC_DIR = "/mnt/hdd/music"
  DB_PATH = os.path.join(MUSIC_DIR, "music_manager.db")
  COOKIES_PATH = "/mnt/hdd/songs/spotify-dl/songs/ytcookies.txt"

  # Ensure base directories exist
  os.makedirs(MUSIC_DIR, exist_ok=True)

  def load_spotify_credentials(env_path=".env"):
      if os.path.exists(env_path):
          load_dotenv(env_path, override=True)
      return {
          "client_id": os.getenv("SPOTIFY_CLIENT_ID"),
          "client_secret": os.getenv("SPOTIFY_CLIENT_SECRET"),
      }
  ```

- [ ] **Step 4: Create main.py entrypoint**
  Create a temporary `main.py` at root:
  ```python
  import sys
  from music_manager.config import MUSIC_DIR

  def main():
      print("Music Manager Initialized.")
      print(f"Target Directory: {MUSIC_DIR}")

  if __name__ == "__main__":
      main()
  ```

- [ ] **Step 5: Run main.py and verify scaffolding**
  Run: `python main.py`
  Expected Output: "Music Manager Initialized." followed by the path of `/mnt/hdd/music`.

- [ ] **Step 6: Commit Task 1**
  ```bash
  git add archive/ music_manager/config.py music_manager/__init__.py main.py
  git commit -m "chore: scaffold project structure and archive old monolith files"
  ```

---

### Task 2: Central SQLite Database & Auto-Sync Bootstrapper

**Files:**
- Create: `music_manager/database.py`
- Create: `test/test_database.py`

- [ ] **Step 1: Write SQLite schema and connection pool**
  Create `music_manager/database.py` implementing connection context, table creation, and the Bootstrapper logic:
  ```python
  import os
  import sqlite3
  import glob
  import csv
  from music_manager.config import DB_PATH, MUSIC_DIR
  from metadata_embedder import parse_track_query, sanitize_filename  # temporary import if not migrated, or port them

  def get_db_connection():
      conn = sqlite3.connect(DB_PATH)
      conn.row_factory = sqlite3.Row
      return conn

  def init_db():
      with get_db_connection() as conn:
          conn.execute("""
          CREATE TABLE IF NOT EXISTS artists (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              name TEXT UNIQUE NOT NULL,
              sanitized_name TEXT NOT NULL,
              created_at DATETIME DEFAULT CURRENT_TIMESTAMP
          );
          """)
          conn.execute("""
          CREATE TABLE IF NOT EXISTS tracks (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              artist_id INTEGER NOT NULL,
              spotify_uri TEXT UNIQUE,
              query TEXT NOT NULL,
              title TEXT NOT NULL,
              album TEXT,
              file_path TEXT,
              status TEXT NOT NULL,
              failure_reason TEXT,
              last_attempt DATETIME,
              created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
              FOREIGN KEY (artist_id) REFERENCES artists(id) ON DELETE CASCADE
          );
          """)
          conn.commit()
  ```

- [ ] **Step 2: Add database helper operations**
  Add helper functions to `music_manager/database.py`:
  - `get_or_create_artist(name)`
  - `upsert_track(artist_id, spotify_uri, query, title, status, file_path=None)`
  - `get_pending_tracks(artist_id)`

- [ ] **Step 3: Implement Auto-Sync Bootstrapper**
  Add `bootstrap_artist(artist_name)` to `database.py`. It:
  1. Locates CSV/TXT tracklists under `/mnt/hdd/music/<Artist Name>/`.
  2. Scans files in that directory (`*.m4a`).
  3. Reconciles and upserts them. If a file exists on disk, state is `completed`. If not, state is `pending`.

- [ ] **Step 4: Create database tests**
  Create `test/test_database.py` to assert correct SQLite schema insertion, and mock tracklist bootstrapping. Verify missing files are marked `pending`.

- [ ] **Step 5: Run tests and verify success**
  Run: `pytest test/test_database.py`
  Expected: PASS

- [ ] **Step 6: Commit Task 2**
  ```bash
  git add music_manager/database.py test/test_database.py
  git commit -m "feat: implement centralized sqlite database and auto-sync bootstrapper"
  ```

---

### Task 3: Caching Metadata & Synced Lyrics Module

**Files:**
- Create: `music_manager/metadata.py`
- Create: `test/test_metadata.py`

- [ ] **Step 1: Implement cached iTunes metadata retriever**
  Create `music_manager/metadata.py`. Import `lru_cache` and port the `search_itunes` lookups, tagging, and saving.
  Ensure it uses `MP4` and `MP4Cover` from `mutagen`.

- [ ] **Step 2: Port LRCLIB synced lyrics scraper**
  In `metadata.py`, implement `fetch_synced_lyrics` and saving to `.lrc` sidecars using the safe `basename + "."` prefix cleaning to avoid data loss for remixes.

- [ ] **Step 3: Create metadata unit tests**
  Create `test/test_metadata.py` mocking iTunes search and verifying that metadata is cached and embedded correctly, and that sidecar lyrics do not delete remix files.

- [ ] **Step 4: Run metadata tests**
  Run: `pytest test/test_metadata.py`
  Expected: PASS

- [ ] **Step 5: Commit Task 3**
  ```bash
  git add music_manager/metadata.py test/test_metadata.py
  git commit -m "feat: migrate and optimize metadata embedder and lyrics scraper"
  ```

---

### Task 4: Parallel Downloader Engine

**Files:**
- Create: `music_manager/downloader.py`
- Create: `test/test_downloader.py`

- [ ] **Step 1: Write download_single_track runner**
  Create `music_manager/downloader.py` containing `download_single_track` which calls `yt-dlp` using `subprocess.run`, checking the database status first to skip already downloaded/canonical files.

- [ ] **Step 2: Write run_yt_download queue executor**
  Implement the concurrent executor in `downloader.py` using `ThreadPoolExecutor`. It polls pending tracks, downloads, embeds, and updates the database row `status` to `completed` or `failed` with error details upon exit.

- [ ] **Step 3: Add downloader tests**
  Write tests in `test/test_downloader.py` mocking downloads and verifying database status updates on completion.

- [ ] **Step 4: Verify downloader tests**
  Run: `pytest test/test_downloader.py`
  Expected: PASS

- [ ] **Step 5: Commit Task 4**
  ```bash
  git add music_manager/downloader.py test/test_downloader.py
  git commit -m "feat: implement concurrent downloader queue engine linked to SQLite"
  ```

---

### Task 5: Rich TUI & CLI Dashboard Frontends

**Files:**
- Create: `music_manager/cli.py`, `music_manager/tui.py`
- Modify: `main.py`

- [ ] **Step 1: Implement argument parser in cli.py**
  Create `music_manager/cli.py` with standard `argparse` configurations mapping actions, directories, threads, and formats.

- [ ] **Step 2: Implement Rich interactive TUI in tui.py**
  Create `music_manager/tui.py` containing interactive terminal selections. Display clean summary statistics pulled directly from the SQLite database.

- [ ] **Step 3: Connect TUI & CLI in main.py**
  Update `main.py` to route to `cli.py` or `tui.py` depending on command line arguments.

- [ ] **Step 4: Run the full test suite**
  Run: `pytest`
  Expected: All tests pass.

- [ ] **Step 5: Commit final CLI/TUI frontend**
  ```bash
  git add music_manager/cli.py music_manager/tui.py main.py
  git commit -m "feat: implement premium Rich TUI dashboard and CLI parser"
  ```

---

## Verification Plan

### Automated Tests
- Run full modular test suite: `pytest`
- Verify 100% test pass rate across SQLite models, metadata caches, downloader queues, and frontends.

### Manual Verification
- Run `python main.py` to launch TUI.
- Enter "Lana Del Rey".
- Verify it automatically bootstraps the 301 files and CSV list from `/mnt/hdd/music/Lana Del Ray/` into the global SQLite database `/mnt/hdd/music/music_manager.db`.
- Check database content manually: `sqlite3 /mnt/hdd/music/music_manager.db "SELECT count(*), status FROM tracks GROUP BY status;"`
