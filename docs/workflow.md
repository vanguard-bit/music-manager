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

---

## 1. First-time setup for a new artist

**Goal:** Get a new artist's tracklist into the database and mark which songs are already downloaded.

```
/mnt/hdd/music/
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

## 4. Removing tracks

**Goal:** Remove specific tracks from the database **and** delete their files from disk.

All three `remove` modes delete the `.m4a` audio file and its sidecar `.lrc` from disk, in addition to removing the DB row.

### Remove a specific track (fuzzy title match)

```bash
python main.py remove "Sabrina Carpenter" --track "Feather"
#   − Sabrina Carpenter - Feather
# ✓ Removed 1 track(s).  1 audio, 1 .lrc deleted.
```

The match is **case-insensitive** and checks both the title and the full query string. If multiple tracks match, all are removed — use a specific enough fragment.

### Remove all failed tracks

```bash
python main.py remove "Sabrina Carpenter" --failed
# ✓ Removed 3 failed track(s).  2 audio, 1 .lrc deleted.
```

Useful after fixing a cookie issue — clears the failed tracks and their partial files, then run `sync` to retry.

### Remove all tracks for an artist

```bash
python main.py remove "Sabrina Carpenter" --all
# ✓ Removed all 42 track(s).  42 audio, 38 .lrc deleted.
```

Deletes everything from the DB **and** from disk. The artist folder itself remains. Run `bootstrap` afterwards to re-seed.

---

## 5. Inspecting library status

### Overview of all artists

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
```

### Status for a single artist

```bash
python main.py status "Sabrina Carpenter"
```

```
╭──────────────────────────────────────────╮
│ Track Status — Sabrina Carpenter         │
│ Status      Count   % of total           │
│ completed      40       95.2%            │
│ failed          1        2.4%            │
│ pending         1        2.4%            │
│ Total          42         100%           │
╰──────────────────────────────────────────╯
```

### See why tracks failed

```bash
python main.py status "Sabrina Carpenter" --show-failed
```

```
┌──────────────────────────────────┬──────────────────────────┐
│ Query                            │ Reason                   │
│ Sabrina Carpenter - Bad For Me   │ yt-dlp returned exit 1   │
└──────────────────────────────────┴──────────────────────────┘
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
# 1. Remove failed tracks (also deletes any partial files from disk)
python main.py remove "Sabrina Carpenter" --failed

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
| Artist list | All artists with completion stats | `1`–`N` to select, `q` to quit |
| Artist detail | All tracks with per-track status | `s` sync, `b` back, `q` quit |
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
python main.py remove "Sabrina Carpenter" --all
# ✓ Removed all 42 track(s).  42 audio, 38 .lrc deleted.

python main.py bootstrap "Sabrina Carpenter"
# ✓ Bootstrap complete.  42 tracks upserted, 0 removed.
# (all files gone → all tracks now pending)

python main.py sync "Sabrina Carpenter"
```

**Change the tracklist entirely:**

```bash
# Replace playlist.csv with the new one, then:
python main.py sync "Sabrina Carpenter"
# Tracks removed from CSV → deleted from DB
# New tracks in CSV → inserted as pending → downloaded
```
