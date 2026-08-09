import json
from unittest.mock import patch, MagicMock
from http.server import BaseHTTPRequestHandler
import pytest

# We import MobileHTTPHandler, get_network_ips, start_listeners, and execute_sync_pipeline
# from music_manager.mobile_server when they are implemented.
from music_manager.mobile_server import (
    MobileHTTPHandler,
    get_network_ips,
    start_listeners,
    execute_sync_pipeline
)

def test_get_home_page():
    with patch("music_manager.mobile_server.INDEX_HTML", "<html>HTML</html>"):
        handler = MagicMock()
        handler.path = "/"
        handler.command = "GET"
        MobileHTTPHandler.do_GET(handler)
        handler.send_response.assert_called_with(200)

def test_api_download_validation():
    handler = MagicMock()
    handler.path = "/api/download"
    handler.command = "POST"
    handler.rfile.read.return_value = b"{}"
    handler.headers = {"Content-Length": "2"}
    MobileHTTPHandler.do_POST(handler)
    handler.send_response.assert_called_with(400)

def test_get_network_ips():
    with patch("socket.socket") as mock_socket, \
         patch("socket.getaddrinfo") as mock_getaddrinfo, \
         patch("socket.gethostname") as mock_gethostname, \
         patch("subprocess.run") as mock_run:

        mock_instance = MagicMock()
        mock_instance.getsockname.return_value = ("192.168.1.50", 12345)
        mock_socket.return_value = mock_instance
        mock_gethostname.return_value = "my-test-host"
        mock_getaddrinfo.return_value = [
            (None, None, None, None, ("100.65.10.20", 0)),
            (None, None, None, None, ("127.0.0.1", 0)),
            (None, None, None, None, ("192.168.1.50", 0)),
            (None, None, None, None, ("8.8.8.8", 0)),
        ]

        def fake_run(cmd, *args, **kwargs):
            if cmd[:2] == ["ip", "-o"]:
                return MagicMock(
                    returncode=0,
                    stdout=(
                        "1: lo    inet 127.0.0.1/8 scope host lo\n"
                        "2: eth0    inet 192.168.1.50/24 brd 192.168.1.255 scope global eth0\n"
                        "3: tailscale0    inet 100.65.10.20/32 scope global tailscale0\n"
                        "4: docker0    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0"
                    ),
                )
            if cmd[:2] == ["tailscale", "ip"]:
                return MagicMock(returncode=0, stdout="100.65.10.20\n")
            return MagicMock(returncode=1, stdout="")

        mock_run.side_effect = fake_run

        ips = get_network_ips()
        assert "127.0.0.1" in ips
        assert "192.168.1.50" in ips
        assert "100.65.10.20" in ips
        assert "8.8.8.8" not in ips
        assert "172.17.0.1" not in ips

def test_execute_sync_pipeline_playlist_missing_no_create(tmp_path):
    with patch("music_manager.mobile_server.MUSIC_DIR", str(tmp_path)):
        ok, reason = execute_sync_pipeline(
            title="Video Games",
            artist="Lana Del Rey",
            album="Born to Die",
            playlist="Chill Hits",
            create_playlist=False
        )
        assert ok is False
        assert "does not exist" in reason

def test_execute_sync_pipeline_playlist_create_and_sync(tmp_path):
    with patch("music_manager.mobile_server.MUSIC_DIR", str(tmp_path)), \
         patch("subprocess.run") as mock_run:
        
        mock_run.return_value = MagicMock(returncode=0)
        
        ok, reason = execute_sync_pipeline(
            title="Video Games",
            artist="Lana Del Rey",
            album="Born to Die",
            playlist="Chill Hits",
            create_playlist=True
        )
        
        assert ok is True
        # Verify directory was created and CSV contains track
        csv_path = tmp_path / "playlist" / "Chill Hits" / "playlist.csv"
        assert csv_path.exists()
        with open(csv_path, "r", encoding="utf-8") as f:
            lines = f.read()
            assert "Video Games" in lines
            assert "Lana Del Rey" in lines

def test_execute_sync_pipeline_artist_tracks_and_sync(tmp_path):
    with patch("music_manager.mobile_server.MUSIC_DIR", str(tmp_path)), \
         patch("subprocess.run") as mock_run:
        
        mock_run.return_value = MagicMock(returncode=0)
        
        ok, reason = execute_sync_pipeline(
            title="Willow",
            artist="Taylor Swift",
            album="Evermore",
            playlist=None,
            create_playlist=False
        )
        
        assert ok is True
        csv_path = tmp_path / "artist" / "Taylor Swift" / "tracks.csv"
        assert csv_path.exists()

def test_execute_sync_pipeline_non_zero_exit(tmp_path):
    with patch("music_manager.mobile_server.MUSIC_DIR", str(tmp_path)), \
         patch("subprocess.run") as mock_run:
        
        mock_run.return_value = MagicMock(returncode=1, stderr="Error: Rate limited", stdout="")
        
        ok, reason = execute_sync_pipeline(
            title="Willow",
            artist="Taylor Swift",
            album="Evermore",
            playlist=None,
            create_playlist=False
        )
        
        assert ok is False
        assert reason == "Error: Rate limited"

def test_start_script_importable():
    import sys
    import os
    root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if root_dir not in sys.path:
        sys.path.insert(0, root_dir)
    from scripts.start_mobile_server import main
    assert main is not None

def test_execute_sync_pipeline_dynamic_csv_discovery(tmp_path):
    import os
    with patch("music_manager.mobile_server.MUSIC_DIR", str(tmp_path)), \
         patch("subprocess.run") as mock_run:
        
        mock_run.return_value = MagicMock(returncode=0)
        
        # Pre-create a custom CSV file inside a playlist folder
        playlist_dir = tmp_path / "playlist" / "Chill Hits"
        playlist_dir.mkdir(parents=True)
        custom_csv = playlist_dir / "Spotdl - Custom Export.csv"
        with open(custom_csv, "w", encoding="utf-8") as f:
            f.write("Track Name,Artist Name(s),Album Name\n")
            f.write("Radio,Lana Del Rey,Born To Die\n")
            
        ok, reason = execute_sync_pipeline(
            title="Video Games",
            artist="Lana Del Rey",
            album="Born to Die",
            playlist="Chill Hits",
            create_playlist=False
        )
        
        assert ok is True
        # playlist.csv should NOT be created
        assert not (playlist_dir / "playlist.csv").exists()
        # Custom CSV should contain the appended track
        with open(custom_csv, "r", encoding="utf-8") as f:
            lines = f.read()
            assert "Video Games" in lines
            assert "Radio" in lines

def test_execute_sync_pipeline_tracks_txt_migration(tmp_path):
    import os
    with patch("music_manager.mobile_server.MUSIC_DIR", str(tmp_path)), \
         patch("subprocess.run") as mock_run:
        
        mock_run.return_value = MagicMock(returncode=0)
        
        # Pre-create a legacy tracks.txt file inside an artist folder
        artist_dir = tmp_path / "artist" / "Taylor Swift"
        artist_dir.mkdir(parents=True)
        txt_file = artist_dir / "tracks.txt"
        with open(txt_file, "w", encoding="utf-8") as f:
            f.write("Taylor Swift - Cardigan\n")
            f.write("Taylor Swift - Willow\n")
            
        ok, reason = execute_sync_pipeline(
            title="Style",
            artist="Taylor Swift",
            album="1989",
            playlist=None,
            create_playlist=False
        )
        assert ok is True
        csv_path = artist_dir / "tracks.csv"
        assert csv_path.exists()
        with open(csv_path, "r", encoding="utf-8") as f:
            lines = f.read()
            assert "Cardigan" in lines
            assert "Willow" in lines
            assert "Style" in lines

def test_api_completions():
    handler = MagicMock()
    handler.path = "/api/completions"
    handler.command = "GET"

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    
    mock_cursor.fetchall.side_effect = [
        [{"name": "Lana Del Rey"}, {"name": "Taylor Swift"}],
        [{"name": "Chill Hits"}, {"name": "Sad Indie"}],
        [{"album": "Born To Die"}, {"album": "Evermore"}]
    ]

    with patch("music_manager.database.get_db_connection") as mock_get_db:
        mock_get_db.return_value.__enter__.return_value = mock_conn
        
        MobileHTTPHandler.do_GET(handler)
        
        handler.send_response.assert_called_with(200)
        handler.send_header.assert_called_with("Content-Type", "application/json; charset=utf-8")
        
        written_bytes = b"".join([call.args[0] for call in handler.wfile.write.call_args_list])
        response_data = json.loads(written_bytes.decode("utf-8"))
        
        assert response_data["ok"] is True
        assert response_data["artists"] == ["Lana Del Rey", "Taylor Swift"]
        assert response_data["playlists"] == ["Chill Hits", "Sad Indie"]
        assert response_data["albums"] == ["Born To Die", "Evermore"]

def test_execute_sync_pipeline_ignores_utility_csv_files(tmp_path):
    import os
    with patch("music_manager.mobile_server.MUSIC_DIR", str(tmp_path)), \
         patch("subprocess.run") as mock_run:
        
        mock_run.return_value = MagicMock(returncode=0)
        
        playlist_dir = tmp_path / "playlist" / "Chill Hits"
        playlist_dir.mkdir(parents=True)
        
        # Create a report CSV and a real custom tracklist CSV
        report_csv = playlist_dir / "Chill Hits.missing.csv"
        with open(report_csv, "w", encoding="utf-8") as f:
            f.write("query,title,status,reason,file_path\n")
            
        custom_csv = playlist_dir / "Spotdl - Custom Export.csv"
        with open(custom_csv, "w", encoding="utf-8") as f:
            f.write("Track Name,Artist Name(s),Album Name\n")
            
        ok, reason = execute_sync_pipeline(
            title="Video Games",
            artist="Lana Del Rey",
            album="Born to Die",
            playlist="Chill Hits",
            create_playlist=False
        )
        
        assert ok is True
        
        # Verify the track was appended to Custom CSV, not the report CSV
        with open(custom_csv, "r", encoding="utf-8") as f:
            custom_lines = f.read()
            assert "Video Games" in custom_lines
            
        with open(report_csv, "r", encoding="utf-8") as f:
            report_lines = f.read()
            assert "Video Games" not in report_lines

def test_execute_sync_pipeline_descriptive_outcomes(tmp_path):
    import os
    # Scenario 1: Skipped
    with patch("music_manager.mobile_server.MUSIC_DIR", str(tmp_path)), \
         patch("subprocess.run") as mock_run:
        
        mock_run.return_value = MagicMock(returncode=0, stdout="No pending tracks to download for collection 'Chill Hits'.")
        
        ok, reason = execute_sync_pipeline(
            title="Video Games",
            artist="Lana Del Rey",
            album="Born to Die",
            playlist="Chill Hits",
            create_playlist=True
        )
        assert ok is True
        assert reason == "Skipped (Already exists)"
        
    # Scenario 2: Reused from cache
    with patch("music_manager.mobile_server.MUSIC_DIR", str(tmp_path)), \
         patch("subprocess.run") as mock_run:
        
        mock_run.return_value = MagicMock(returncode=0, stdout="[1/1] Reused cached file: Lana Del Rey - Video Games")
        
        ok, reason = execute_sync_pipeline(
            title="Video Games",
            artist="Lana Del Rey",
            album="Born to Die",
            playlist="Chill Hits",
            create_playlist=True
        )
        assert ok is True
        assert reason == "Reused from cache"
        
    # Scenario 3: Newly downloaded
    with patch("music_manager.mobile_server.MUSIC_DIR", str(tmp_path)), \
         patch("subprocess.run") as mock_run:
        
        mock_run.return_value = MagicMock(returncode=0, stdout="[1/1] Finished download: Lana Del Rey - Video Games")
        
        ok, reason = execute_sync_pipeline(
            title="Video Games",
            artist="Lana Del Rey",
            album="Born to Die",
            playlist="Chill Hits",
            create_playlist=True
        )
        assert ok is True
        assert reason == "Downloaded successfully"






