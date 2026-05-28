"""
Orchestrates optional playlist sources → contract CSV on disk.

Core library (bootstrap/sync/metadata) must not import music_manager.sources.*
"""

from __future__ import annotations

import os

from music_manager.playlist_contract import (
    PlaylistPullResult,
    count_missing_albums,
    validate_entries,
    write_spotify_csv,
)


class AlbumsRequiredError(RuntimeError):
    """Raised when --require-album is set but the source returned empty albums."""


def _playlist_csv_path(collection_name: str) -> str:
    from music_manager.database import get_collection_dir

    collection_dir = get_collection_dir(collection_name, is_playlist=True)
    os.makedirs(collection_dir, exist_ok=True)
    return os.path.join(collection_dir, "playlist.csv")


def pull_spotify_browser(
    collection_name: str,
    playlist_url: str,
    browser: str,
    *,
    require_album: bool = False,
) -> PlaylistPullResult:
    """
    Pull via Spotify browser session source and write playlist.csv.

    Lazy-imports the source module so missing pyotp/requests does not break CLI startup.
    """
    try:
        from music_manager.sources import spotify_browser
    except ImportError as exc:
        raise RuntimeError(
            "Spotify browser pull requires optional deps: pip install -e '.[spotify-browser]'"
        ) from exc

    fetched = spotify_browser.fetch(playlist_url, browser)
    validate_entries(fetched.entries)
    missing = count_missing_albums(fetched.entries)

    if require_album and missing:
        raise AlbumsRequiredError(
            f"Source '{fetched.source}' returned {missing} track(s) without album. "
            "Pathfinder may be broken; use a manual CSV or fix Spotify source."
        )

    csv_path = _playlist_csv_path(collection_name)
    write_spotify_csv(fetched.entries, csv_path)

    return PlaylistPullResult(
        entries=fetched.entries,
        csv_path=csv_path,
        source=fetched.source,
        missing_albums=missing,
    )
