# Music Manager

A local music library tool that downloads tracks from YouTube, embeds iTunes metadata, fetches synced lyrics, and keeps everything organised in a SQLite database.

---

## Features

- **Playlists & Space-saving Deduplication** — support custom playlists under `MUSIC_DIR/playlist/<Playlist Name>`. Sync them like regular artists using the `--playlist` (`-p`) flag. Uses an **in-memory database-driven cache** to automatically **hardlink** duplicate tracks across artists and playlists, taking zero additional disk space and linking in under a microsecond!
- **True sync** — reads your tracklist (CSV or TXT), adds new tracks to the DB, deletes tracks you removed from the tracklist (deleting both their database rows and physical `.m4a`/`.lrc` files from disk), then downloads what's pending.
- **Safe removal & Purging** — `remove` deletes tracks from the SQLite DB leaving physical files untouched. `delete` removes entries from the DB AND physically purges the associated `.m4a` and `.lrc` files from disk in one command.
- **iTunes metadata embedding** — artwork (1200×1200), title, artist, album, genre, release date, track/disc numbers, explicit flag, all written into M4A tags. Album-first lookup when the CSV includes `Album Name` keeps tracks on the same release (better for Navidrome/Symphonium).
- **Re-embed** — re-fetch iTunes tags and lyrics for existing files without re-downloading (`re-embed --all`, single track, or multiple `--track` titles). Parallel workers (`--threads`) and per-album artwork caching for speed.
- **Synced lyrics** — fetches timestamped `.lrc` lyrics from LRCLIB and embeds them alongside each track.
- **Duplicate prevention** — checks the SQLite DB and filesystem before starting any download; never re-downloads a completed track. Tracks renamed to their iTunes canonical title after embedding are correctly preserved as completed on subsequent syncs.
- **Repair paths** — rename files to canonical iTunes titles and fix DB `file_path` values after embedding.
- **Concurrent downloads** — configurable thread pool for parallel yt-dlp execution.
- **Rich CLI** — coloured tables, progress output, and clear error messages.
- **Interactive TUI** — browse artists/playlists, inspect track lists, and trigger syncs from the terminal.
- **Cookie support** — live browser cookie extraction (Firefox, Chrome, etc.) or a pre-exported cookie file.

---

## Quick start

```bash
# Sync and install the workspace and dev/testing packages
uv sync --all-extras

# Or install via pip in editable mode
pip install -e ".[dev]"
```

### Enable Autocomplete (Bash & Zsh)

This application supports rich terminal tab autocompletion (completes artist and playlist names from disk/database, audio format choices, browser names, and subcommands).

1. Make sure you are inside your virtual environment, then add the autocompletion hook:
   ```bash
   eval "$(register-python-argcomplete music-manager)"
   ```
2. *(Optional)* Add the command above to your shell's startup script (e.g. `~/.bashrc` or `~/.zshrc`) to enable completions permanently in every terminal!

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
│       ├── Espresso.m4a         ← Hardlink to Sabrina Carpenter/Espresso.m4a
│       └── Espresso.lrc         ← Hardlink to Sabrina Carpenter/Espresso.lrc
└── music_manager.db             ← SQLite database
```

Each artist gets their own subdirectory under `MUSIC_DIR`, and playlists live in their own subdirectory under `MUSIC_DIR/playlist/`. The database lives at the root of `MUSIC_DIR`.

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
| `SPOTIFY_CLIENT_ID` | — | Spotify API credentials (optional) |
| `SPOTIFY_CLIENT_SECRET` | — | Spotify API credentials (optional) |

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
```

---

## Documentation

| Document | Contents |
|----------|---------|
| [docs/workflow.md](docs/workflow.md) | Full step-by-step usage guide |
| [docs/architecture.md](docs/architecture.md) | Module design and data flow |
| [docs/cli-reference.md](docs/cli-reference.md) | All commands, flags, and examples |
