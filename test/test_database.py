import os
import sqlite3
from unittest.mock import patch
import pytest

def test_find_tracklist_duplicates():
    from music_manager.database import find_tracklist_duplicates, dedupe_tracklist_preserve_order, _make_track_entry

    raw = [
        _make_track_entry("Lana Del Rey", "Born To Die", "Born to Die"),
        _make_track_entry("Lana Del Rey", "Video Games", "Born to Die"),
        _make_track_entry("Lana Del Rey", "Born To Die", "Born to Die"),
        _make_track_entry("Lana Del Rey", "Born To Die", "Born to Die"),
    ]
    duplicates = find_tracklist_duplicates(raw)

    assert duplicates == [
        {"query": "Lana Del Rey - Born To Die", "count": 3},
    ]
    deduped = dedupe_tracklist_preserve_order(raw)
    assert [entry["query"] for entry in deduped] == [
        "Lana Del Rey - Born To Die",
        "Lana Del Rey - Video Games",
    ]


def test_load_collection_tracklist_csv_duplicates(tmp_path):
    test_music_dir = tmp_path / "music"

    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)):

        from music_manager.database import load_collection_tracklist, find_tracklist_duplicates

        artist_dir = test_music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)

        csv_path = artist_dir / "playlist.csv"
        csv_path.write_text(
            "Track Name,Artist Name(s),Album Name\n"
            "Born To Die,Lana Del Rey,Born to Die\n"
            "Video Games,Lana Del Rey,Born to Die\n"
            "Born To Die,Lana Del Rey,Born to Die\n",
            encoding="utf-8",
        )

        raw_tracks = load_collection_tracklist("Lana Del Rey")
        duplicates = find_tracklist_duplicates(raw_tracks)

        assert len(raw_tracks) == 3
        assert raw_tracks[0]["album"] == "Born to Die"
        assert duplicates == [{"query": "Lana Del Rey - Born To Die", "count": 2}]


def test_make_track_entry_whitespace_album_becomes_none():
    from music_manager.database import _make_track_entry

    entry = _make_track_entry("Lana Del Rey", "Born To Die", "   ")
    assert entry["album"] is None


def test_extract_tracks_from_csv_spotdl_skiley(tmp_path):
    from music_manager.database import extract_tracks_from_csv

    csv_path = tmp_path / "spotdl_export.csv"
    csv_path.write_text(
        '"addedAt","addedBy","albumArtistsNames","albumName","artistName","trackName"\n'
        '"2025-11-24T","user","Lana Del Rey","Lust For Life","Lana Del Rey","Love"\n',
        encoding="utf-8",
    )

    entries = extract_tracks_from_csv(str(csv_path))
    assert len(entries) == 1
    assert entries[0]["artist"] == "Lana Del Rey"
    assert entries[0]["title"] == "Love"
    assert entries[0]["album"] == "Lust For Life"


def test_upsert_preserves_album_when_bootstrap_passes_none(tmp_path):
    """Re-bootstrap from tracks.txt must not wipe album set via CSV."""
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"

    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):

        from music_manager.database import bootstrap_collection, get_db_connection

        artist_dir = test_music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)
        (artist_dir / "playlist.csv").write_text(
            "Track Name,Artist Name(s),Album Name\n"
            "Summertime Sadness,Lana Del Rey,Born to Die\n",
            encoding="utf-8",
        )
        bootstrap_collection("Lana Del Rey")

        (artist_dir / "tracks.txt").write_text("Lana Del Rey - Summertime Sadness\n")
        bootstrap_collection("Lana Del Rey")

        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT album FROM tracks WHERE query = ?",
                ("Lana Del Rey - Summertime Sadness",),
            )
            assert cursor.fetchone()["album"] == "Born to Die"


def test_repair_collection_paths_passes_db_album_to_resolver(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"

    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):

        from music_manager.database import (
            get_db_connection,
            get_or_create_artist,
            init_db,
            repair_collection_paths,
            upsert_track,
        )

        init_db()
        artist_dir = test_music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)
        wrong_name = artist_dir / "Wrong Name.m4a"
        wrong_name.write_text("audio")

        with get_db_connection() as conn:
            with conn:
                artist_id = get_or_create_artist(conn, "Lana Del Rey")
                upsert_track(
                    conn,
                    artist_id,
                    None,
                    "Lana Del Rey - Summertime Sadness",
                    "Summertime Sadness",
                    "completed",
                    str(wrong_name),
                    album="Born to Die",
                )

        itunes_result = {
            "trackName": "Summertime Sadness",
            "artistName": "Lana Del Rey",
            "collectionName": "Born to Die",
        }

        with patch(
            "music_manager.metadata.resolve_itunes_metadata",
            return_value=itunes_result,
        ) as mock_resolve:
            repair_collection_paths("Lana Del Rey")

        mock_resolve.assert_called()
        assert mock_resolve.call_args[0] == (
            "Lana Del Rey",
            "Summertime Sadness",
            "Born to Die",
        )


def test_bootstrap_stores_album_from_csv(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"

    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):

        from music_manager.database import bootstrap_collection, get_db_connection

        artist_dir = test_music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)
        (artist_dir / "playlist.csv").write_text(
            "Track Name,Artist Name(s),Album Name\n"
            "Summertime Sadness,Lana Del Rey,Born to Die\n",
            encoding="utf-8",
        )

        bootstrap_collection("Lana Del Rey")

        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT album FROM tracks WHERE query = ?", ("Lana Del Rey - Summertime Sadness",))
            assert cursor.fetchone()["album"] == "Born to Die"


def test_bootstrap_reports_tracklist_duplicates(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"

    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):

        from music_manager.database import bootstrap_collection, get_db_connection

        artist_dir = test_music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)
        (artist_dir / "tracks.txt").write_text(
            "Lana Del Rey - Born To Die\n"
            "Lana Del Rey - Video Games\n"
            "Lana Del Rey - Born To Die\n"
        )

        result = bootstrap_collection("Lana Del Rey")

        assert result["raw_count"] == 3
        assert result["upserted"] == 2
        assert result["duplicates"] == [{"query": "Lana Del Rey - Born To Die", "count": 2}]

        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) AS n FROM tracks")
            assert cursor.fetchone()["n"] == 2


def test_repair_collection_paths_renames_and_updates_db(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"

    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):

        from music_manager.database import (
            get_db_connection,
            get_or_create_artist,
            init_db,
            repair_collection_paths,
            upsert_track,
        )

        init_db()
        artist_dir = test_music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)

        masked_file = artist_dir / "F____d My Way Up to the Top.m4a"
        masked_file.write_text("audio")
        (artist_dir / "F____d My Way Up to the Top.lrc").write_text("lyrics")

        with get_db_connection() as conn:
            with conn:
                artist_id = get_or_create_artist(conn, "Lana Del Rey")
                upsert_track(
                    conn,
                    artist_id,
                    None,
                    "Lana Del Rey - Fucked My Way Up To The Top",
                    "Fucked My Way Up To The Top",
                    "completed",
                    str(masked_file),
                )

        itunes_result = {
            "trackName": "F****d My Way Up to the Top",
            "artistName": "Lana Del Rey",
        }

        with patch("music_manager.metadata.resolve_itunes_metadata", return_value=itunes_result):
            result = repair_collection_paths("Lana Del Rey")

        expected = artist_dir / "Fucked My Way Up To The Top.m4a"
        expected_lrc = artist_dir / "Fucked My Way Up To The Top.lrc"

        assert result["renamed"] == 1
        assert result["db_updated"] == 1
        assert expected.exists()
        assert expected_lrc.exists()
        assert not masked_file.exists()

        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT file_path FROM tracks")
            assert cursor.fetchone()["file_path"] == str(expected)


def test_repair_collection_paths_dry_run_leaves_files_and_db(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"

    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):

        from music_manager.database import (
            get_db_connection,
            get_or_create_artist,
            init_db,
            repair_collection_paths,
            upsert_track,
        )

        init_db()
        artist_dir = test_music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)
        masked_file = artist_dir / "F____d My Way Up to the Top.m4a"
        masked_file.write_text("audio")

        with get_db_connection() as conn:
            with conn:
                artist_id = get_or_create_artist(conn, "Lana Del Rey")
                upsert_track(
                    conn,
                    artist_id,
                    None,
                    "Lana Del Rey - Fucked My Way Up To The Top",
                    "Fucked My Way Up To The Top",
                    "completed",
                    str(masked_file),
                )

        itunes_result = {"trackName": "F****d My Way Up to the Top", "artistName": "Lana Del Rey"}

        with patch("music_manager.metadata.resolve_itunes_metadata", return_value=itunes_result):
            result = repair_collection_paths("Lana Del Rey", dry_run=True)

        assert result["renamed"] == 1
        assert result["db_updated"] == 1
        assert masked_file.exists()

        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT file_path FROM tracks")
            assert cursor.fetchone()["file_path"] == str(masked_file)


def test_reembed_collection_all_tracks(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"

    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):

        from music_manager.database import (
            get_db_connection,
            get_or_create_artist,
            init_db,
            reembed_collection,
            upsert_track,
        )

        init_db()
        artist_dir = test_music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)
        (artist_dir / "Video Games.m4a").write_bytes(b"\x00" * 64)
        (artist_dir / "Blue Jeans.m4a").write_bytes(b"\x00" * 64)

        with get_db_connection() as conn:
            with conn:
                artist_id = get_or_create_artist(conn, "Lana Del Rey")
                upsert_track(
                    conn, artist_id, None,
                    "Lana Del Rey - Video Games", "Video Games", "completed",
                    str(artist_dir / "Video Games.m4a"), album="Born to Die",
                )
                upsert_track(
                    conn, artist_id, None,
                    "Lana Del Rey - Blue Jeans", "Blue Jeans", "failed",
                    str(artist_dir / "Blue Jeans.m4a"), album="Born to Die",
                )

        def fake_embed(path, artist, title, album=None):
            return True, path

        with patch("music_manager.metadata.embed_m4a_metadata", side_effect=fake_embed) as mock_embed:
            result = reembed_collection("Lana Del Rey", all_tracks=True)

        assert result["embedded"] == 2
        assert result["failed"] == []
        assert mock_embed.call_count == 2

        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT status FROM tracks ORDER BY title")
            assert [row["status"] for row in cursor.fetchall()] == ["completed", "completed"]


def test_reembed_collection_multiple_tracks(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"

    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):

        from music_manager.database import (
            get_db_connection,
            get_or_create_artist,
            init_db,
            reembed_collection,
            upsert_track,
        )

        init_db()
        artist_dir = test_music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)
        (artist_dir / "Video Games.m4a").write_bytes(b"\x00" * 64)
        (artist_dir / "Blue Jeans.m4a").write_bytes(b"\x00" * 64)
        (artist_dir / "Honeymoon.m4a").write_bytes(b"\x00" * 64)

        with get_db_connection() as conn:
            with conn:
                artist_id = get_or_create_artist(conn, "Lana Del Rey")
                for title in ("Video Games", "Blue Jeans", "Honeymoon"):
                    upsert_track(
                        conn, artist_id, None,
                        f"Lana Del Rey - {title}", title, "pending",
                        str(artist_dir / f"{title}.m4a"),
                    )

        with patch("music_manager.metadata.embed_m4a_metadata", return_value=(True, "ok.m4a")):
            result = reembed_collection(
                "Lana Del Rey",
                track_fragments=["Video Games", "Honeymoon"],
            )

        assert result["embedded"] == 2
        assert result["failed"] == []


def test_reembed_collection_uses_query_artist_not_folder_name(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"

    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):

        from music_manager.database import (
            get_db_connection,
            get_or_create_artist,
            init_db,
            reembed_collection,
            upsert_track,
        )

        init_db()
        artist_dir = test_music_dir / "artist" / "Lana Del Ray"
        artist_dir.mkdir(parents=True)
        audio = artist_dir / "Diet Mountain Dew.m4a"
        audio.write_bytes(b"\x00" * 64)

        with get_db_connection() as conn:
            with conn:
                artist_id = get_or_create_artist(conn, "Lana Del Ray")
                upsert_track(
                    conn, artist_id, None,
                    "Lana Del Rey - Diet Mountain Dew",
                    "Diet Mountain Dew",
                    "failed",
                    str(audio),
                    album="Born to Die",
                )

        with patch("music_manager.metadata.embed_m4a_metadata", return_value=(True, str(audio))) as mock_embed:
            reembed_collection("Lana Del Ray", track_fragments=["Diet Mountain Dew"])

        mock_embed.assert_called_once_with(
            str(audio), "Lana Del Rey", "Diet Mountain Dew", album="Born to Die"
        )


def test_reembed_collection_dry_run(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"

    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):

        from music_manager.database import (
            get_db_connection,
            get_or_create_artist,
            init_db,
            reembed_collection,
            upsert_track,
        )

        init_db()
        artist_dir = test_music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)
        (artist_dir / "Video Games.m4a").write_bytes(b"\x00" * 64)

        with get_db_connection() as conn:
            with conn:
                artist_id = get_or_create_artist(conn, "Lana Del Rey")
                upsert_track(
                    conn, artist_id, None,
                    "Lana Del Rey - Video Games", "Video Games", "failed",
                    str(artist_dir / "Video Games.m4a"),
                )

        with patch("music_manager.metadata.embed_m4a_metadata") as mock_embed:
            result = reembed_collection("Lana Del Rey", all_tracks=True, dry_run=True)

        assert result["embedded"] == 1
        mock_embed.assert_not_called()

        with get_db_connection() as conn:
            assert conn.execute("SELECT status FROM tracks").fetchone()["status"] == "failed"


def test_reembed_collection_parallel(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"

    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):

        from music_manager.database import (
            get_db_connection,
            get_or_create_artist,
            init_db,
            reembed_collection,
            upsert_track,
        )

        init_db()
        artist_dir = test_music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)
        for title in ("A", "B", "C"):
            (artist_dir / f"{title}.m4a").write_bytes(b"\x00" * 64)

        with get_db_connection() as conn:
            with conn:
                artist_id = get_or_create_artist(conn, "Lana Del Rey")
                for title in ("A", "B", "C"):
                    upsert_track(
                        conn, artist_id, None,
                        f"Lana Del Rey - {title}", title, "failed",
                        str(artist_dir / f"{title}.m4a"),
                    )

        with patch("music_manager.metadata.embed_m4a_metadata", return_value=(True, "ok.m4a")) as mock_embed:
            result = reembed_collection("Lana Del Rey", all_tracks=True, threads=3)

        assert result["embedded"] == 3
        assert mock_embed.call_count == 3


def test_init_db(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"
    
    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):
         
        from music_manager.database import init_db, get_db_connection
        init_db()
        
        # Check if the tables exist
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
            tables = [row["name"] for row in cursor.fetchall()]
            assert "artists" in tables
            assert "tracks" in tables

def test_crud_helpers(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"
    
    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):
        
        from music_manager.database import init_db, get_db_connection, get_or_create_artist, upsert_track, get_pending_tracks
        init_db()
        
        with get_db_connection() as conn:
            # Get or create artist
            artist_id = get_or_create_artist(conn, "Lana Del Rey")
            assert artist_id == 1
            
            # Try getting the same artist again
            artist_id_again = get_or_create_artist(conn, "Lana Del Rey")
            assert artist_id_again == 1
            
            # Upsert a pending track
            track_id = upsert_track(conn, artist_id, "spotify:track:123", "Lana Del Rey - Born To Die", "Born To Die", "pending")
            assert track_id == 1
            
            # Get pending tracks
            pending = get_pending_tracks(conn, artist_id)
            assert len(pending) == 1
            assert pending[0]["spotify_uri"] == "spotify:track:123"
            assert pending[0]["status"] == "pending"
            
            # Update the track status to completed
            upsert_track(conn, artist_id, "spotify:track:123", "Lana Del Rey - Born To Die", "Born To Die", "completed", "/path/to/Born To Die.m4a")
            
            # Pending tracks should now be empty
            pending_after = get_pending_tracks(conn, artist_id)
            assert len(pending_after) == 0

def test_bootstrap_collection(tmp_path):
    # Override config DB_PATH and MUSIC_DIR for isolation
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"
    
    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):
         
        from music_manager.database import init_db, get_db_connection, bootstrap_collection, get_pending_tracks
        
        artist_dir = test_music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)
        
        # Create a dummy tracks.txt with two songs
        tracks_txt = artist_dir / "tracks.txt"
        tracks_txt.write_text("Lana Del Rey - Born To Die\nLana Del Rey - Video Games\n")
        
        # 1 song is present on disk, 1 is missing
        (artist_dir / "Born To Die.m4a").write_text("audio")
        
        bootstrap_collection("Lana Del Rey")
        
        with get_db_connection() as conn:
            # Assert 2 rows inserted
            cursor = conn.cursor()
            cursor.execute("SELECT count(*) as count FROM tracks")
            assert cursor.fetchone()["count"] == 2
            
            # Assert pending tracks
            pending = get_pending_tracks(conn, 1)
            assert len(pending) == 1
            assert pending[0]["title"] == "Video Games"
            assert pending[0]["status"] == "pending"


def test_bootstrap_collection_sync_delete(tmp_path):
    """Tracks removed from the tracklist are pruned when sync_delete=True."""
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"

    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):

        from music_manager.database import get_db_connection, bootstrap_collection

        artist_dir = test_music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)

        tracks_txt = artist_dir / "tracks.txt"
        tracks_txt.write_text("Lana Del Rey - Born To Die\nLana Del Rey - Video Games\n")
        bootstrap_collection("Lana Del Rey", sync_delete=False)

        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute("SELECT COUNT(*) AS n FROM tracks")
            assert c.fetchone()["n"] == 2

        # Create audio and lyrics files on disk for the track to be deleted
        video_games_file = artist_dir / "Video Games.m4a"
        video_games_file.write_text("audio content")
        video_games_lrc = artist_dir / "Video Games.lrc"
        video_games_lrc.write_text("lyrics content")

        # Mark it completed in the DB so it has a valid file_path
        with get_db_connection() as conn:
            with conn:
                conn.execute(
                    "UPDATE tracks SET status = 'completed', file_path = ? WHERE query = ?",
                    (str(video_games_file), "Lana Del Rey - Video Games")
                )

        assert video_games_file.exists()
        assert video_games_lrc.exists()

        # Remove one song from the tracklist
        tracks_txt.write_text("Lana Del Rey - Born To Die\n")
        result = bootstrap_collection("Lana Del Rey", sync_delete=True)

        assert result["removed"] == 1
        assert result["upserted"] == 1

        # Assert files are physically deleted from disk
        assert not video_games_file.exists()
        assert not video_games_lrc.exists()

        # Assert removed_tracks.txt was written in the collection's directory
        removed_file = artist_dir / "removed_tracks.txt"
        assert removed_file.exists()
        removed_content = removed_file.read_text()
        assert "Lana Del Rey - Video Games" in removed_content

        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute("SELECT COUNT(*) AS n FROM tracks")
            assert c.fetchone()["n"] == 1
            c.execute("SELECT title FROM tracks")
            assert c.fetchone()["title"] == "Born To Die"


def test_bootstrap_collection_no_sync_delete_preserves_stale(tmp_path):
    """When sync_delete=False, tracks removed from the tracklist are kept in the DB."""
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"

    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):

        from music_manager.database import get_db_connection, bootstrap_collection

        artist_dir = test_music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)

        tracks_txt = artist_dir / "tracks.txt"
        tracks_txt.write_text("Lana Del Rey - Born To Die\nLana Del Rey - Video Games\n")
        bootstrap_collection("Lana Del Rey", sync_delete=False)

        # Remove one song — but run without sync_delete
        tracks_txt.write_text("Lana Del Rey - Born To Die\n")
        result = bootstrap_collection("Lana Del Rey", sync_delete=False)

        assert result["removed"] == 0
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute("SELECT COUNT(*) AS n FROM tracks")
            assert c.fetchone()["n"] == 2  # both tracks still present


def test_bootstrap_preserves_completed_after_itunes_rename(tmp_path):
    """Regression: bootstrap must NOT downgrade a completed track back to
    pending when the file was renamed to the iTunes canonical title and the
    expected filename (derived from the tracklist entry) no longer matches.

    Scenario:
      - Tracklist:  "Lana Del Rey - West Coast"
      - Expected:   West Coast.m4a
      - Actual file after iTunes embedding + rename:
                    West Coast - The GRADES Icon Mix.m4a
      - bootstrap disk scan: expected name not found, fuzzy match fails
        (title "west coast" IS a substring of the filename, so fuzzy DOES
        match here — but for tracks where iTunes diverges heavily it doesn't)
      - Without the fix: status overwritten to "pending" → re-downloaded
      - With the fix: existing completed status + file_path preserved
    """
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"

    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):

        from music_manager.database import get_db_connection, bootstrap_collection, get_or_create_artist, upsert_track

        artist_dir = test_music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)

        tracks_txt = artist_dir / "tracks.txt"
        tracks_txt.write_text("Lana Del Rey - West Coast\n")

        # First bootstrap — no file yet, track is pending
        bootstrap_collection("Lana Del Rey")
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute("SELECT status FROM tracks")
            assert c.fetchone()["status"] == "pending"

        # Simulate: file downloaded and renamed to iTunes canonical title
        # (completely different from the expected "West Coast.m4a")
        canonical_file = artist_dir / "West Coast - The GRADES Icon Mix.m4a"
        canonical_file.write_text("audio data")

        # Manually mark as completed in the DB (as the downloader would)
        with get_db_connection() as conn:
            with conn:
                conn.execute(
                    "UPDATE tracks SET status='completed', file_path=? WHERE query=?",
                    (str(canonical_file), "Lana Del Rey - West Coast"),
                )

        # Second bootstrap — disk scan finds no "West Coast.m4a", fuzzy
        # match on "west coast" would hit the canonical file name so this
        # case actually passes the fuzzy check; but to test the DB-fallback
        # path, delete the canonical file temporarily and use a name that
        # shares NO substring with "west coast".
        canonical_file.unlink()
        divergent_file = artist_dir / "Summertime Sadness (Radio Edit).m4a"
        divergent_file.write_text("audio data")

        # Update DB to point to the divergent path
        with get_db_connection() as conn:
            with conn:
                conn.execute(
                    "UPDATE tracks SET file_path=? WHERE query=?",
                    (str(divergent_file), "Lana Del Rey - West Coast"),
                )

        # bootstrap again — "west coast" won't match "summertime sadness..."
        # The DB-fallback must preserve completed + correct file_path
        result = bootstrap_collection("Lana Del Rey")

        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute("SELECT status, file_path FROM tracks")
            row = c.fetchone()
            assert row["status"] == "completed", \
                "bootstrap must not downgrade a completed track when the file still exists"
            assert row["file_path"] == str(divergent_file)


def test_database_auto_schema_upgrade(tmp_path):
    test_db_path = tmp_path / "legacy_music_manager.db"
    
    # 1. Create a legacy database manually without the is_playlist column
    conn = sqlite3.connect(str(test_db_path))
    try:
        conn.execute("""
        CREATE TABLE artists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            sanitized_name TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        """)
        conn.execute("""
        CREATE TABLE tracks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            artist_id INTEGER NOT NULL,
            spotify_uri TEXT UNIQUE,
            query TEXT NOT NULL,
            title TEXT NOT NULL,
            album TEXT,
            file_path TEXT,
            status TEXT NOT NULL,
            failure_reason TEXT,
            last_attempt DATETIME,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (artist_id) REFERENCES artists(id) ON DELETE CASCADE
        );
        """)
        # Insert a dummy legacy artist
        conn.execute("INSERT INTO artists (name, sanitized_name) VALUES ('Lana Del Rey', 'Lana_Del_Rey');")
        conn.commit()
    finally:
        conn.close()

    # 2. Run migrate_database_schema on this connection and verify columns
    from music_manager.database import migrate_database_schema, get_db_connection
    
    # We patch DB_PATH so get_db_connection goes to our test database
    with patch("music_manager.database.DB_PATH", str(test_db_path)):
        with get_db_connection() as test_conn:
            # Run schema migration
            migrate_database_schema(test_conn)
            test_conn.commit()
            
            # Check table info
            cursor = test_conn.execute("PRAGMA table_info(artists);")
            columns = [row["name"] for row in cursor.fetchall()]
            assert "is_playlist" in columns
            
            # Check default value
            cursor = test_conn.execute("SELECT name, is_playlist FROM artists WHERE name = 'Lana Del Rey';")
            row = cursor.fetchone()
            assert row["name"] == "Lana Del Rey"
            assert row["is_playlist"] == 0


def test_collection_name_conflict_artist_vs_playlist(tmp_path):
    test_db_path = tmp_path / "music_manager.db"
    with patch("music_manager.database.DB_PATH", str(test_db_path)):
        from music_manager.database import (
            init_db,
            get_db_connection,
            get_or_create_collection,
            CollectionNameConflictError,
        )

        init_db()
        with get_db_connection() as conn:
            with conn:
                get_or_create_collection(conn, "chill", is_playlist=False)
            with pytest.raises(CollectionNameConflictError, match="chill"):
                get_or_create_collection(conn, "chill", is_playlist=True)


def test_export_playlist_m3u_writes_existing_and_missing(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"
    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):
        from music_manager.database import (
            init_db, get_db_connection, get_or_create_collection, upsert_track, export_playlist_m3u
        )
        init_db()
        playlist_dir = test_music_dir / "playlist" / "Current"
        playlist_dir.mkdir(parents=True)
        artist_dir = test_music_dir / "artist" / "Akon"
        artist_dir.mkdir(parents=True)
        audio = artist_dir / "Lonely.m4a"
        audio.write_bytes(b"a")

        with get_db_connection() as conn:
            with conn:
                pid = get_or_create_collection(conn, "Current", is_playlist=True)
                upsert_track(conn, pid, None, "Akon - Lonely", "Lonely", "completed", str(audio))
                upsert_track(conn, pid, None, "Akon - Smack That", "Smack That", "pending", None)

        result = export_playlist_m3u("Current")
        assert result["exported"] == 1
        assert result["missing"] == 1
        assert os.path.exists(result["m3u_path"])
        assert os.path.exists(result["missing_csv_path"])
        assert "Lonely.m4a" in open(result["m3u_path"], encoding="utf-8").read()


def test_cleanup_playlist_links_removes_local_audio_only(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"
    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):
        from music_manager.database import (
            init_db, get_db_connection, get_or_create_collection, upsert_track, cleanup_playlist_links
        )
        init_db()
        playlist_dir = test_music_dir / "playlist" / "Current"
        playlist_dir.mkdir(parents=True)
        artist_dir = test_music_dir / "artist" / "Akon"
        artist_dir.mkdir(parents=True)
        canonical = artist_dir / "Lonely.m4a"
        canonical.write_bytes(b"a")
        local_audio = playlist_dir / "Lonely.m4a"
        local_lrc = playlist_dir / "Lonely.lrc"
        local_audio.write_bytes(b"a")
        local_lrc.write_text("l")

        with get_db_connection() as conn:
            with conn:
                pid = get_or_create_collection(conn, "Current", is_playlist=True)
                upsert_track(conn, pid, None, "Akon - Lonely", "Lonely", "completed", str(canonical))

        dry = cleanup_playlist_links("Current", dry_run=True)
        assert dry["removed_audio"] == 1
        assert local_audio.exists()

        result = cleanup_playlist_links("Current", dry_run=False)
        assert result["removed_audio"] == 1
        assert not local_audio.exists()
        assert not local_lrc.exists()
        assert canonical.exists()


def test_playlist_sync_delete_does_not_remove_canonical_artist_file(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"
    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):
        from music_manager.database import (
            init_db, get_db_connection, get_or_create_collection, upsert_track, bootstrap_collection
        )
        init_db()

        playlist_dir = test_music_dir / "playlist" / "Current"
        playlist_dir.mkdir(parents=True)
        (playlist_dir / "tracks.txt").write_text("", encoding="utf-8")

        artist_dir = test_music_dir / "artist" / "Akon"
        artist_dir.mkdir(parents=True)
        canonical = artist_dir / "Lonely.m4a"
        canonical.write_bytes(b"a")
        (artist_dir / "Lonely.lrc").write_text("l", encoding="utf-8")

        with get_db_connection() as conn:
            with conn:
                pid = get_or_create_collection(conn, "Current", is_playlist=True)
                upsert_track(
                    conn, pid, None, "Akon - Lonely", "Lonely", "completed", str(canonical)
                )

        result = bootstrap_collection("Current", is_playlist=True, sync_delete=True)
        assert result["removed"] == 1
        assert canonical.exists(), "canonical artist audio must not be deleted by playlist prune"
        assert (artist_dir / "Lonely.lrc").exists(), "canonical lyrics must not be deleted by playlist prune"


def test_artist_sync_delete_does_not_remove_file_referenced_by_playlist(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"
    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):
        from music_manager.database import (
            init_db, get_db_connection, get_or_create_collection, upsert_track, bootstrap_collection
        )
        init_db()

        lana_dir = test_music_dir / "artist" / "Lana Del Rey"
        lana_dir.mkdir(parents=True)
        (lana_dir / "tracks.txt").write_text("", encoding="utf-8")

        playlist_dir = test_music_dir / "playlist" / "current"
        playlist_dir.mkdir(parents=True)

        canonical = lana_dir / "Blue Banisters.m4a"
        canonical.write_bytes(b"a")
        canonical_lrc = lana_dir / "Blue Banisters.lrc"
        canonical_lrc.write_text("l", encoding="utf-8")

        with get_db_connection() as conn:
            with conn:
                artist_id = get_or_create_collection(conn, "Lana Del Rey", is_playlist=False)
                playlist_id = get_or_create_collection(conn, "current", is_playlist=True)
                upsert_track(
                    conn, artist_id, None,
                    "Lana Del Rey - Blue Banisters", "Blue Banisters", "completed", str(canonical)
                )
                upsert_track(
                    conn, playlist_id, None,
                    "Lana Del Rey - Blue Banisters", "Blue Banisters", "completed", str(canonical)
                )

        result = bootstrap_collection("Lana Del Rey", is_playlist=False, sync_delete=True)
        assert result["removed"] == 1
        assert canonical.exists(), "artist prune must not delete shared canonical file"
        assert canonical_lrc.exists(), "artist prune must not delete shared lyrics file"

        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT COUNT(*) AS n FROM tracks t JOIN artists a ON t.artist_id=a.id "
                "WHERE a.name='current' AND a.is_playlist=1"
            )
            assert cursor.fetchone()["n"] == 1
