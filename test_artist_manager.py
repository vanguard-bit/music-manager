import os
from artist_manager import load_spotify_credentials, sanitize_artist_name, validate_playlist_query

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
