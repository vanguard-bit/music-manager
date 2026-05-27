# CLI Reference

Complete reference for all `music-manager` subcommands.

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

1. Calls `bootstrap` with `sync_delete=True` — adds new tracks from the CSV, removes stale ones from the database, and physically deletes their files from disk.
2. Performs **instant in-memory hardlink deduplication** — checks if a pending track is already completed elsewhere in the library. If found, it creates a hardlink instead of downloading it, saving massive disk space and downloading in under a microsecond!
3. Downloads any remaining tracks with `status != 'completed'` concurrently using `yt-dlp`.
4. Embeds iTunes metadata and synced lyrics after each download.
5. Cleans up artefacts from the collection folder.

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

**Default behaviour (sync mode):** Tracks in the DB but absent from the current CSV/TXT are deleted from the database and their physical `.m4a` and `.lrc` files are deleted from disk. This mirrors what `sync` does before downloading.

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

Removes track records from the SQLite database **and** physically deletes their `.m4a` audio files and sidecar `.lrc` lyrics files from disk.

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
