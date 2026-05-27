import os
from dotenv import load_dotenv

MUSIC_DIR = "/mnt/hdd/music"
DB_PATH = os.path.join(MUSIC_DIR, "music_manager.db")
COOKIES_PATH = "/mnt/hdd/songs/spotify-dl/songs/ytcookies.txt"

# Ensure base directories exist
os.makedirs(MUSIC_DIR, exist_ok=True)

def load_spotify_credentials(env_path=".env"):
    if os.path.exists(env_path):
        load_dotenv(env_path, override=True)
    return {
        "client_id": os.getenv("SPOTIFY_CLIENT_ID"),
        "client_secret": os.getenv("SPOTIFY_CLIENT_SECRET"),
    }
