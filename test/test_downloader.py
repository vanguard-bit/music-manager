import json
import os
import subprocess
from unittest.mock import patch, MagicMock
import pytest


def _mock_search_then_download_side_effect(default_duration=180, audio_bytes=b"audio_bytes"):
    """Return subprocess side_effect: search JSON then write audio on download."""
    def side_effect_subprocess(cmd, *args, **kwargs):
        proc = MagicMock()
        if "--dump-single-json" in cmd:
            proc.returncode = 0
            proc.stdout = json.dumps({
                "entries": [
                    {
                        "id": "mockvid",
                        "duration": default_duration,
                        "webpage_url": "https://www.youtube.com/watch?v=mockvid",
                    }
                ]
            })
            proc.stderr = ""
            return proc
        if "--extract-audio" in cmd:
            for i, arg in enumerate(cmd):
                if arg == "--output":
                    out_path = cmd[i + 1].replace(".%(ext)s", ".m4a")
                    with open(out_path, "wb") as f:
                        f.write(audio_bytes)
                    break
            proc.returncode = 0
            proc.stdout = "Success"
            proc.stderr = ""
            return proc
        proc.returncode = 1
        proc.stdout = ""
        proc.stderr = "unexpected command"
        return proc
    return side_effect_subprocess


from music_manager.downloader import _pick_youtube_entry


def test_pick_youtube_entry_prefers_duration_match():
    entries = [
        {"id": "a", "duration": 240, "webpage_url": "https://y.t/a"},
        {"id": "b", "duration": 181, "webpage_url": "https://y.t/b"},
    ]
    picked, note = _pick_youtube_entry(entries, expected_duration=180.0)
    assert picked["id"] == "b"
    assert note is None


def test_pick_youtube_entry_fallback_when_none_match():
    entries = [
        {"id": "a", "duration": 300, "webpage_url": "https://y.t/a"},
    ]
    picked, note = _pick_youtube_entry(entries, expected_duration=180.0)
    assert picked["id"] == "a"
    assert note

@pytest.fixture
def mock_env(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"
    test_cookies_path = tmp_path / "songs" / "ytcookies.txt"

    test_music_dir.mkdir(parents=True, exist_ok=True)
    os.makedirs(os.path.dirname(test_cookies_path), exist_ok=True)

    with patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.COOKIES_PATH", str(test_cookies_path)), \
         patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.downloader.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.downloader.COOKIES_PATH", str(test_cookies_path)):
         
         from music_manager.database import init_db
         init_db()
         yield {
             "music_dir": test_music_dir,
             "db_path": test_db_path,
             "cookies_path": test_cookies_path,
         }


def test_download_skips_already_completed(mock_env):
    """
    Verify that already completed tracks (either marked completed in the database or present on disk)
    are completely skipped without running yt-dlp.
    """
    music_dir = mock_env["music_dir"]
    artist_dir = music_dir / "artist" / "Lana Del Rey"
    artist_dir.mkdir(parents=True, exist_ok=True)

    # 1. Create a tracks.txt list
    tracks_txt = artist_dir / "tracks.txt"
    tracks_txt.write_text("Lana Del Rey - Born To Die\nLana Del Rey - Video Games\n")

    # 2. Born To Die is already completed and exists on disk
    (artist_dir / "Born To Die.m4a").write_bytes(b"audio_bytes")

    # Mock subprocess.run, resolve_itunes_metadata, and embed_m4a_metadata
    def side_effect_subprocess(cmd, *args, **kwargs):
        if "--dump-single-json" in cmd:
            proc = MagicMock()
            proc.returncode = 0
            proc.stdout = json.dumps({
                "entries": [{
                    "id": "vg",
                    "duration": 280,
                    "webpage_url": "https://www.youtube.com/watch?v=vg",
                }]
            })
            proc.stderr = ""
            return proc
        for i, arg in enumerate(cmd):
            if arg == "--output":
                out_pattern = cmd[i + 1]
                out_path = out_pattern.replace(".%(ext)s", ".m4a")
                with open(out_path, "wb") as f:
                    f.write(b"new_audio_bytes")
                break
        proc = MagicMock()
        proc.returncode = 0
        proc.stdout = "Success"
        proc.stderr = ""
        return proc

    mock_itunes_result = {
        "trackName": "Video Games",
        "artistName": "Lana Del Rey",
        "collectionName": "Born To Die",
    }

    with patch("subprocess.run", side_effect=side_effect_subprocess) as mock_run, \
         patch("music_manager.downloader.resolve_itunes_metadata", return_value=mock_itunes_result), \
         patch("music_manager.downloader.embed_m4a_metadata") as mock_embed:
         
        mock_embed.return_value = (True, str(artist_dir / "Video Games.m4a"))
        
        from music_manager.downloader import run_yt_download
        success = run_yt_download("Lana Del Rey", threads=2)
        assert success is True

        # subprocess.run: search + download for Video Games only
        assert mock_run.call_count == 2
        called_cmds = [call.args[0] for call in mock_run.call_args_list]
        assert any("Video Games" in cmd[-1] for cmd in called_cmds)
        assert not any("Born To Die" in cmd[-1] for cmd in called_cmds)


def test_pending_tracks_are_downloaded_and_completed(mock_env):
    """
    Verify that pending tracks are downloaded, embedded, and successfully updated to completed inside SQLite.
    """
    music_dir = mock_env["music_dir"]
    artist_dir = music_dir / "artist" / "Lana Del Rey"
    artist_dir.mkdir(parents=True, exist_ok=True)

    tracks_txt = artist_dir / "tracks.txt"
    tracks_txt.write_text("Lana Del Rey - Blue Jeans\n")

    def side_effect_subprocess(cmd, *args, **kwargs):
        if "--dump-single-json" in cmd:
            proc = MagicMock()
            proc.returncode = 0
            proc.stdout = json.dumps({
                "entries": [{
                    "id": "bj",
                    "duration": 210,
                    "webpage_url": "https://www.youtube.com/watch?v=bj",
                }]
            })
            proc.stderr = ""
            return proc
        for i, arg in enumerate(cmd):
            if arg == "--output":
                out_pattern = cmd[i + 1]
                out_path = out_pattern.replace(".%(ext)s", ".m4a")
                with open(out_path, "wb") as f:
                    f.write(b"blue_jeans_audio")
                break
        proc = MagicMock()
        proc.returncode = 0
        proc.stdout = "Success"
        proc.stderr = ""
        return proc

    mock_itunes_result = {
        "trackName": "Blue Jeans",
        "artistName": "Lana Del Rey",
        "collectionName": "Born To Die",
    }

    with patch("subprocess.run", side_effect=side_effect_subprocess) as mock_run, \
         patch("music_manager.downloader.resolve_itunes_metadata", return_value=mock_itunes_result), \
         patch("music_manager.downloader.embed_m4a_metadata") as mock_embed:
         
        mock_embed.return_value = (True, str(artist_dir / "Blue Jeans.m4a"))

        from music_manager.downloader import run_yt_download
        success = run_yt_download("Lana Del Rey")
        assert success is True
        
        assert mock_run.call_count == 2
        assert mock_embed.call_count == 1

        # Check SQLite DB
        from music_manager.database import get_db_connection
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT status, file_path, failure_reason FROM tracks WHERE query = ?", ("Lana Del Rey - Blue Jeans",))
            row = cursor.fetchone()
            assert row is not None
            assert row["status"] == "completed"
            assert row["file_path"] == str(artist_dir / "Blue Jeans.m4a")
            assert row["failure_reason"] is None


def test_download_failures_recorded_in_db(mock_env):
    """
    Verify that failures (e.g. yt-dlp error) are correctly written to the database with error details.
    """
    music_dir = mock_env["music_dir"]
    artist_dir = music_dir / "artist" / "Lana Del Rey"
    artist_dir.mkdir(parents=True, exist_ok=True)

    tracks_txt = artist_dir / "tracks.txt"
    tracks_txt.write_text("Lana Del Rey - National Anthem\n")

    def side_effect_subprocess(cmd, *args, **kwargs):
        proc = MagicMock()
        if "--dump-single-json" in cmd:
            proc.returncode = 0
            proc.stdout = json.dumps({
                "entries": [{
                    "id": "na",
                    "duration": 200,
                    "webpage_url": "https://www.youtube.com/watch?v=na",
                }]
            })
            proc.stderr = ""
            return proc
        proc.returncode = 1
        proc.stdout = "Failed due to geolocation restriction"
        proc.stderr = "ERROR: Video unavailable in your country"
        return proc

    with patch("subprocess.run", side_effect=side_effect_subprocess) as mock_run, \
         patch("music_manager.downloader.resolve_itunes_metadata", return_value=None):

        from music_manager.downloader import run_yt_download
        # We expect run_yt_download to return True because it manages the pool of downloads and failure is recorded in DB
        success = run_yt_download("Lana Del Rey")
        assert success is True
        
        assert mock_run.call_count == 2

        # Check SQLite DB
        from music_manager.database import get_db_connection
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT status, file_path, failure_reason FROM tracks WHERE query = ?", ("Lana Del Rey - National Anthem",))
            row = cursor.fetchone()
            assert row is not None
            assert row["status"] == "failed"
            assert row["file_path"] is None
            assert "Download failed" in row["failure_reason"]


def test_punctuation_only_title_retries_with_album_context(mock_env):
    music_dir = mock_env["music_dir"]
    artist_dir = music_dir / "artist" / "Billie Eilish"
    artist_dir.mkdir(parents=True, exist_ok=True)
    (artist_dir / "playlist.csv").write_text(
        "Track Name,Artist Name(s),Album Name\n"
        "\"!!!!!!!\",Billie Eilish,\"WHEN WE ALL FALL ASLEEP, WHERE DO WE GO?\"\n"
    )

    search_queries = []

    def side_effect_subprocess(cmd, *args, **kwargs):
        proc = MagicMock()
        if "--dump-single-json" in cmd:
            search_queries.append(cmd[-1])
            if len(search_queries) == 1:
                proc.returncode = 1
                proc.stdout = ""
                proc.stderr = "Downloading 0 items"
            else:
                proc.returncode = 0
                proc.stdout = json.dumps({
                    "entries": [{
                        "id": "intro",
                        "duration": 30,
                        "webpage_url": "https://www.youtube.com/watch?v=intro",
                    }]
                })
                proc.stderr = ""
            return proc
        for i, arg in enumerate(cmd):
            if arg == "--output":
                out_path = cmd[i + 1].replace(".%(ext)s", ".m4a")
                with open(out_path, "wb") as f:
                    f.write(b"intro_audio")
                break
        proc.returncode = 0
        proc.stdout = "Success"
        proc.stderr = ""
        return proc

    with patch("subprocess.run", side_effect=side_effect_subprocess):
        from music_manager.downloader import run_yt_download
        success = run_yt_download("Billie Eilish")
        assert success is True

    assert len(search_queries) == 2
    assert "ytsearch3:Billie Eilish - !!!!!!!" in search_queries[0]
    assert "ytsearch3:Billie Eilish WHEN WE ALL FALL ASLEEP, WHERE DO WE GO? intro" in search_queries[1]


def test_downloader_does_not_hardlink_same_title_different_artist(mock_env):
    """Title-only collisions (e.g. two artists' 'The Greatest') must not hardlink."""
    music_dir = mock_env["music_dir"]

    billie_dir = music_dir / "artist" / "Billie Eilish"
    billie_dir.mkdir(parents=True, exist_ok=True)
    billie_audio = billie_dir / "The Greatest.m4a"
    billie_audio.write_bytes(b"billie_audio")

    lana_dir = music_dir / "artist" / "Lana Del Rey"
    lana_dir.mkdir(parents=True, exist_ok=True)
    (lana_dir / "tracks.txt").write_text("Lana Del Rey - The Greatest\n")

    from music_manager.database import get_db_connection, bootstrap_collection

    bootstrap_collection("Billie Eilish", is_playlist=False)
    with get_db_connection() as conn:
        with conn:
            conn.execute(
                "UPDATE tracks SET status = 'completed', file_path = ?, title = 'The Greatest' "
                "WHERE query = ?",
                (str(billie_audio), "Billie Eilish - The Greatest"),
            )

    bootstrap_collection("Lana Del Rey", is_playlist=False)

    with patch("subprocess.run", side_effect=_mock_search_then_download_side_effect(audio_bytes=b"lana_audio")) as mock_run, \
         patch("music_manager.downloader.resolve_itunes_metadata", return_value=None), \
         patch("music_manager.downloader.embed_m4a_metadata", return_value=(True, str(lana_dir / "The Greatest.m4a"))):
        from music_manager.downloader import run_yt_download

        run_yt_download("Lana Del Rey", is_playlist=False)
        assert mock_run.call_count == 2

    lana_audio = lana_dir / "The Greatest.m4a"
    assert lana_audio.exists()
    assert lana_audio.read_bytes() == b"lana_audio"
    assert os.stat(lana_audio).st_ino != os.stat(billie_audio).st_ino


def test_deduplicate_by_hardlink_requires_full_query():
    from music_manager.downloader import deduplicate_by_hardlink, hardlink_cache_key

    assert hardlink_cache_key("Lana Del Rey - The Greatest") == "lana del rey - the greatest"
    assert hardlink_cache_key(artist="Lana Del Rey", title="The Greatest") == "lana del rey - the greatest"
    assert hardlink_cache_key(title="The Greatest") is None

    cache = {"billie eilish - the greatest": "/tmp/billie.m4a"}
    success, _ = deduplicate_by_hardlink(
        "/tmp/lana/The Greatest.m4a",
        cache,
        "Lana Del Rey - The Greatest",
        artist="Lana Del Rey",
        title="The Greatest",
    )
    assert success is False


def test_downloader_playlist_reference_reuses_completed_without_hardlink(mock_env):
    """
    Verify that playlist sync in reference-only mode reuses canonical artist paths
    without creating playlist-local audio hardlinks.
    """
    music_dir = mock_env["music_dir"]
    
    # 1. Set up regular artist collection
    artist_dir = music_dir / "artist" / "Lana Del Rey"
    artist_dir.mkdir(parents=True, exist_ok=True)
    (artist_dir / "tracks.txt").write_text("Lana Del Rey - Born To Die\n")
    
    # Create the files on disk for the artist
    audio_path = artist_dir / "Born To Die.m4a"
    audio_path.write_bytes(b"audio_bytes_original")
    lrc_path = artist_dir / "Born To Die.lrc"
    lrc_path.write_bytes(b"lyrics_bytes_original")
    
    # Mark it as completed in database for the artist
    from music_manager.database import get_db_connection, bootstrap_collection
    bootstrap_collection("Lana Del Rey", is_playlist=False)
    with get_db_connection() as conn:
        with conn:
            conn.execute(
                "UPDATE tracks SET status = 'completed', file_path = ?, title = 'Born To Die' WHERE query = ?",
                (str(audio_path), "Lana Del Rey - Born To Die")
            )
            
    # 2. Set up the playlist collection
    playlist_dir = music_dir / "playlist" / "Chill Hits"
    playlist_dir.mkdir(parents=True, exist_ok=True)
    (playlist_dir / "tracks.txt").write_text("Lana Del Rey - Born To Die\n")
    
    # 3. Trigger sync for the playlist using a mocked subprocess.run to be absolutely sure it's not called
    with patch("subprocess.run") as mock_run:
        from music_manager.downloader import run_yt_download
        success = run_yt_download("Chill Hits", is_playlist=True)
        assert success is True
        
        # Verify subprocess.run was NEVER called because we reused canonical path
        assert mock_run.call_count == 0

        # Verify no playlist-local audio copies are created
        assert not (playlist_dir / "Born To Die.m4a").exists()
        assert not (playlist_dir / "Born To Die.lrc").exists()

        # Check SQLite DB to confirm status is completed and file_path points to canonical artist path
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT status, file_path FROM tracks t JOIN artists a ON t.artist_id = a.id WHERE a.name = ? AND a.is_playlist = 1",
                ("Chill Hits",)
            )
            row = cursor.fetchone()
            assert row is not None
            assert row["status"] == "completed"
            assert row["file_path"] == str(audio_path)


def test_playlist_reference_downloads_to_artist_directory(mock_env):
    """New playlist tracks download once into canonical artist directory."""
    music_dir = mock_env["music_dir"]

    playlist_dir = music_dir / "playlist" / "Road Trip"
    playlist_dir.mkdir(parents=True, exist_ok=True)
    (playlist_dir / "tracks.txt").write_text("Akon - Lonely\n")

    with patch("subprocess.run", side_effect=_mock_search_then_download_side_effect()), \
         patch("music_manager.downloader.embed_m4a_metadata", return_value=(True, str(music_dir / "artist" / "Akon" / "Lonely.m4a"))):
        from music_manager.downloader import run_yt_download
        assert run_yt_download("Road Trip", is_playlist=True) is True

    canonical = music_dir / "artist" / "Akon" / "Lonely.m4a"
    assert canonical.exists()
    assert not (playlist_dir / "Lonely.m4a").exists()

    from music_manager.database import get_db_connection
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT status, file_path FROM tracks t JOIN artists a ON t.artist_id=a.id WHERE a.name='Road Trip' AND a.is_playlist=1"
        )
        row = cursor.fetchone()
        assert row["status"] == "completed"
        assert row["file_path"] == str(canonical)


def test_download_single_track_skips_canonical_for_edit_variant_mismatch(mock_env):
    music_dir = mock_env["music_dir"]
    artist_dir = music_dir / "artist" / "Billie Eilish"
    artist_dir.mkdir(parents=True, exist_ok=True)
    # Existing base-version canonical file should not satisfy an explicit edit variant.
    (artist_dir / "Happier Than Ever.m4a").write_bytes(b"base_version")

    mismatch_match = {
        "trackName": "Happier Than Ever",
        "artistName": "Billie Eilish",
        "collectionName": "Happier Than Ever",
    }

    with patch("subprocess.run", side_effect=_mock_search_then_download_side_effect()) as mock_run, \
         patch("music_manager.downloader.resolve_itunes_metadata", return_value=mismatch_match):
        from music_manager.downloader import download_single_track

        success, audio_path, skipped = download_single_track(
            "Billie Eilish - Happier Than Ever - Edit",
            str(artist_dir),
            audio_format="m4a",
            index=1,
            total=1,
            album="Happier Than Ever (Edit)",
        )

    assert success is True
    assert skipped is False
    assert mock_run.call_count == 2
    assert audio_path == str(artist_dir / "Happier Than Ever - Edit.m4a")


def test_download_single_track_allows_canonical_for_collab_when_artist_matches(mock_env):
    music_dir = mock_env["music_dir"]
    artist_dir = music_dir / "artist" / "Billie Eilish"
    artist_dir.mkdir(parents=True, exist_ok=True)
    canonical = artist_dir / "&burn.m4a"
    canonical.write_bytes(b"collab_audio")

    collab_match = {
        "trackName": "&burn",
        "artistName": "Billie Eilish & Vince Staples",
        "collectionName": "&burn (with Vince Staples)",
    }

    with patch("subprocess.run") as mock_run, \
         patch("music_manager.downloader.resolve_itunes_metadata", return_value=collab_match):
        from music_manager.downloader import download_single_track

        success, audio_path, skipped = download_single_track(
            "Billie Eilish - &burn (with Vince Staples)",
            str(artist_dir),
            audio_format="m4a",
            index=1,
            total=1,
            album="&burn (with Vince Staples)",
        )

    assert success is True
    assert skipped is True
    assert audio_path == str(canonical)
    assert mock_run.call_count == 0
