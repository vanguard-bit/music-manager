import os
import subprocess
from unittest.mock import patch, MagicMock
import pytest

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
        # Write the output file for Video Games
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

        # subprocess.run should only be called once (for Video Games), not for Born To Die
        assert mock_run.call_count == 1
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
        # Write the output file for Blue Jeans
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
        
        assert mock_run.call_count == 1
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

    # subprocess.run returns error code
    def side_effect_subprocess(cmd, *args, **kwargs):
        proc = MagicMock()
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
        
        assert mock_run.call_count == 1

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


def test_downloader_hardlinks_duplicates(mock_env):
    """
    Verify that when a track already exists as a completed file in the library,
    syncing a playlist containing that track will automatically hardlink the file
    instead of triggering a yt-dlp download.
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
        
        # Verify subprocess.run was NEVER called because we hardlinked instead
        assert mock_run.call_count == 0
        
        # Verify that the hardlinked files were created inside the playlist directory
        expected_audio = playlist_dir / "Born To Die.m4a"
        expected_lrc = playlist_dir / "Born To Die.lrc"
        
        assert expected_audio.exists()
        assert expected_lrc.exists()
        assert expected_audio.read_bytes() == b"audio_bytes_original"
        assert expected_lrc.read_bytes() == b"lyrics_bytes_original"
        
        # Verify both paths are indeed hardlinks of each other (they share the same inode!)
        assert os.stat(audio_path).st_ino == os.stat(expected_audio).st_ino
        assert os.stat(lrc_path).st_ino == os.stat(expected_lrc).st_ino
        
        # Check SQLite DB to confirm status is completed and file_path points to the playlist directory
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT status, file_path FROM tracks t JOIN artists a ON t.artist_id = a.id WHERE a.name = ? AND a.is_playlist = 1",
                ("Chill Hits",)
            )
            row = cursor.fetchone()
            assert row is not None
            assert row["status"] == "completed"
            assert row["file_path"] == str(expected_audio)
