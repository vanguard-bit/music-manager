"""
Stable contract between playlist *sources* (Spotify, spotdl, …) and the core library.

Core code (bootstrap, sync, metadata) must only depend on this module for
tracklist interchange — never on music_manager.sources.*.

Sources return TrackEntry lists; this module validates and writes Skiley CSV.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from typing import Any, Optional, TypedDict


class TrackEntry(TypedDict):
    """One row for bootstrap / sync. Shape must stay stable."""

    query: str
    artist: str
    title: str
    album: Optional[str]


CSV_COLUMNS = ("Track Name", "Artist Name(s)", "Album Name")


def make_track_entry(artist: str, title: str, album: str | None = None) -> TrackEntry:
    """Build a contract-compliant entry (same semantics as database._make_track_entry)."""
    normalized_album = (album or "").strip() or None
    artist_s = artist.strip()
    title_s = title.strip()
    return TrackEntry(
        query=f"{artist_s} - {title_s}",
        artist=artist_s,
        title=title_s,
        album=normalized_album,
    )


def validate_entries(entries: list[TrackEntry]) -> None:
    if not entries:
        raise ValueError("Playlist source returned no tracks")
    for i, entry in enumerate(entries):
        for key in ("query", "artist", "title"):
            if not entry.get(key):
                raise ValueError(f"Track entry {i} missing required field '{key}'")


def count_missing_albums(entries: list[TrackEntry]) -> int:
    return sum(1 for e in entries if not e.get("album"))


@dataclass(frozen=True)
class PlaylistPullResult:
    entries: list[TrackEntry]
    csv_path: str
    source: str  # e.g. spotify:pathfinder, spotify:embed
    missing_albums: int


def write_spotify_csv(entries: list[TrackEntry], csv_path: str) -> None:
    """Write Skiley / Spotify-export compatible playlist.csv."""
    validate_entries(entries)
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(CSV_COLUMNS))
        writer.writeheader()
        for entry in entries:
            writer.writerow(
                {
                    "Track Name": entry["title"],
                    "Artist Name(s)": entry["artist"],
                    "Album Name": entry.get("album") or "",
                }
            )


def entries_to_legacy_rows(entries: list[TrackEntry]) -> list[dict[str, Any]]:
    """For tests or tools that expect plain dicts."""
    return [dict(e) for e in entries]
