# CLI Reference

Complete reference for all `music-manager` subcommands.

Install the CLI with `pip install -e .` or `uv sync`, then run `music-manager <command> …`. Equivalent: `python main.py <command> …` from the project root.

---

## Global Options

For any subcommand that operates on an artist, you can pass the `-p` / `--playlist` flag to target a playlist instead. When `--playlist` is set:
- The command targets `MUSIC_DIR/playlist/<name>/` instead of the regular artist directory `MUSIC_DIR/artist/<name>/`.
- The database lookup isolates tracks matching `is_playlist = 1`.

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

## `re-embed` — Re-embed metadata on existing files

Re-fetches iTunes metadata and LRCLIB lyrics, writes M4A tags, renames to the canonical title, and updates the database. **Does not run yt-dlp** — use this when files are already on disk but untagged, failed embed, or have wrong tags.

```
music-manager re-embed <name> [-p] (--all | --track TITLE [TITLE …]) [--threads N] [--dry-run]
```

Exactly one of `--all` or `--track` is required.

| Argument | Default | Description |
|----------|---------|-------------|
| `name` | required | Artist or playlist name |
| `-p`, `--playlist` | off | Target a playlist instead of an artist |
| `--all` | — | Re-embed every track in the collection |
| `--track TITLE …` | — | Re-embed tracks whose title or query contains any `TITLE` (case-insensitive). Pass multiple titles for a batch. |
| `--threads N` | `3` | Concurrent embed workers (`1` = sequential) |
| `--dry-run` | off | Show progress and counts without writing tags or DB changes |

**What it does:**

1. Selects tracks from the database (`--all` or substring match on `--track`).
2. Finds each `.m4a` in the collection folder (DB path or fuzzy filename match).
3. Calls `resolve_itunes_metadata` using the **artist from the track query** (`Artist - Title`), not the folder name.
4. Embeds tags, artwork (1200×1200, cached once per iTunes album), and synced lyrics.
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
