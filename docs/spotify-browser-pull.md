# pull-playlist (Spotify browser source)

User guide. Architecture contract: [contracts/playlist-source.md](contracts/playlist-source.md).

## Install optional deps

```bash
pip install -e ".[spotify-browser]"
# or: uv sync --extra spotify-browser
```

## Usage

```bash
# Log into open.spotify.com in Firefox first
music-manager pull-playlist "current" \
  --url "https://open.spotify.com/playlist/…" \
  --browser firefox

music-manager bootstrap "current" -p
music-manager sync "current" -p
```

## Flags

| Flag | Purpose |
|------|---------|
| `--require-album` | Exit with error if albums missing (no silent embed fallback) |
| `--bootstrap` | Chain bootstrap after pull |
| `--sync` | Chain bootstrap + sync |

## When Spotify breaks

Update `music_manager/sources/spotify_browser.py` only — core sync/metadata stay untouched.
Manual CSV in `playlist/<name>/playlist.csv` always works as fallback.
