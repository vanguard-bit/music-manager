import os
from dotenv import load_dotenv

def load_spotify_credentials(env_path=".env"):
    if os.path.exists(env_path):
        load_dotenv(env_path, override=True)
    return {
        "client_id": os.getenv("SPOTIFY_CLIENT_ID"),
        "client_secret": os.getenv("SPOTIFY_CLIENT_SECRET"),
    }
