# CLI Reference

Complete reference for all `music-manager` subcommands.

---

## Global usage

```
music-manager <command> [options]
python main.py <command> [options]
```

---

## `sync` — Download and sync an artist

Re-reads the tracklist, syncs the database, and downloads all pending tracks.

```
python main.py sync <artist> [--threads N] [--format FMT] [--cookies-from-browser BROWSER]
```

| Argument | Default | Description |
|----------|---------|-------------|
| `artist` | required | Artist name — must match the folder name under `MUSIC_DIR` |
| `--threads N` | `3` | Number of concurrent yt-dlp download threads |
| `--format FMT` | `m4a` | Audio format passed to yt-dlp (`m4a`, `mp3`, `opus`, etc.) |
| `--cookies-from-browser BROWSER` | — | Extract cookies from a live browser session (`firefox`, `chrome`, `brave`, etc.) |

**What it does:**

1. Calls `bootstrap` with `sync_delete=True` — adds new tracks from the CSV, removes stale ones from the database, and physically deletes their files from disk.
2. Prints how many tracks were removed (if any).
3. Downloads all tracks with `status != 'completed'` concurrently.
4. Embeds iTunes metadata and synced lyrics after each download.
5. Cleans up artefacts from the artist folder.

**Exit codes:** `0` on success, `1` on any failure.

**Examples:**

```bash
python main.py sync "Sabrina Carpenter"
python main.py sync "Sabrina Carpenter" --threads 6
python main.py sync "Sabrina Carpenter" --cookies-from-browser firefox
python main.py sync "Taylor Swift" --threads 4 --format m4a
```

---

## `bootstrap` — Seed database without downloading

Reads the tracklist, upserts tracks into the DB, and marks any files already on disk as `completed`. Does **not** start any downloads.

```
python main.py bootstrap <artist> [--no-sync-delete]
```

| Argument | Default | Description |
|----------|---------|-------------|
| `artist` | required | Artist name |
| `--no-sync-delete` | off | If set, only upserts — never removes tracks or deletes files missing from the tracklist |

**Default behaviour (sync mode):** Tracks in the DB but absent from the current CSV/TXT are deleted from the database and their physical `.m4a` and `.lrc` files are deleted from disk. This mirrors what `sync` does before downloading.

**With `--no-sync-delete`:** Only adds and updates — safe for incremental seeding when you don't want to clean up old entries or delete files.

**Examples:**

```bash
python main.py bootstrap "Sabrina Carpenter"
python main.py bootstrap "Sabrina Carpenter" --no-sync-delete
```

---

## `status` — Show track statuses

Prints a summary table of `completed`, `pending`, and `failed` track counts for an artist.

```
python main.py status <artist> [--show-failed]
```

| Argument | Default | Description |
|----------|---------|-------------|
| `artist` | required | Artist name |
| `--show-failed` | off | Print a second table listing each failed track and its failure reason |

**Examples:**

```bash
python main.py status "Sabrina Carpenter"
python main.py status "Sabrina Carpenter" --show-failed
```

---

## `list` — List all artists

Prints a table of every artist in the database with their track counts.

```
python main.py list
```

No arguments or flags.

---

## `remove` — Remove tracks from the database

Removes the DB row **and** deletes the audio file and its sidecar `.lrc` from disk.

```
python main.py remove <artist> (--track TITLE | --failed | --all)
```

Exactly one of the three flags is required.

| Flag | Description |
|------|--------------|
| `--track TITLE` | Remove tracks whose title **or** query contains `TITLE` (case-insensitive). All matches are removed. Deletes each track's `.m4a` and `.lrc`. |
| `--failed` | Remove all failed tracks for this artist and delete their files. |
| `--all` | Remove ALL tracks for this artist, deleting all audio and `.lrc` files. The artist folder itself remains. |

**Examples:**

```bash
# Remove one track — deletes Feather.m4a + Feather.lrc
python main.py remove "Sabrina Carpenter" --track "Feather"
#   − Sabrina Carpenter - Feather
# ✓ Removed 1 track(s).  1 audio, 1 .lrc deleted.

# Clear all failures and their files so they can be retried
python main.py remove "Sabrina Carpenter" --failed
# ✓ Removed 3 failed track(s).  2 audio, 1 .lrc deleted.

# Wipe artist from DB and disk, then re-seed
python main.py remove "Sabrina Carpenter" --all
python main.py bootstrap "Sabrina Carpenter"
# (bootstrap will find no files → everything pending again)
```

---

## `tui` — Interactive dashboard

Opens the Rich terminal UI. Not a subcommand of argparse — intercepted before the parser.

```
python main.py tui
```

| Screen | Navigation |
|--------|-----------|
| Artist list | Type a number and press Enter; `q` to quit |
| Artist detail | `s` to sync, `b` to go back, `q` to quit |
| Sync | Enter thread count, then watch live output |

Ctrl+C exits cleanly from any screen.
