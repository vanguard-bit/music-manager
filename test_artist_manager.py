import os
from artist_manager import load_spotify_credentials

def test_load_spotify_credentials(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("SPOTIFY_CLIENT_ID=test_id\nSPOTIFY_CLIENT_SECRET=test_secret\n")
    
    credentials = load_spotify_credentials(str(env_file))
    assert credentials["client_id"] == "test_id"
    assert credentials["client_secret"] == "test_secret"
