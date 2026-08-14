# Music Manager

A local music library tool that downloads tracks from YouTube, embeds iTunes metadata, fetches lyrics from LRCLIB (synced `.lrc` when available, plain text in the M4A otherwise), and keeps everything organised in a SQLite database.

Part of a self-hosted stack with **[Navidrome](https://www.navidrome.org)** (Subsonic server) and **[Symfonium](https://symfonium.app)** (Android player). See **[docs/homelab-stack.md](docs/homelab-stack.md)** for the full architecture, network access, and day-to-day workflows across all three.

---

## Features

- **Playlists (Reference-only + M3U)** — support custom playlists under `MUSIC_DIR/playlist/<Playlist Name>`. Sync with `--playlist` (`-p`) and keep a single canonical audio copy under `artist/...`; playlist rows reference canonical paths and auto-export `<playlist>.m3u` + `<playlist>.missing.csv`.
- **True sync** — reads your tracklist (CSV or TXT), adds new tracks to the DB, deletes tracks you removed from the tracklist (deleting both their database rows and physical `.m4a`/`.lrc` files from disk), then downloads what's pending.
- **Safe removal & Purging** — `remove` deletes tracks from the SQLite DB leaving physical files untouched. `delete` removes entries from the DB AND physically purges the associated `.m4a` and `.lrc` files from disk in one command.
- **iTunes metadata embedding** — tags and artwork from the [iTunes Search API](https://performancepartners.apple.com/search-api) (1200×1200 art, album-first when CSV has `Album Name`).
- **Re-embed** — re-fetch iTunes tags and lyrics for existing files without re-downloading (`re-embed --all`, single track, or multiple `--track` titles). Parallel workers (`--threads`) and per-album artwork caching for speed.
- **Lyrics (LRCLIB)** — prefers synced timestamped `.lrc` from [LRCLIB](https://lrclib.net); if only plain text exists, embeds unsynced lyrics in the M4A only (no fake `.lrc`). See [docs/metadata-and-lyrics.md](docs/metadata-and-lyrics.md).
- **Romanized lyrics (optional)** — `romanize-embed` scans the library, calls Gemma (default **2** concurrent requests, **1 per song**), and embeds **lyrics only** on `.m4a` without touching other tags. See [docs/romanize-lyrics.md](docs/romanize-lyrics.md).
- **Duplicate prevention + canonical reuse** — checks the SQLite DB and filesystem before starting any download; never re-downloads a completed track. Reuse checks run on full `Artist - Title` query and may reuse a canonical file whose filename differs slightly from the requested query title.
- **Punctuation-title fallback search** — when a title is punctuation-only (for example `!!!!!!!`) and the first YouTube search returns zero items, downloader retries once with album context (`<artist> <album> intro`) to improve hit rate.
- **Repair paths** — rename files to canonical iTunes titles and fix DB `file_path` values after embedding.
- **Repair lyrics sync** — `repair-lyrics` detects duration drift on synced `.lrc` files and shifts timestamps (default); optional `--redownload` for wrong-cut fixes and `--asr` (Whisper via `.[lyrics-repair]`) for low-confidence alignment. See [docs/metadata-and-lyrics.md](docs/metadata-and-lyrics.md).
- **Concurrent downloads** — configurable thread pool for parallel yt-dlp execution.
- **Rich CLI** — coloured tables, progress output, and clear error messages.
- **Interactive TUI** — browse artists/playlists, inspect track lists, and trigger syncs from the terminal.
- **Cookie support** — live browser cookie extraction (Firefox, Chrome, etc.) or a pre-exported cookie file.
- **Spotify playlist pull (optional)** — `pull-playlist` writes `playlist/<name>/playlist.csv` from a logged-in browser session, then optionally chains `bootstrap` / `sync` (see [docs/spotify-browser-pull.md](docs/spotify-browser-pull.md)).

---

## Quick start

```bash
# Sync and install the workspace and dev/testing packages
uv sync --all-extras

# Or install via pip in editable mode
pip install -e ".[dev]"
```

### Install the CLI (editable)

```bash
pip install -e ".[dev]"                  # core + tests
pip install -e ".[spotify-browser]"      # add pull-playlist deps (pyotp, requests)
pip install -e ".[romanize-ai]"          # AI romanize + romanize-embed (google-genai)
pip install -e ".[lyrics-repair]"        # optional Whisper ASR for repair-lyrics --asr
```

With an editable install, `.venv/bin/music-manager` always runs the current source tree — no reinstall after code edits (reinstall only when `pyproject.toml` dependencies or entry points change).

### Enable Autocomplete (Bash & Zsh)

Tab completion uses [argcomplete](https://github.com/kislyuk/argcomplete). It completes subcommands (including `pull-playlist`), collection names from disk/DB, `--format`, and `--browser` / `--cookies-from-browser` choices.

1. From your venv:
   ```bash
   eval "$(register-python-argcomplete music-manager)"
   ```
2. *(Optional)* Add that line to `~/.bashrc` or `~/.zshrc` for every new shell.

The interactive TUI is started via `python main.py tui` (not a `music-manager` subcommand).

---

## Directory layout

```
/mnt/hdd/music/                  ← MUSIC_DIR (configurable via env)
├── artist/
│   └── Sabrina Carpenter/
│       ├── playlist.csv         ← artist tracklist (Spotify export or manual)
│       ├── Espresso.m4a
│       └── Espresso.lrc
├── playlist/
│   └── Chill Hits/
│       ├── tracks.txt           ← playlist tracklist
│       ├── Chill Hits.m3u       ← exported playlist references
│       └── Chill Hits.missing.csv
└── music_manager.db             ← SQLite database
```

Each artist gets their own subdirectory under `MUSIC_DIR/artist/`, and playlists live under `MUSIC_DIR/playlist/`. The database defaults to `$MUSIC_DIR/music_manager.db`.

**Collection names are globally unique** — an artist and a playlist cannot share the same name (e.g. use `chill-spotify` for the playlist if an artist folder is already named `chill`). See [docs/workflow.md](docs/workflow.md#15-collection-names-artist-vs-playlist).

Set `MUSIC_DIR` and `DB_PATH` when using a non-default library (production vs test):

```bash
export MUSIC_DIR=/mnt/hdd/music
export DB_PATH=/mnt/hdd/music/music_manager.db
```

---

## Tracklist formats

Place **one** tracklist file inside the artist folder before running `bootstrap` or `sync`.

| Format | Detection | Example content |
|--------|-----------|-----------------|
| `.csv` | Auto-detected by column headers (`Track Name`, `Artist Name(s)`, optional `Album Name`) | Spotify playlist export |
| `tracks.txt` | Fallback if no CSV found | `Sabrina Carpenter - Feather` |

The CSV parser handles Spotify exports natively, including **`Album Name`** when present (stored in the DB and used for album-scoped iTunes lookup). For other CSV layouts it falls back to columns `[3]` (artist), `[1]` (title), and `[4]` (album) when available.

Tracks without an album column still work — metadata falls back to per-track iTunes search.

---

## Configuration

All paths can be overridden with environment variables or a `.env` file at the project root.

| Variable | Default | Purpose |
|----------|---------|---------|
| `MUSIC_DIR` | `/mnt/hdd/music` | Root directory for all artist folders and the database |
| `DB_PATH` | `$MUSIC_DIR/music_manager.db` | SQLite database path |
| `COOKIES_PATH` | `<project>/songs/ytcookies.txt` | Path to a yt-dlp Netscape cookie file |
| `SPOTIFY_CLIENT_ID` | — | Reserved for future API use (not used by `pull-playlist`) |
| `SPOTIFY_CLIENT_SECRET` | — | Reserved for future API use (not used by `pull-playlist`) |

---

## Common commands

```bash
# First-time setup
music-manager bootstrap "Sabrina Carpenter"
music-manager sync "Sabrina Carpenter"

# Fix tags on files already downloaded (no yt-dlp)
music-manager re-embed "Sabrina Carpenter" --all --threads 5

# One or more tracks
music-manager re-embed "Sabrina Carpenter" --track "Espresso" "Feather"

# Rename files + fix DB paths after embedding
music-manager repair-paths "Sabrina Carpenter"

# Playlist reference export + legacy cleanup
music-manager export-m3u "Chill Hits"
music-manager cleanup-playlist-links "Chill Hits" --dry-run

# Optional: pull Spotify playlist → playlist.csv (isolated module; see docs/contracts)
pip install -e ".[spotify-browser]"
music-manager pull-playlist "Chill Hits" --url "https://open.spotify.com/playlist/…" --browser firefox
```

---

## Documentation

| Document | Contents |
|----------|---------|
| [docs/homelab-stack.md](docs/homelab-stack.md) | Navidrome + Symfonium + music-manager stack overview |
| [docs/workflow.md](docs/workflow.md) | Full step-by-step usage guide |
| [docs/cli-reference.md](docs/cli-reference.md) | All commands, flags, and examples |
| [docs/architecture.md](docs/architecture.md) | Module design and data flow |
| [docs/spotify-browser-pull.md](docs/spotify-browser-pull.md) | `pull-playlist` setup and flags |
| [docs/contracts/playlist-source.md](docs/contracts/playlist-source.md) | Optional playlist sources → CSV contract |
| [docs/admin-db.md](docs/admin-db.md) | Administrative DB cleanup (`scripts/db_admin.py`) |
| [docs/metadata-and-lyrics.md](docs/metadata-and-lyrics.md) | iTunes tags, LRCLIB lyrics, YouTube audio |
