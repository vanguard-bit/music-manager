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
    assert cmd_search[1] == "save"
    assert "--save-file" in cmd_search
    assert "songs/Taylor Swift/Taylor Swift.spotdl" in cmd_search
    assert "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O" in cmd_search
    assert "--client-id" in cmd_search
    assert "my_id" in cmd_search
    
    # Test download command
    cmd_download = build_spotdl_command(
        action="download",
        artist_name="Taylor Swift",
        query=None,
        credentials=credentials,
        cookies_path=str(cookies_file)
    )
    assert cmd_download[1] == "download"
    assert "songs/Taylor Swift/Taylor Swift.spotdl" in cmd_download
    assert "--yt-dlp-args" in cmd_download
    assert f"--cookies {str(cookies_file)}" in cmd_download

