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

def build_spotdl_command(action, artist_name, query, credentials, cookies_path=None):
    # Path to spotdl binary in venv
    spotdl_bin = "./env/bin/spotdl"
    
    # Build output filepath
    artist_dir = f"songs/{artist_name}"
    sync_file = f"{artist_dir}/{artist_name}.spotdl"
    
    cmd = [spotdl_bin]
    
    if action == "search":
        cmd.extend(["save", "--save-file", sync_file, query])
    elif action == "download":
        cmd.extend(["download", sync_file])
    elif action == "sync":
        cmd.extend(["sync", sync_file])
    
    # Inject custom Spotify API Client Credentials
    if credentials.get("client_id") and credentials.get("client_secret"):
        cmd.extend(["--client-id", credentials["client_id"], "--client-secret", credentials["client_secret"]])
    
    # Inject output template if downloading or syncing
    if action in ["download", "sync"]:
        # Keep files directly inside the artist's custom directory
        output_template = f"{artist_dir}/{{title}} - {{artists}} ({{album}}).{{output-ext}}"
        cmd.extend(["--output", output_template])
    
    # Inject ytcookies if path exists
    if cookies_path and os.path.exists(cookies_path):
        cmd.extend(["--yt-dlp-args", f"--cookies {cookies_path}"])
        
    return cmd

