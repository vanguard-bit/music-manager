# pull-playlist (Spotify browser source)

User guide for fetching a Spotify playlist into `playlist/<name>/playlist.csv` using your browser session.

Architecture contract: [contracts/playlist-source.md](contracts/playlist-source.md)  
CLI details: [cli-reference.md](cli-reference.md#pull-playlist--pull-spotify-tracklist-into-playlistcsv)

---

## Install optional deps

```bash
pip install -e ".[spotify-browser]"
# or: uv sync --extra spotify-browser
```

Core install (`pip install -e .`) does **not** include `pyotp` / `requests`.

---

## Prerequisites

1. **Browser login** — open [open.spotify.com](https://open.spotify.com) in the browser you pass to `--browser` and confirm the playlist loads.
2. **Unique collection name** — the playlist `name` must not match an existing **artist** collection in the DB (see [workflow §15](workflow.md#15-collection-names-artist-vs-playlist)).
3. **Library paths** — set `MUSIC_DIR` / `DB_PATH` if not using defaults:
   ```bash
   export MUSIC_DIR=/mnt/hdd/music
   export DB_PATH=/mnt/hdd/music/music_manager.db
   ```

---

## Usage

```bash
# Pull only → writes playlist/<name>/playlist.csv
music-manager pull-playlist "Chill Hits" \
  --url "https://open.spotify.com/playlist/…" \
  --browser firefox

# Pull + seed DB
music-manager pull-playlist "Chill Hits" \
  --url "https://open.spotify.com/playlist/…" \
  --browser firefox \
  --bootstrap

# Pull + bootstrap + sync (YouTube cookies separate from Spotify browser)
music-manager pull-playlist "Chill Hits" \
  --url "https://open.spotify.com/playlist/…" \
  --browser firefox \
  --sync --cookies-from-browser firefox
```

Then the normal playlist workflow applies:

```bash
music-manager bootstrap "Chill Hits" -p
music-manager sync "Chill Hits" -p --cookies-from-browser firefox
```

---

## Flags

| Flag | Purpose |
|------|---------|
| `--url` | Spotify playlist URL or ID (required) |
| `--browser` | Browser with Spotify session: `firefox`, `chrome`, `brave`, `edge`, `opera`, `vivaldi`, `chromium` (required) |
| `--require-album` | Fail if any track has no album (blocks silent degrade to embed-only fetch) |
| `--bootstrap` | Run `bootstrap <name> -p` after writing CSV |
| `--sync` | Run bootstrap then `sync <name> -p` |
| `--threads`, `--format` | Forwarded to chained `sync` only |
| `--cookies-from-browser` | YouTube cookies for chained `sync` only |

---

## Fetch strategy

Implemented in `music_manager/sources/spotify_browser.py` (order may change):

1. **Pathfinder GraphQL** — preferred; includes album names when the session is valid.
2. **Embed page (`__NEXT_DATA__`)** — fast fallback; **no album** on tracks.
3. **REST v1** — last resort; often `429` / `503`.

Without `--require-album`, missing albums produce a yellow warning after pull. With `--require-album`, pull exits with an error if albums are missing.

---

## Tab completion

After `eval "$(register-python-argcomplete music-manager)"`:

- `pull-playlist` appears as a subcommand.
- The `name` argument completes from `artist/`, `playlist/`, and DB rows.
- `--browser` completes browser names.
- `--url` is not completed (paste the Spotify link manually).

---

## When Spotify breaks

Update **`music_manager/sources/spotify_browser.py` only** — core sync, metadata, and database code stay untouched.

**Manual fallback:** export CSV from Spotify (or Skiley) into `playlist/<name>/playlist.csv` or `tracks.txt`, then `bootstrap` / `sync` as usual.

---

## Troubleshooting

| Problem | What to do |
|---------|------------|
| `CollectionNameConflictError` / UNIQUE on `artists.name` | Rename playlist or remove duplicate artist row — [workflow §15](workflow.md#15-collection-names-artist-vs-playlist) |
| Pull succeeds but no albums | Session hit embed fallback; retry later or use `--require-album` to fail loud |
| `No module named 'pyotp'` | `pip install -e ".[spotify-browser]"` |
| Wrong library updated | Set `MUSIC_DIR` and `DB_PATH` explicitly |
