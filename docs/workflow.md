# Workflow Guide

A step-by-step guide to every task you'd do with Music Manager.

---

## Table of contents

1. [First-time setup for a new artist](#1-first-time-setup-for-a-new-artist)
2. [Downloading everything](#2-downloading-everything)
3. [Day-to-day sync](#3-day-to-day-sync)
4. [Removing tracks](#4-removing-tracks)
5. [Inspecting library status](#5-inspecting-library-status)
6. [Dealing with failed downloads](#6-dealing-with-failed-downloads)
7. [Using the interactive TUI](#7-using-the-interactive-tui)
8. [Cookies and rate limits](#8-cookies-and-rate-limits)
9. [Resetting an artist](#9-resetting-an-artist)
10. [Syncing playlists and space-saving hardlinks](#10-syncing-playlists-and-space-saving-hardlinks)

---

## 1. First-time setup for a new artist

**Goal:** Get a new artist's tracklist into the database and mark which songs are already downloaded.

```
/mnt/hdd/music/
└── artist/
    └── Sabrina Carpenter/
        └── playlist.csv          ← put your tracklist here first
```

```bash
# Bootstrap — reads the CSV/TXT, seeds the DB, marks existing files as completed
python main.py bootstrap "Sabrina Carpenter"
# ✓ Bootstrap complete for 'Sabrina Carpenter'.  42 tracks upserted, 0 removed.

# Check what's pending before downloading
python main.py status "Sabrina Carpenter"
```

> **Note:** `bootstrap` defaults to sync mode — it will also remove any DB tracks not in the current tracklist. Pass `--no-sync-delete` to only add, never remove.

---

## 2. Downloading everything

**Goal:** Download all tracks that aren't already on disk.

```bash
python main.py sync "Sabrina Carpenter"
```

What happens internally:

1. Re-reads the tracklist, updates the DB (adds new, removes stale).
2. Queries for all tracks with `status != 'completed'`.
3. Runs concurrent yt-dlp downloads (default: 3 threads).
4. After each download, embeds iTunes metadata (artwork, tags) and synced lyrics.
5. Renames the file to the canonical iTunes title.
6. Cleans up any leftover yt-dlp artefacts (`.webp`, intermediate formats).

```bash
# More threads for faster downloads
python main.py sync "Sabrina Carpenter" --threads 6

# Use Firefox cookies if YouTube is rate-limiting
python main.py sync "Sabrina Carpenter" --cookies-from-browser firefox

# Different output format
python main.py sync "Sabrina Carpenter" --format mp3
```

---

## 3. Day-to-day sync

**Goal:** You've updated your Spotify playlist and exported a new CSV. Sync the library to match.

```bash
# Replace the CSV in the artist folder, then:
python main.py sync "Sabrina Carpenter"
```

`sync` is a true sync — it does all three in one command:

| Step | What happens |
|------|-------------|
| **Add** | New tracks in the CSV that aren't in the DB are inserted as `pending` |
| **Remove** | Tracks in the DB that are no longer in the CSV are deleted from the database and their audio/lyrics files are deleted from disk |
| **Download** | All `pending` tracks are downloaded and embedded |

Files already on disk are **never re-downloaded** — the DB and filesystem are checked first.

> **Sync is fully destructive for removed tracks** — when a track disappears from the tracklist, both its DB row and physical `.m4a` and `.lrc` files are deleted to perfectly reflect the tracklist.

---

## 4. Removing & deleting tracks

We provide two distinct subcommands for cleaning up:
- **`remove`**: Removes track records from the database, leaving all physical files on disk completely untouched.
- **`delete`**: Removes track records from the database AND physically deletes their `.m4a` and sidecar `.lrc` files from disk.

### Safe database-only removal (`remove`)

```bash
# Remove track records from DB (files untouched)
python main.py remove "Sabrina Carpenter" --track "Feather"
# ✓ Removed 1 track(s) for artist 'Sabrina Carpenter' from the database.  Files on disk are untouched.
```

### Destructive database and disk deletion (`delete`)

```bash
# Delete a specific track from disk and DB
python main.py delete "Sabrina Carpenter" --track "Feather"
#   − Sabrina Carpenter - Feather
# ✓ Deleted 1 track(s) for artist 'Sabrina Carpenter' from the database and disk.  1 audio, 1 .lrc deleted.
```

The match is **case-insensitive** and checks both the title and the full query string. If multiple tracks match, all are deleted/removed — use a specific enough fragment.

### Purging failed tracks (`delete`)

```bash
python main.py delete "Sabrina Carpenter" --failed
# ✓ Deleted 3 track(s) for artist 'Sabrina Carpenter' from the database and disk.  2 audio, 1 .lrc deleted.
```

Useful after fixing a cookie issue — deletes any failed partial files and DB entries, ready for a fresh sync.

### Resetting all tracks (`delete`)

```bash
python main.py delete "Sabrina Carpenter" --all
# ✓ Deleted 42 track(s) for artist 'Sabrina Carpenter' from the database and disk.  42 audio, 38 .lrc deleted.
```

Deletes everything from the DB **and** from disk. The artist folder itself remains. Run `bootstrap` afterwards to re-seed.

---

## 5. Inspecting library status

### Overview of all artists and playlists

```bash
python main.py list
```

```
╭───────────────────────────────────────────────────────╮
│ Music Manager — Artists                               │
│ Artist               Total   ✓ Done   ⏳ Pending  ✗  │
│ Sabrina Carpenter       42       40         1      1  │
│ Taylor Swift            89       89         0      0  │
╰───────────────────────────────────────────────────────╯

╭───────────────────────────────────────────────────────╮
│ Music Manager — Playlists                             │
│ Playlist             Total   ✓ Done   ⏳ Pending  ✗  │
│ Chill Hits             120      120         0      0  │
╰───────────────────────────────────────────────────────╯
```

### Status for a single collection

```bash
# Get status of an artist
python main.py status "Sabrina Carpenter"

# Get status of a playlist
python main.py status "Chill Hits" --playlist
```

---

## 6. Dealing with failed downloads

A track ends up as `failed` when yt-dlp exits non-zero or metadata embedding fails.

**Typical causes and fixes:**

| Cause | Fix |
|-------|-----|
| YouTube rate limit | Add `--cookies-from-browser firefox` |
| yt-dlp outdated | `pip install -U yt-dlp` |
| No search result | Track title is too ambiguous — edit `tracks.txt` to be more specific |
| Metadata API failure | Transient iTunes/LRCLIB error — retry with `sync` |

**Retry all failed tracks:**

```bash
# 1. Delete failed tracks (deletes partial files from disk and removes DB entries)
python main.py delete "Sabrina Carpenter" --failed

# 2. Re-sync — bootstrap re-seeds them from the CSV as pending, then downloads
python main.py sync "Sabrina Carpenter" --cookies-from-browser firefox
```

---

## 7. Using the interactive TUI

```bash
python main.py tui
```

The TUI is a keyboard-driven browser for your whole library.

| Screen | What you see | Keys |
|--------|-------------|------|
| Collections list | Separated into Artists and Playlists | `1`–`N` to select, `q` to quit |
| Collection detail | All tracks with per-track status | `s` sync, `b` back, `q` quit |
| Sync | Thread count prompt → live download output | runs `sync` inline |

**First run (empty database):**

The TUI will prompt you to enter an artist name. It will run `bootstrap` automatically before showing the detail screen.

**Ctrl+C** at any point exits cleanly without a traceback.

---

## 8. Cookies and rate limits

YouTube occasionally blocks yt-dlp requests. Cookies from a logged-in browser session bypass most rate limits.

### Option A — Live extraction (recommended)

Reads cookies directly from your browser at download time. Browser must be installed; session must be logged in to YouTube.

```bash
python main.py sync "Sabrina Carpenter" --cookies-from-browser firefox
# Also works with: chrome, chromium, brave, edge, opera, vivaldi
```

### Option B — Export once, reuse forever

```bash
# Export cookies to a file
yt-dlp --cookies-from-browser firefox --cookies songs/ytcookies.txt --skip-download "https://youtube.com"

# Now every sync picks them up automatically (no flag needed)
python main.py sync "Sabrina Carpenter"
```

The cookie file path is `COOKIES_PATH` in config — defaults to `songs/ytcookies.txt` in the project root.

---

## 9. Resetting an artist

**Full reset** — wipe the DB entry and all files, then re-seed:

```bash
python main.py delete "Sabrina Carpenter" --all
# ✓ Deleted 42 track(s) for artist 'Sabrina Carpenter' from the database and disk.  42 audio, 38 .lrc deleted.

python main.py bootstrap "Sabrina Carpenter"
# ✓ Bootstrap complete.  42 tracks upserted, 0 removed.
# (all files gone → all tracks now pending)

python main.py sync "Sabrina Carpenter"
```

---

## 10. Syncing playlists and space-saving hardlinks

**Goal:** Download a custom Spotify playlist and save local disk space by link-sharing audio files already stored in your regular artist library.

### Step 1: Set up the playlist tracklist

Create a subdirectory under `MUSIC_DIR/playlist/` with your playlist's name. Place a `tracks.txt` or `playlist.csv` (Spotify export) inside it:

```
/mnt/hdd/music/
├── playlist/
│   └── Chill Hits/
│       └── tracks.txt         ← place your playlist tracklist here
```

### Step 2: Seed the playlist database entry

```bash
python main.py bootstrap "Chill Hits" --playlist
```

This seeds the playlist track list into the SQLite database isolated from other regular artists.

### Step 3: Trigger the sync with instant deduplication

```bash
python main.py sync "Chill Hits" --playlist
```

When you trigger the sync command on a playlist:
1. **Deduplication Lookup:** Music Manager checks if a track in the playlist is already marked as completed anywhere else in the database (e.g. under `artist/Sabrina Carpenter/Espresso.m4a`).
2. **Instant Hardlinking:** If a physical match is found, Music Manager creates a **hardlink** from `artist/Sabrina Carpenter/Espresso.m4a` to `playlist/Chill Hits/Espresso.m4a` (it links the sidecar `.lrc` file as well!).
3. **Zero Disk Space:** Hardlinks share the exact same sectors on disk, taking **zero additional disk space**! If you edit/delete one copy, the other remains perfectly intact.
4. **Fast Downloads:** Any songs already in your library are linked instantly in under a microsecond, bypassing `yt-dlp` completely. Music Manager will only download the remaining tracks that are completely new to your library!
