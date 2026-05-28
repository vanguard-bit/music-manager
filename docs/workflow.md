# Workflow Guide

A step-by-step guide to every task you'd do with Music Manager.

Commands are shown as `music-manager …` (installed via `pip install -e .`). You can also use `python main.py …` from the project root — they are equivalent.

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
10. [Syncing playlists (reference-only mode + M3U)](#10-syncing-playlists-reference-only-mode--m3u)
11. [Re-embedding metadata on existing files](#11-re-embedding-metadata-on-existing-files)
12. [Repairing file paths after embed](#12-repairing-file-paths-after-embed)
13. [Album-aware metadata (Spotify CSV)](#13-album-aware-metadata-spotify-csv)
14. [Pulling a Spotify playlist (`pull-playlist`)](#14-pulling-a-spotify-playlist-pull-playlist)
15. [Collection names (artist vs playlist)](#15-collection-names-artist-vs-playlist)
16. [Administrative database cleanup](#16-administrative-database-cleanup)
17. [Where metadata and lyrics come from](#17-where-metadata-and-lyrics-come-from)

---

## Environment: production vs test library

The CLI reads `MUSIC_DIR` and `DB_PATH` from the environment (or defaults in `config.py`). Your venv may default to a test tree while your real library lives elsewhere.

```bash
export MUSIC_DIR=/mnt/hdd/music
export DB_PATH=/mnt/hdd/music/music_manager.db
music-manager list
```

Always set these when working on the main library if your shell or venv points elsewhere.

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
| No search result | Track title is too ambiguous. For punctuation-only titles (e.g. `!!!!!!!`), downloader auto-retries with album context; if it still fails, make the tracklist title/query more specific |
| Metadata API failure | Transient iTunes/LRCLIB error — retry with `re-embed` if file exists, else `sync` |
| Embed failed, file on disk | `music-manager re-embed "Artist" --track "Title"` |
| Wrong artist in tags (folder typo) | Fix folder/DB name, then `re-embed --all` |

**Retry failed embeds (file already downloaded):**

```bash
music-manager re-embed "Sabrina Carpenter" --failed --threads 5
music-manager re-embed "Sabrina Carpenter" --all --threads 5
# Or target specific titles:
music-manager re-embed "Sabrina Carpenter" --track "Problem Track"
```

**Retry failed downloads (no file / bad download):**

```bash
music-manager delete "Sabrina Carpenter" --failed
music-manager sync "Sabrina Carpenter" --cookies-from-browser firefox
```

**About `No download needed` logs:**

When sync prints:

`No download needed: found existing canonical file 'X.m4a' for Artist - Title`

it means dedup found a valid completed audio file already on disk and reused it. The canonical filename can differ from your raw query title (for example store-normalized title variants), so this message is expected in reference/dedup flows.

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

## 10. Syncing playlists (reference-only mode + M3U)

**Goal:** Download/manage a custom Spotify playlist without duplicate paths in Navidrome/Symphonium.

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

### Step 3: Trigger sync (reference-only)

```bash
python main.py sync "Chill Hits" --playlist
```

When you trigger playlist sync:
1. **Deduplication Lookup:** Music Manager checks full `Artist - Title` query in completed cache.
2. **Reference Reuse:** If a canonical file already exists, playlist rows point to that artist file path directly (no playlist `.m4a` copy/hardlink).
3. **New Track Download:** If missing, track is downloaded once into canonical artist storage (`artist/<Primary Artist>/...`), then playlist row points there.
4. **Auto M3U Export:** Sync exports `<playlist>/<playlist>.m3u` and `<playlist>/<playlist>.missing.csv` for unresolved tracks.
5. **Playlist Folder Contract:** Playlist folders keep control files (`tracks.txt`/`playlist.csv`/`.m3u`); they should not contain audio in reference mode.

**Stale/Deprecated:** Old hardlink-based playlist audio copies under `playlist/<name>/*.m4a` are legacy behavior. Use `cleanup-playlist-links` to remove old playlist-local audio after migration.

### Optional: pull tracklist from Spotify first

If you use the browser pull module, see [§14](#14-pulling-a-spotify-playlist-pull-playlist). You can still use a manual Spotify CSV or `tracks.txt` without installing optional deps.

---

## 11. Re-embedding metadata on existing files

**Goal:** Files are already downloaded (`.m4a` on disk) but tags are missing, embed failed, or you fixed the collection name and need fresh iTunes metadata — **without** re-running yt-dlp.

```bash
# Entire collection (recommended: use threads for large libraries)
music-manager re-embed "Lana Del Rey" --all --threads 5

# One track
music-manager re-embed "Lana Del Rey" --track "Diet Mountain Dew"

# Several tracks in one command
music-manager re-embed "Lana Del Rey" --track "Diet Mountain Dew" "Honeymoon" "Video Games"

# Preview only
music-manager re-embed "Lana Del Rey" --all --dry-run
```

**What happens:**

| Step | Behavior |
|------|----------|
| Selection | `--all` or substring match on title/query |
| Lookup | iTunes via album from DB when set, else per-track search (primary artist for joint names) |
| Artist | Taken from `Artist - Title` in the query, **not** the folder name |
| No iTunes match | Embeds CSV/tracklist artist + album; marks completed (no Apple artwork) |
| Artwork | 1200×1200 JPEG, downloaded once per album and reused |
| Lyrics | LRCLIB synced lyrics + sidecar `.lrc` |
| DB | `completed` + `file_path` on success; `failed` + reason on error |

**Progress:** A live bar shows current/total, elapsed time, and the track being processed.

**When embed failed during `sync` but the file exists:**

```bash
music-manager re-embed "Lana Del Rey" --track "Diet Mountain Dew"
```

No need to reset status to `pending` or delete the file first.

**Renaming the collection folder:** After `mv` and updating the DB (or `remove --all` + `bootstrap`), run `re-embed --all` so embed uses the correct query artist (`Lana Del Rey` in the CSV), not the old folder spelling.

---

## 12. Repairing file paths after embed

**Goal:** Tags are correct but the filename or DB `file_path` is out of date (e.g. still `F____d My Way Up to the Top.m4a` after iTunes returned a censored name).

```bash
music-manager repair-paths "Lana Del Rey"
music-manager repair-paths "Lana Del Rey" --dry-run   # preview
```

Only **completed** tracks are processed. Files are renamed inside the collection folder. In reference-only playlists, canonical artist files are not moved by playlist repair.

---

## 13. Album-aware metadata (Spotify CSV)

**Goal:** Keep consistent album tags across a release in Navidrome, Symphonium, or similar apps (avoid one album splitting into many iTunes variants).

**Setup:** Export a Spotify playlist CSV with **`Album Name`** (standard Spotify export column). Bootstrap or sync reads it into `tracks.album`.

```csv
Track Name,Artist Name(s),Album Name
Diet Mountain Dew,Lana Del Rey,Born to Die
Video Games,Lana Del Rey,Born to Die
```

```bash
music-manager bootstrap "Lana Del Rey"
music-manager sync "Lana Del Rey"
```

**Advanced Alignment & Anti-Split Features:**

To ensure perfect grouping in apps like Navidrome and Symphonium, the resolver automatically utilizes four robust alignment and grouping mechanisms:

1. **Album-Scoped Song-First Fallback**: 
   Standard iTunes album searches often filter out or hide explicit releases (like *"Lust for Life"*). If the standard album-level search returns nothing, the metadata resolver automatically searches for the song directly, matches it to your expected album name via fuzzy checking, and looks up the exact collection ID. This guarantees that every track receives identical collection-level metadata (album name and release date).
2. **Single/EP/Remix Release Filtering & Isolation**:
   If you expect a full album (e.g. `album="Blue Banisters"`), but the iTunes search returns a pre-release single (e.g. `Blue Banisters - Single`), the resolver automatically detects and isolates the single/EP/remix release. It skips the single and forces a song-first lookup to find the actual full album release instead.
3. **Featuring/Collaborator Suffix Stripping**:
   If your tracklist query has different collaborator suffixes (e.g. `Lust For Life (with The Weeknd)` vs iTunes' `Lust for Life (feat. The Weeknd)`), the system automatically strips featuring/with phrases during matching. This enables perfect title matching and tag resolution.
4. **Joint-artist CSV names**:
   Spotify exports like `Lana Del Rey, A$AP Rocky` use only the **first** artist for iTunes search, album walks, and quality checks. Album-scoped lookup (`Album Name` column) still resolves feats on major releases.
5. **No-store / mixtape fallback**:
   When iTunes has no catalog entry, embed falls back to **tracklist artist and album** from the CSV (stored in `tracks.album`). Tags are written and LRCLIB lyrics are fetched when available; no Apple artwork.
6. **Soundtrack / long Spotify titles**:
   Titles like `Once Upon a Dream - From "Maleficent" / Pop Version` normalize to the store title `Once Upon a Dream` for matching.
7. **Bootstrapping Path Collision Prevention & Self-Healing**:
   To prevent multiple tracks in the database from mapping to the same physical file on disk (which previously caused tag-embedding collisions), the bootstrapper enforces a strict **1-to-1 track-to-file path constraint**. Any existing duplicate mappings are automatically self-healed, downgraded to `pending`, and downloaded to separate files on the next `sync` run.

---

## 14. Pulling a Spotify playlist (`pull-playlist`)

**Goal:** Refresh `playlist/<name>/playlist.csv` from Spotify without manual export, then bootstrap/sync as usual.

**Prerequisites:**

1. Log into [open.spotify.com](https://open.spotify.com) in the browser you pass to `--browser`.
2. Install optional deps: `pip install -e ".[spotify-browser]"`.
3. Pick a playlist **collection name** that does not match an existing **artist** name (see [§15](#15-collection-names-artist-vs-playlist)).

```bash
export MUSIC_DIR=/mnt/hdd/music
export DB_PATH=/mnt/hdd/music/music_manager.db

music-manager pull-playlist "Chill Hits" \
  --url "https://open.spotify.com/playlist/…" \
  --browser firefox \
  --require-album

music-manager bootstrap "Chill Hits" -p
music-manager sync "Chill Hits" -p --cookies-from-browser firefox
```

Or chain after pull:

```bash
music-manager pull-playlist "Chill Hits" \
  --url "https://open.spotify.com/playlist/…" \
  --browser firefox \
  --sync --cookies-from-browser firefox
```

**Output:** `playlist/Chill Hits/playlist.csv` (Skiley-compatible columns). If albums are missing and you did not pass `--require-album`, the CLI warns — iTunes album grouping will be weaker.

**When Spotify breaks:** Update only `music_manager/sources/spotify_browser.py`. Manual CSV in the playlist folder always works.

Details: [spotify-browser-pull.md](spotify-browser-pull.md) · Contract: [contracts/playlist-source.md](contracts/playlist-source.md)

---

## 15. Collection names (artist vs playlist)

Artist and playlist **display names share one namespace** in the database (`artists.name` is globally unique). You cannot register both an artist `chill` and a playlist `chill`.

**Typical layouts:**

| Intent | Artist folder | Playlist folder |
|--------|---------------|-----------------|
| Spotify playlist only | — | `playlist/chill/` |
| Artist discography + separate playlist | `artist/chill/` (band) | `playlist/chill-spotify/` |

**If bootstrap fails with a name conflict:**

1. Remove the empty duplicate (e.g. stray `artist/chill/` with 0 tracks):
   ```bash
   sqlite3 "$DB_PATH" "DELETE FROM artists WHERE name='chill' AND is_playlist=0;"
   rmdir "$MUSIC_DIR/artist/chill" 2>/dev/null || true
   ```
2. Or rename the playlist collection and folder (e.g. `chill-spotify`) and use that name in CLI commands.

**Autocomplete note:** Tab completion lists folder names from both `artist/` and `playlist/`; it does not distinguish types. Always pass `-p` / `--playlist` when you mean a playlist.

---

## 16. Administrative database cleanup

Use when the **main CLI** is not enough: empty collection stubs, duplicate `artists` rows for the same name, or bulk DB-only track removal. This is a **separate script** (not `music-manager`):

```bash
python scripts/db_admin.py inspect
python scripts/db_admin.py collection remove chill --artist --apply
```

- Dry-run by default; `--apply` to mutate.
- Deletes **track rows first**, then collection rows; never `DROP TABLE`.
- Does **not** delete files on disk.

Full reference: [admin-db.md](admin-db.md).

Day-to-day DB-only track removal without admin tooling: `music-manager remove …` (files untouched).

---

## 17. Where metadata and lyrics come from

| Piece | Source |
|-------|--------|
| Audio | YouTube (yt-dlp) |
| Tags & album art | iTunes Search API |
| Synced lyrics (`.lrc` + M4A tag) | **[LRCLIB](https://lrclib.net)** |

Lyrics are **not** from Spotify or YouTube. After download, embed calls LRCLIB with artist/title (and album when known). If nothing is found, the track is still saved — just without lyrics.

Details: [metadata-and-lyrics.md](metadata-and-lyrics.md).

---

### Navidrome & Symphonium Naming Compliance

For media servers like **Navidrome** and players like **Symphonium** to successfully index and group songs under the same album, your folder layout and file names should follow standard, compliant directory structures.

#### 1. Directory Structure Requirements
Navidrome is built to work with standard music directory layouts and performs best when tracks are organized in the classic album-nested format:
```
music/
└── artist/
    └── <Artist Name>/
        └── <Album Name>/
            └── <Track#> - <Title>.<ext>
```
If all tracks are placed flat under a single `/mnt/hdd/music/artist/<Artist Name>/` directory, Navidrome lacks the directory-level album context and must rely solely on embedded tag metadata, leaving the library vulnerable to splitting if tags differ.

#### 2. Key Metadata Tags for Album Recognition
To ensure Navidrome/Symphonium groups songs under the same album, the following embedded tags must be **character-for-character identical** across all tracks of the release:
* **`Album` (`\xa9alb` / `TALB`):** Must match exactly (e.g. `Born To Die – Paradise Edition (Special Version)` vs `Born to Die - The Paradise Edition` will cause a split).
* **`AlbumArtist` (`aART` / `TPE2`):** Must be identical (e.g., if one track is `Lana Del Rey` and another is `Various Artists` or `Lana Del Rey & Cedric Gervais`, Navidrome will split the album. Make sure `AlbumArtist` is set uniformly to the primary release artist).
* **`Date` (`\xa9day` / `TDRC`):** The release year must match exactly across all tracks. Varying track-level dates (e.g. `2012-01-01` vs `2012-01-27` on the same album) will split the album in Symphonium and Navidrome.
