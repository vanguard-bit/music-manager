import os
import re
import subprocess
import sys
import argparse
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


def run_spotdl_process(cmd):
    print(f"\n[Executing Command]: {' '.join(cmd)}\n")
    try:
        # Stream stdout and stderr to console in real-time
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1
        )
        for line in process.stdout:
            print(line, end="")
        
        process.wait()
        return process.returncode == 0
    except Exception as e:
        print(f"Error running spotdl process: {e}")
        return False


def run_cli_mode(args):
    artist_name = sanitize_artist_name(args.name)
    credentials = load_spotify_credentials()
    
    # Setup directories
    os.makedirs(f"songs/{artist_name}", exist_ok=True)
    
    # Normalize actions
    actions_queue = []
    if args.action == "search":
        actions_queue = ["search"]
    elif args.action == "download":
        actions_queue = ["download"]
    elif args.action == "sync":
        actions_queue = ["sync"]
    elif args.action == "search-download":
        actions_queue = ["search", "download"]
    elif args.action == "search-sync":
        actions_queue = ["search", "sync"]
    
    # Validate playlist query if search is in lifecycle
    query = None
    if "search" in actions_queue:
        if not args.query:
            print("Error: --query/spotify playlist URL is required for search operations.")
            sys.exit(1)
        query = validate_playlist_query(args.query)
        if not query:
            print(f"Error: Invalid Spotify playlist query: {args.query}")
            sys.exit(1)
            
    for action in actions_queue:
        cmd = build_spotdl_command(
            action=action,
            artist_name=artist_name,
            query=query,
            credentials=credentials,
            cookies_path=args.cookies
        )
        success = run_spotdl_process(cmd)
        if not success:
            print(f"\nAction '{action}' failed! Stopping execution.")
            sys.exit(1)
    print("\nAll actions completed successfully!")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Spotify Artist Discography Manager (Playlist-Sourced)")
    parser.add_argument("-n", "--name", help="Artist Name (for folder and file naming)")
    parser.add_argument("-q", "--query", help="Spotify Playlist URL or URI")
    parser.add_argument("-a", "--action", choices=["search", "download", "sync", "search-download", "search-sync"], help="Target action lifecycle")
    parser.add_argument("-o", "--output-dir", help="Override output directory path")
    parser.add_argument("-c", "--cookies", default="songs/ytcookies.txt", help="Path to cookies file")
    
    args = parser.parse_args()
    
    # If no arguments are passed, fallback to TUI (which is not yet implemented, or raise error)
    if len(sys.argv) == 1:
        # Fallback to interactive mode if available, otherwise show error
        try:
            from artist_manager import run_interactive_mode
            run_interactive_mode()
        except ImportError:
            parser.error("Artist Name (-n/--name) is required in CLI mode.")
    else:
        if not args.name:
            parser.error("Artist Name (-n/--name) is required in CLI mode.")
        run_cli_mode(args)


