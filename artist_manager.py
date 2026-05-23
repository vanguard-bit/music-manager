import os
import re
from dotenv import load_dotenv

def load_spotify_credentials(env_path=".env"):
    if os.path.exists(env_path):
        load_dotenv(env_path, override=True)
    return {
        "client_id": os.getenv("SPOTIFY_CLIENT_ID"),
        "client_secret": os.getenv("SPOTIFY_CLIENT_SECRET"),
    }

def sanitize_artist_name(name):
    # Keep alphanumeric, spaces, hyphens, and underscores; replace others with underscore
    sanitized = re.sub(r'[^\w\s\-]', '_', name)
    return sanitized.strip()

def validate_playlist_query(query):
    # Strip query parameters from URL
    if "spotify.com/playlist/" in query:
        clean_url = query.split('?')[0]
        return clean_url
    elif query.startswith("spotify:playlist:"):
        return query
    return None
