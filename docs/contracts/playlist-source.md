# Playlist source contract

Optional commands (e.g. `pull-playlist`) fetch tracklists from external services.
**Core music-manager must only depend on this contract**, not on Spotify browser-fetch internals.

**Implemented today:** `music_manager.sources.spotify_browser` via `pull-playlist`. There is no spotdl source module in this repository.

## Boundary

```text
┌─────────────────────────────┐
│ music_manager.sources.*     │  ← volatile (Spotify changes)
│  spotify_browser.fetch()    │
└──────────────┬──────────────┘
               │ list[TrackEntry]
               ▼
┌─────────────────────────────┐
│ music_manager.playlist_contract │
│  validate_entries()         │
│  write_spotify_csv()        │
└──────────────┬──────────────┘
               │ playlist/<name>/playlist.csv
               ▼
┌─────────────────────────────┐
│ Core (stable)               │
│  bootstrap / sync / metadata│
│  database.load_collection…  │
└─────────────────────────────┘
```

## TrackEntry (required shape)

Every source must return a list of dicts with:

| Field | Type | Required | Notes |
|-------|------|----------|--------|
| `query` | str | yes | `"{artist} - {title}"` |
| `artist` | str | yes | May contain `", "` for feats |
| `title` | str | yes | |
| `album` | str \| null | no | Empty/null = no album-scoped iTunes lookup |

Use `playlist_contract.make_track_entry(artist, title, album)` to build rows.

## CSV on disk (Skiley-compatible)

Written only via `playlist_contract.write_spotify_csv()`:

```csv
Track Name,Artist Name(s),Album Name
```

`bootstrap` / `sync` read this through existing `extract_tracks_from_csv()` in `database.py`.

## Source module rules

1. Live under `music_manager/sources/<name>.py`.
2. **Never** imported from `database.py`, `downloader.py`, `metadata.py`, or `cli.py` except via `playlist_pull.py`.
3. Return `TrackEntry` list + a source tag string (`spotify:pathfinder`, etc.).
4. May use optional dependencies (install `pip install -e '.[spotify-browser]'`).

## Adding a new source

1. Implement `fetch(...) -> entries + source tag` in `music_manager/sources/`.
2. Add a function in `playlist_pull.py` that calls it and writes CSV.
3. Add CLI subcommand or flag (thin handler).
4. Document here; add tests under `test/test_*_source.py`.

## Failure policy

- `--require-album`: fail if any row has empty album (avoids silent degrade).
- Without it: warn when `missing_albums > 0` but still write CSV.

## Collection naming

The `name` argument is the **playlist collection name** (folder under `playlist/`). It must not equal an existing **artist** collection name in the database (`artists.name` is globally unique). Use a distinct name such as `my-playlist-spotify` when an artist folder already uses the same label.

Core behaviour is unchanged if `pull-playlist` is never used.
