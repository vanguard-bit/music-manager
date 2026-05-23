import os
from artist_manager import load_spotify_credentials, sanitize_artist_name, validate_playlist_query, build_spotdl_command

def test_load_spotify_credentials(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("SPOTIFY_CLIENT_ID=test_id\nSPOTIFY_CLIENT_SECRET=test_secret\n")
    
    credentials = load_spotify_credentials(str(env_file))
    assert credentials["client_id"] == "test_id"
    assert credentials["client_secret"] == "test_secret"

def test_sanitize_artist_name():
    assert sanitize_artist_name("Taylor Swift") == "Taylor Swift"
    assert sanitize_artist_name("AC/DC") == "AC_DC"
    assert sanitize_artist_name("Artist: A-B? C*") == "Artist_ A-B_ C_"

def test_validate_playlist_query():
    assert validate_playlist_query("https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O?si=123") == "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O"
    assert validate_playlist_query("spotify:playlist:37i9dQZF1DX5KpP2hz4w6O") == "spotify:playlist:37i9dQZF1DX5KpP2hz4w6O"
    assert validate_playlist_query("invalid-query") is None

def test_build_spotdl_command(tmp_path):
    credentials = {"client_id": "my_id", "client_secret": "my_secret"}
    cookies_file = tmp_path / "ytcookies.txt"
    cookies_file.write_text("# Netscape HTTP Cookie File")
    
    # Test search/save command
    cmd_search = build_spotdl_command(
        action="search",
        artist_name="Taylor Swift",
        query="https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O",
        credentials=credentials,
        cookies_path=str(cookies_file)
    )
    assert cmd_search[0] == "./env/bin/spotdl"
    assert "--save-file" in cmd_search
    assert "songs/Taylor Swift/Taylor Swift.spotdl" in cmd_search
    assert "--client-id" in cmd_search
    assert "my_id" in cmd_search
    assert cmd_search[-2] == "save"
    assert cmd_search[-1] == "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O"
    
    # Test download command
    cmd_download = build_spotdl_command(
        action="download",
        artist_name="Taylor Swift",
        query=None,
        credentials=credentials,
        cookies_path=str(cookies_file)
    )
    assert "--output" in cmd_download
    assert "songs/Taylor Swift/{title} - {artists} ({album}).{output-ext}" in cmd_download
    assert "--yt-dlp-args" in cmd_download
    assert f"--cookies {str(cookies_file)}" in cmd_download
    assert cmd_download[-2] == "download"
    assert cmd_download[-1] == "songs/Taylor Swift/Taylor Swift.spotdl"



from unittest.mock import MagicMock, patch, mock_open
from artist_manager import run_spotdl_process, run_cli_mode, run_interactive_mode

def test_run_spotdl_process_success():
    with patch("subprocess.Popen") as mock_popen:
        mock_proc = MagicMock()
        mock_proc.stdout = ["line 1\n", "line 2\n"]
        mock_proc.returncode = 0
        mock_popen.return_value = mock_proc
        
        success = run_spotdl_process(["some", "cmd"])
        assert success is True
        mock_popen.assert_called_once()

def test_run_spotdl_process_failure():
    with patch("subprocess.Popen") as mock_popen:
        mock_proc = MagicMock()
        mock_proc.stdout = ["error line\n"]
        mock_proc.returncode = 1
        mock_popen.return_value = mock_proc
        
        success = run_spotdl_process(["some", "cmd"])
        assert success is False

def test_run_cli_mode():
    args = MagicMock()
    args.name = "Test Artist"
    args.action = "search"
    args.query = "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O"
    args.cookies = "songs/ytcookies.txt"
    
    with patch("artist_manager.load_spotify_credentials") as mock_creds, \
         patch("artist_manager.build_spotdl_command") as mock_build, \
         patch("artist_manager.run_spotdl_process") as mock_run, \
         patch("os.makedirs") as mock_makedirs:
         
        mock_creds.return_value = {"client_id": "id", "client_secret": "secret"}
        mock_build.return_value = ["cmd"]
        mock_run.return_value = True
        
        run_cli_mode(args)
        
        mock_makedirs.assert_called_once_with("songs/Test Artist", exist_ok=True)
        mock_build.assert_called_once()
        mock_run.assert_called_once_with(["cmd"])


def test_run_interactive_mode():
    with patch("artist_manager.load_spotify_credentials") as mock_creds, \
         patch("artist_manager.Prompt.ask") as mock_prompt_ask, \
         patch("artist_manager.Confirm.ask") as mock_confirm_ask, \
         patch("artist_manager.build_spotdl_command") as mock_build, \
         patch("artist_manager.run_spotdl_process") as mock_run, \
         patch("os.makedirs") as mock_makedirs:
         
        mock_creds.return_value = {"client_id": "id", "client_secret": "secret"}
        
        # Side effect for Prompt.ask:
        # 1. Enter the Artist Name: "Taylor Swift"
        # 2. Select option: "1" (Search & Download)
        # 3. Enter Spotify Playlist URL/URI: "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O"
        # 4. Select audio format: "m4a"
        mock_prompt_ask.side_effect = ["Taylor Swift", "1", "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O", "m4a"]
        
        mock_build.return_value = ["cmd"]
        mock_run.return_value = True
        
        run_interactive_mode()
        
        mock_makedirs.assert_called_once_with("songs/Taylor Swift", exist_ok=True)
        assert mock_build.call_count == 2
        assert mock_run.call_count == 2


def test_run_interactive_mode_missing_credentials():
    with patch("artist_manager.load_spotify_credentials") as mock_creds, \
         patch("artist_manager.Prompt.ask") as mock_prompt_ask, \
         patch("artist_manager.Confirm.ask") as mock_confirm_ask, \
         patch("artist_manager.build_spotdl_command") as mock_build, \
         patch("artist_manager.run_spotdl_process") as mock_run, \
         patch("os.makedirs") as mock_makedirs, \
         patch("builtins.open", mock_open()) as mocked_file:
         
        mock_creds.return_value = {"client_id": None, "client_secret": None}
        mock_confirm_ask.return_value = True
        
        # Side effect for Prompt.ask:
        # 1. Enter Client ID: "new_id"
        # 2. Enter Client Secret: "new_secret"
        # 3. Enter the Artist Name: "Taylor Swift"
        # 4. Select option: "1" (Search & Download)
        # 5. Enter Spotify Playlist URL/URI: "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O"
        # 6. Select audio format: "m4a"
        mock_prompt_ask.side_effect = [
            "new_id",
            "new_secret",
            "Taylor Swift",
            "1",
            "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O",
            "m4a"
        ]
        
        mock_build.return_value = ["cmd"]
        mock_run.return_value = True
        
        run_interactive_mode()
        
        # Verify it tries to save credentials to .env
        mocked_file.assert_called_once_with(".env", "a")
        mocked_file().write.assert_any_call("\nSPOTIFY_CLIENT_ID=new_id\nSPOTIFY_CLIENT_SECRET=new_secret\n")


def test_extract_tracks_from_csv(tmp_path):
    from artist_manager import extract_tracks_from_csv
    
    # 1. Create a dummy Exportify CSV
    csv_file = tmp_path / "playlist.csv"
    csv_file.write_text(
        '"Track URI","Track Name","Artist URI(s)","Artist Name(s)","Album URI","Album Name"\n'
        '"spotify:track:4k9H","Born To Die","spotify:art:00F","Lana Del Rey","spotify:alb:0D","Born To Die"\n'
        '"spotify:track:3PvL","Video Games","spotify:art:00F","Lana Del Rey","spotify:alb:0D","Born To Die"\n'
    )
    
    tracks = extract_tracks_from_csv(str(csv_file))
    assert len(tracks) == 2
    assert tracks[0] == "Lana Del Rey - Born To Die"
    assert tracks[1] == "Lana Del Rey - Video Games"





