import os
from dotenv import load_dotenv

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MUSIC_DIR = os.getenv("MUSIC_DIR", "/mnt/hdd/music")
DB_PATH = os.getenv("DB_PATH", os.path.join(MUSIC_DIR, "music_manager.db"))
COOKIES_PATH = os.getenv("COOKIES_PATH", os.path.join(PROJECT_ROOT, "songs", "ytcookies.txt"))

def setup_directories():
    os.makedirs(MUSIC_DIR, exist_ok=True)
    os.makedirs(os.path.dirname(COOKIES_PATH), exist_ok=True)

def load_spotify_credentials(env_path=".env"):
    """Load SPOTIFY_CLIENT_ID/SECRET from .env. Reserved for future API use; pull-playlist uses browser session only."""
    if os.path.exists(env_path):
        load_dotenv(env_path, override=True)
    return {
        "client_id": os.getenv("SPOTIFY_CLIENT_ID"),
        "client_secret": os.getenv("SPOTIFY_CLIENT_SECRET"),
    }

