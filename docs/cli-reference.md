# CLI Reference

Complete reference for all `music-manager` subcommands.

Install the CLI with `pip install -e .` (or `uv sync`), then run `music-manager <command> …`. Most commands are also available as `python main.py <command> …` from the project root. The interactive TUI is **`python main.py tui` only** (not registered as a `music-manager` subcommand).

### Subcommands

| Command | Purpose |
|---------|---------|
| `sync` | Bootstrap (sync mode) + download pending tracks |
| `bootstrap` | Seed DB from tracklist without downloading |
| `status` | Track counts per collection |
| `list` | All artists and playlists in the DB |
| `remove` | Remove DB rows; files untouched |
| `delete` | Remove DB rows and delete files |
| `repair-paths` | Rename files to canonical iTunes titles |
| `repair-lyrics` | Detect and fix lyrics sync drift (offset; optional redownload / ASR) |
| `re-embed` | Re-tag existing files (no yt-dlp) |
| `romanize-lrc` | Romanize `.lrc` for one collection (rules or AI) |
| `romanize-embed` | Library-wide AI romanize + lyrics-only M4A embed |
| `export-m3u` | Write playlist `.m3u` + missing CSV |
| `cleanup-playlist-links` | Delete legacy playlist-local audio |
| `pull-playlist` | Fetch Spotify playlist → `playlist.csv` (optional extra) |

---

## Global behaviour

### `-p` / `--playlist`

For subcommands that take a collection `name`, pass `-p` / `--playlist` to target a playlist:

- Filesystem: `MUSIC_DIR/playlist/<name>/` instead of `MUSIC_DIR/artist/<name>/`
- Database: rows where `is_playlist = 1`

### Collection names (artist vs playlist)

**Names are globally unique** across artists and playlists. You cannot have an artist `chill` and a playlist `chill` at the same time. If bootstrap or pull tries to create a conflicting name, you get a clear error — rename one side (e.g. playlist `chill-spotify`) or remove the empty duplicate DB row / folder.

### Environment

| Variable | Default | Purpose |
|----------|---------|---------|
| `MUSIC_DIR` | `/mnt/hdd/music` | Library root |
| `DB_PATH` | `$MUSIC_DIR/music_manager.db` | SQLite database |

Set both when pointing at production vs a test library.

### Administrative DB cleanup

For empty collection stubs, duplicate-name conflicts, or bulk DB-only track deletion, use the **separate** admin script (not part of `music-manager`):

```bash
python scripts/db_admin.py inspect
python scripts/db_admin.py collection remove chill --artist --apply
```

Dry-run by default; dependency-ordered deletes; no `DROP TABLE` / schema changes. See [admin-db.md](admin-db.md).

### Tab completion

Requires argcomplete registration once per shell:

```bash
eval "$(register-python-argcomplete music-manager)"
```

Completes: subcommands, collection `name` (from disk + DB), `sync`/`pull-playlist` `--format`, browser flags (`chrome`, `firefox`, …). `pull-playlist` does not complete `--url` (arbitrary Spotify URLs).

---

## `sync` — Download and sync an artist or playlist

Re-reads the tracklist, syncs the database, and downloads all pending tracks.

```
python main.py sync <name> [-p] [--threads N] [--format FMT] [--cookies-from-browser BROWSER]
```

| Argument | Default | Description |
|----------|---------|-------------|
| `name` | required | Collection name — must match the folder name under `MUSIC_DIR/artist` (or `MUSIC_DIR/playlist`) |
| `-p`, `--playlist` | off | Target a playlist instead of an artist |
| `--threads N` | `3` | Number of concurrent yt-dlp download threads |
| `--format FMT` | `m4a` | Audio format passed to yt-dlp (`m4a`, `mp3`, `opus`, etc.) |
| `--cookies-from-browser BROWSER` | — | Extract cookies from a live browser session (`firefox`, `chrome`, `brave`, etc.) |
| `--no-sync-delete` | off | Only upsert tracklist rows — do not remove DB tracks (or delete files) missing from the tracklist |

**What it does:**

1. Calls `bootstrap` with `sync_delete=True` — adds new tracks from the CSV and removes stale rows. Physical deletion is guarded so shared canonical paths are preserved when still referenced.
2. For playlists, runs **reference-only deduplication** — if a track is already completed elsewhere, it reuses the canonical artist file path (no duplicate playlist audio path). For artists, normal local-path checks still apply.
3. Downloads any remaining tracks with `status != 'completed'` concurrently using `yt-dlp`.
4. Embeds iTunes metadata and synced lyrics after each download (album-first when `tracks.album` is set from CSV).
5. Cleans up artefacts from the collection folder. Playlist sync also exports `<playlist>.m3u` and `<playlist>.missing.csv`.

**Downloader edge-case behavior:**
- For punctuation-only titles (e.g. `!!!!!!!`), if the first YouTube search returns no items, sync retries once with album context (`<artist> <album> intro`).
- `No download needed` can still appear even when the exact query title file is not present; this indicates canonical-file reuse from dedup (same track resolved under canonical naming).

**Exit codes:** `0` on success, `1` on any failure.

**Examples:**

```bash
# Sync an artist
python main.py sync "Sabrina Carpenter"

# Sync a playlist using 5 threads
python main.py sync "Chill Hits" --playlist --threads 5

# Sync using cookies from firefox
python main.py sync "Mood Booster" -p --cookies-from-browser firefox
```

---

## `bootstrap` — Seed database without downloading

Reads the tracklist, upserts tracks into the DB, and marks any files already on disk as `completed`. Does **not** start any downloads.

```
python main.py bootstrap <name> [-p] [--no-sync-delete]
```

| Argument | Default | Description |
|----------|---------|-------------|
| `name` | required | Artist or playlist name |
| `-p`, `--playlist` | off | Target a playlist instead of an artist |
| `--no-sync-delete` | off | If set, only upserts — never removes tracks or deletes files missing from the tracklist |

**Default behaviour (sync mode):** Tracks in the DB but absent from the current CSV/TXT are deleted from the database. File deletion is shared-reference aware and skips paths still referenced by other rows.

**With `--no-sync-delete`:** Only adds and updates — safe for incremental seeding when you don't want to clean up old entries or delete files.

**Name conflicts:** Fails with a readable error if an artist (or playlist) with the same name already exists under the other type.

**Examples:**

```bash
# Bootstrap an artist
python main.py bootstrap "Sabrina Carpenter"

# Bootstrap a playlist without deleting missing files
python main.py bootstrap "Chill Hits" -p --no-sync-delete
```

---

## `status` — Show track statuses

Prints a summary table of `completed`, `pending`, and `failed` track counts for an artist or playlist.

```
python main.py status <name> [-p] [--show-failed]
```

| Argument | Default | Description |
|----------|---------|-------------|
| `name` | required | Artist or playlist name |
| `-p`, `--playlist` | off | Target a playlist instead of an artist |
| `--show-failed` | off | Print a second table listing each failed track and its failure reason |

**Examples:**

```bash
# Get status for an artist
python main.py status "Sabrina Carpenter"

# Get status for a playlist showing failed tracks
python main.py status "Chill Hits" --playlist --show-failed
```

---

## `list` — List all artists and playlists

Prints two separate tables displaying every artist and playlist in the database with their respective track statistics.

```
python main.py list
```

No arguments or flags.

---

## `remove` — Remove tracks from the database (safe)

Removes track records from the SQLite database. **Physical files on disk are left completely untouched.**

```
python main.py remove <name> [-p] (--track TITLE | --failed | --all)
```

Exactly one of the three flags (`--track`, `--failed`, or `--all`) is required.

| Flag / Option | Description |
|---------------|-------------|
| `-p`, `--playlist` | Target a playlist instead of an artist |
| `--track TITLE` | Remove tracks whose title **or** query contains `TITLE` (case-insensitive) from the DB. Files on disk are untouched. |
| `--failed` | Remove all failed tracks for this artist/playlist from the DB. Files on disk are untouched. |
| `--all` | Remove ALL tracks for this artist/playlist from the DB. Files on disk are untouched. |

**Examples:**

```bash
# Remove one track record from a playlist in the DB
python main.py remove "Chill Hits" --playlist --track "Feather"

# Clear failed track entries for an artist in the DB
python main.py remove "Sabrina Carpenter" --failed

# Clear all track entries for an artist in the DB
python main.py remove "Sabrina Carpenter" --all
```

---

## `delete` — Delete tracks from database AND disk (destructive)

Removes track records from the SQLite database and attempts to physically delete their `.m4a`/`.lrc` files.

```
python main.py delete <name> [-p] (--track TITLE | --failed | --all)
```

Exactly one of the three flags (`--track`, `--failed`, or `--all`) is required.

| Flag / Option | Description |
|---------------|-------------|
| `-p`, `--playlist` | Target a playlist instead of an artist |
| `--track TITLE` | Delete tracks whose title **or** query contains `TITLE` (case-insensitive). Removes both DB entries and physical files on disk. |
| `--failed` | Delete all failed tracks for this artist/playlist, removing partial files from disk and cleaning DB entries. |
| `--all` | Delete ALL tracks for this artist/playlist, purging all audio/lyrics files from disk. The collection folder itself remains. |

**Examples:**

```bash
# Delete a specific track from disk and database
python main.py delete "Chill Hits" --playlist --track "Feather"

# Purge failed files and database tracks for an artist
python main.py delete "Sabrina Carpenter" --failed

# Wipe all tracks for an artist from DB and disk
python main.py delete "Sabrina Carpenter" --all
```

**Safety guards:**
- Shared-reference protection: if another DB row still references a `file_path`, that file is not deleted.
- Playlist mode restricts physical deletion to files inside `playlist/<name>/`.

---

## `tui` — Interactive dashboard

Opens the Rich terminal TUI. Group and display playlists and artists in separate panels.

```
python main.py tui
```

> Not available as `music-manager tui` — use `main.py` or `from music_manager.tui import run_tui`.

| Screen | Navigation |
|--------|-----------|
| Collections list | Continuously numbered across both Artists and Playlists. Type a number and press Enter; `q` to quit |
| Collection detail | `s` to sync, `b` to go back, `q` to quit |
| Sync | Enter thread count, then watch live output |

Ctrl+C exits cleanly from any screen.

---

## `repair-paths` — Rename files to canonical titles

For **completed** tracks, looks up iTunes metadata, renames `.m4a` / `.lrc` files inside the collection folder to the canonical title, and updates `file_path` in the database.

```
music-manager repair-paths <name> [-p] [--dry-run]
```

| Argument | Default | Description |
|----------|---------|-------------|
| `name` | required | Artist or playlist name |
| `-p`, `--playlist` | off | Target a playlist instead of an artist |
| `--dry-run` | off | Preview renames and DB updates without writing changes |

**Notes:**

- Only renames files inside the target collection directory. In reference-only playlists, canonical artist files are not renamed from playlist repair.
- Uses album from the DB when available for metadata lookup.

**Examples:**

```bash
music-manager repair-paths "Sabrina Carpenter"
music-manager repair-paths "Chill Hits" -p --dry-run
```

---

## `romanize-lrc` — Romanize sidecar `.lrc` (one collection)

Converts native-script synced lyrics in **sidecar `.lrc` files** to Latin. **Does not** change M4A tags, filenames, or the database.

See **[romanize-lyrics.md](romanize-lyrics.md)** for selection rules, AI marker, and Gemma concurrency.

```
music-manager romanize-lrc <name> [-p] (--all | --track TITLE [TITLE …])
    [--method rules|ai] [--dry-run] [--backup] [--threads N] [--no-informal-hindi]
```

| Argument | Default | Description |
|----------|---------|-------------|
| `--method` | `rules` | `rules` = offline Aksharamukha/indic; `ai` = Gemma (`GEMINI_API_KEY`) |
| `--dry-run` | off | Preview without writing |
| `--backup` | off | `.lrc.bak` before first overwrite per file |
| `--threads N` | `3` | Parallel workers (**rules only**; `--method ai` is always **1** concurrent request) |
| `--no-informal-hindi` | off | Disable `tuma`→`tum` etc. (rules only) |

**File selection (per track’s `.lrc`):**

- Skip if **≤20%** of letters are Indic script (English, ASCII romanized, short Indic chorus).
- Skip if already contains `[by:music-manager — AI-romanized; …]` (AI method only adds this marker).
- Skip if no sidecar `.lrc` next to the audio file.

**Gemma:** `--method ai` → **1** API request at a time, **1 request per song** (full file).

**Examples:**

```bash
music-manager romanize-lrc "Pritam" --all --dry-run
music-manager romanize-lrc "Pritam" --all --backup --method rules --threads 5
music-manager romanize-lrc "Pritam" --track "Channa Mereya" --method ai --backup
```

Install: `pip install -e ".[romanize]"` or `".[romanize-ai]"`.

---

## `romanize-embed` — Library-wide AI romanize + lyrics-only embed

Scans **`MUSIC_DIR`** for qualifying lyrics:

- Sidecar **`.lrc`** (with matching `.m4a`), then  
- **`.m4a`** with embedded plain lyrics and **no** sidecar `.lrc`

Romanizes with Gemma, then:

1. Writes/updates romanized `.lrc` (with AI disclaimer tag; plain sources get line-only text, no fake timestamps)  
2. Embeds **only** `\xa9lyr` on the matching `.m4a` via `embed_lyrics_only()`  

**Never** calls `re-embed` — no iTunes/LRCLIB, no tag clear, no rename.

See **[romanize-lyrics.md](romanize-lyrics.md)** for the full workflow.

```
music-manager romanize-embed [--dry-run] [--backup] [--workers N] [--limit N]
    [--min-indic-percent PCT] [--music-dir PATH] [--model ID]
```

| Argument | Default | Description |
|----------|---------|-------------|
| `--workers N` | **`2`** | **Max concurrent Gemma API requests** (semaphore) |
| `--dry-run` | off | Scan/count/list only; no API, no writes |
| `--backup` | off | `.lrc.bak` before first overwrite |
| `--limit N` | none | Process at most N files (testing) |
| `--min-indic-percent` | **`20`** | Process only if **>** PCT% of letters are Indic |
| `--music-dir` | `$MUSIC_DIR` | Library root to scan |
| `--model` | `gemma-4-31b-it` | Gemini model id |

**Gemma concurrency (default):**

| Setting | Value |
|---------|--------|
| Concurrent in-flight requests | **`2`** (`--workers 2`) |
| Requests per song | **`1`** (entire `.lrc` in one `generateContent` call) |

Example: 100 qualifying songs ≈ 100 API calls, ~2 running at once by default.

Requires: `pip install -e ".[romanize-ai]"` and **`GEMINI_API_KEY`** (or `GOOGLE_API_KEY`). **Does not use ADC** — see [romanize-lyrics.md](romanize-lyrics.md#api-key-required-for-ai-commands).

**Dry-run output** includes: `.lrc` / plain-in-M4A scan counts, `to process`, `from embedded plain lyrics`, `below threshold`, `already AI-marked`, `no .m4a`, `no lyrics tag`.

**Examples:**

```bash
music-manager romanize-embed --dry-run
music-manager romanize-embed --limit 5 --backup
music-manager romanize-embed --backup --workers 2
music-manager romanize-embed --workers 1 --min-indic-percent 25   # gentler on free tier
```

---

## `repair-lyrics` — Detect and fix lyrics sync drift

Compares each **completed** track’s audio length to an iTunes/LRCLIB reference duration and repairs synced `.lrc` sidecars when drift is detected. **Default:** offset-only (shift timestamps); does not re-download unless `--redownload`.

```
music-manager repair-lyrics <name> [-p] (--all | --track TITLE [TITLE …])
    [--dry-run] [--redownload] [--asr] [--backup] [--threads N]
```

Exactly one of `--all` or `--track` is required.

| Argument | Default | Description |
|----------|---------|-------------|
| `name` | required | Artist or playlist name |
| `-p`, `--playlist` | off | Target a playlist instead of an artist |
| `--all` | — | Repair all completed tracks in the collection |
| `--track TITLE …` | — | Repair tracks whose title or query contains any `TITLE` (case-insensitive). Pass multiple titles for a batch. |
| `--dry-run` | off | Report drift and planned actions without writing |
| `--redownload` | off | Re-download audio when wrong-cut drift (>12 s) is detected; re-fetch LRCLIB synced lyrics; keep existing tags/artwork |
| `--asr` | off | Use local Whisper (`faster-whisper`) for low-confidence first-line alignment |
| `--backup` | off | Write `.lrc.bak` before first overwrite per file |
| `--threads N` | `3` | Concurrent repair workers (`1` = sequential) |

**Classification (see [metadata-and-lyrics.md](metadata-and-lyrics.md)):**

| Drift | Action (default) | With `--redownload` |
|-------|------------------|---------------------|
| ≤ 5 s | OK, no change | — |
| 5–12 s | Shift LRC timestamps + re-embed lyrics tag | — |
| > 12 s | Flagged (`needs --redownload`) | Duration-filtered yt-dlp + new synced LRC |

**ASR:** requires `pip install -e ".[lyrics-repair]"`. If `--asr` is set and `faster-whisper` is missing, the command exits immediately with an install hint. Optional env: `MUSIC_MANAGER_WHISPER_MODEL` (default `base`).

**Output:** Rich table (Track, Status, Delta, Notes) plus summary counts: `ok`, `offset`, `redownloaded`, `flagged`, `redownload_failed`, `romanize_failed`, `skipped_no_lrc`.

**Exit codes:** `0` on success (including flagged tracks); `1` if the collection is missing or `--asr` without the optional extra.

**Examples:**

```bash
# Preview an entire artist library
music-manager repair-lyrics "Pritam" --all --dry-run

# Fix offset drift on one track
music-manager repair-lyrics "Pritam" --track "Channa Mereya" --backup

# Wrong-cut repair with audio redownload
music-manager repair-lyrics "Pritam" --all --redownload --backup --threads 1

# Low-confidence alignment via Whisper
pip install -e ".[lyrics-repair]"
music-manager repair-lyrics "Pritam" --track "Kesariya" --asr --backup
```

---

## `re-embed` — Re-embed metadata on existing files

Re-fetches iTunes metadata and LRCLIB lyrics, writes M4A tags, renames to the canonical title, and updates the database. **Does not run yt-dlp** — use this when files are already on disk but untagged, failed embed, or have wrong tags.

```
music-manager re-embed <name> [-p] (--all | --failed | --track TITLE [TITLE …]) [--threads N] [--dry-run]
```

Exactly one of `--all`, `--failed`, or `--track` is required.

| Argument | Default | Description |
|----------|---------|-------------|
| `name` | required | Artist or playlist name |
| `-p`, `--playlist` | off | Target a playlist instead of an artist |
| `--all` | — | Re-embed every track in the collection |
| `--failed` | — | Re-embed only `failed` tracks that still have a file on disk |
| `--track TITLE …` | — | Re-embed tracks whose title or query contains any `TITLE` (case-insensitive). Pass multiple titles for a batch. |
| `--threads N` | `3` | Concurrent embed workers (`1` = sequential) |
| `--dry-run` | off | Show progress and counts without writing tags or DB changes |

**What it does:**

1. Selects tracks from the database (`--all` or substring match on `--track`).
2. Finds each `.m4a` in the collection folder (DB path or fuzzy filename match).
3. Calls `resolve_itunes_metadata` using the **artist from the track query** (`Artist - Title`), not the folder name.
4. Embeds tags, artwork (1200×1200, cached once per iTunes album), and synced lyrics from [LRCLIB](https://lrclib.net) (see [metadata-and-lyrics.md](metadata-and-lyrics.md)).
5. Sets `status = completed` on success or `failed` with a reason on failure.

**Performance:**

- **Parallel:** `--threads` runs multiple embeds at once (network-bound).
- **Art cache:** album cover is downloaded once per iTunes `collectionId`, then reused for every track on that album — no quality downgrade (same 1200×1200 JPEG as before).

**Exit codes:** `0` on success, `1` if any track failed (not in `--dry-run`).

**Examples:**

```bash
# Re-embed an entire artist library
music-manager re-embed "Lana Del Rey" --all --threads 5

# Fix a few tracks after a failed sync
music-manager re-embed "Lana Del Rey" --track "Diet Mountain Dew" "National Anthem"

# Preview what would run
music-manager re-embed "Lana Del Rey" --all --dry-run

# Playlist
music-manager re-embed "Chill Hits" -p --all
```

**When to use `re-embed` vs `sync`:**

| Situation | Command |
|-----------|---------|
| File missing, need YouTube download | `sync` |
| File exists, tags missing or wrong | `re-embed` |
| File exists, wrong filename only | `repair-paths` |

---

## `export-m3u` — Export playlist references

Exports a playlist as `<playlist>/<playlist>.m3u` using canonical file paths from DB and writes `<playlist>/<playlist>.missing.csv` for unresolved tracks.

```bash
music-manager export-m3u <playlist-name> [--fail-on-missing]
```

| Argument | Default | Description |
|----------|---------|-------------|
| `playlist-name` | required | Playlist collection name |
| `--fail-on-missing` | off | Exit non-zero when unresolved tracks exist |

**Notes:**
- M3U includes only existing files.
- Missing CSV includes unresolved rows (`query`, `status`, reason).

---

## `cleanup-playlist-links` — Remove legacy playlist audio files

Deletes `.m4a`/`.lrc` files inside a playlist folder after migrating to reference-only playlists.

```bash
music-manager cleanup-playlist-links <playlist-name> [--dry-run]
```

| Argument | Default | Description |
|----------|---------|-------------|
| `playlist-name` | required | Playlist collection name |
| `--dry-run` | off | Preview counts without deleting files |

**Safety:**
- Validates completed playlist rows point to existing canonical files before deletion.
- Removes files only from `playlist/<name>/` (never from artist folders).

---

## `pull-playlist` — Pull Spotify tracklist into `playlist.csv`

Optional feature. Requires browser session deps:

```bash
pip install -e ".[spotify-browser]"
```

Fetches tracks via Spotify Pathfinder (browser cookies) and writes `MUSIC_DIR/playlist/<name>/playlist.csv`. Core `bootstrap` / `sync` then read that CSV like any other playlist export.

```
music-manager pull-playlist <name> --url SPOTIFY_URL --browser BROWSER [options]
```

| Argument | Default | Description |
|----------|---------|-------------|
| `name` | required | Local playlist collection name (folder under `playlist/`) |
| `--url` | required | Spotify playlist URL or ID |
| `--browser` | required | Browser logged into Spotify (`firefox`, `chrome`, `brave`, `edge`, `opera`, `vivaldi`, `chromium`) |
| `--require-album` | off | Fail if any track has no album (reject embed-page fallback without albums) |
| `--bootstrap` | off | Run `bootstrap <name> -p` after writing CSV |
| `--sync` | off | Run `bootstrap` then `sync <name> -p` |
| `--threads N` | `3` | Passed to chained `sync` only |
| `--format FMT` | `m4a` | Passed to chained `sync` only |
| `--cookies-from-browser B` | — | YouTube cookies for chained `sync` only (not used for Spotify pull) |

**Source order (in `sources/spotify_browser.py`):** Pathfinder GraphQL (albums) → embed page (no albums) → REST v1 (often rate-limited). Use `--require-album` when you need reliable album metadata for Navidrome/Symphonium grouping.

**Examples:**

```bash
music-manager pull-playlist "Chill Hits" \
  --url "https://open.spotify.com/playlist/…" \
  --browser firefox

# Pull + seed DB + download in one go
music-manager pull-playlist "Chill Hits" \
  --url "https://open.spotify.com/playlist/…" \
  --browser firefox \
  --sync --cookies-from-browser firefox
```

**Architecture:** [contracts/playlist-source.md](contracts/playlist-source.md) · **User guide:** [spotify-browser-pull.md](spotify-browser-pull.md)
