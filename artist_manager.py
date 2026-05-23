import os
import re
import subprocess
import sys
import argparse
import csv
import glob
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt, Confirm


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

def build_spotdl_command(action, artist_name, query, credentials, cookies_path=None, audio_format="m4a"):
    # Path to spotdl binary in venv
    spotdl_bin = "./env/bin/spotdl"
    
    # Build output filepath
    artist_dir = f"songs/{artist_name}"
    sync_file = f"{artist_dir}/{artist_name}.spotdl"
    
    cmd = [spotdl_bin]
    
    # 1. Add options (must come BEFORE the subcommand)
    if action == "search":
        cmd.extend(["--save-file", sync_file])
        
    # Inject target audio format
    cmd.extend(["--format", audio_format])
    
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
        
    # 2. Add the subcommand and query at the very end
    if action == "search":
        cmd.extend(["save", query])
    elif action == "download":
        cmd.extend(["download", sync_file])
    elif action == "sync":
        cmd.extend(["sync", sync_file])
        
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


def extract_tracks_from_csv(csv_path):
    tracks = []
    try:
        with open(csv_path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            headers = reader.fieldnames
            if not headers:
                return []
                
            # Find closest matching keys for Track Name and Artist Name
            track_key = None
            artist_key = None
            
            for h in headers:
                h_lower = h.lower()
                if "track name" in h_lower or h_lower == "title" or h_lower == "track":
                    track_key = h
                elif "artist name" in h_lower or h_lower == "artist" or "artist(s)" in h_lower:
                    artist_key = h
            
            if track_key and artist_key:
                for row in reader:
                    track_name = row.get(track_key)
                    artist_name = row.get(artist_key)
                    if track_name and artist_name:
                        # Clean double quotes or spaces
                        track_name = track_name.strip()
                        artist_name = artist_name.strip()
                        tracks.append(f"{artist_name} - {track_name}")
            else:
                # Fallback to positional parsing if headers do not match
                # Column 1 (index 1) is usually Track Name, Column 3 (index 3) is Artist Name in Exportify
                f.seek(0)
                next(f) # Skip header
                fallback_reader = csv.reader(f)
                for row in fallback_reader:
                    if len(row) > 3:
                        tracks.append(f"{row[3].strip()} - {row[1].strip()}")
    except Exception as e:
        print(f"Error parsing CSV file {csv_path}: {e}")
    return tracks


def run_yt_download(artist_name, cookies_path=None, audio_format="m4a"):
    artist_dir = f"songs/{artist_name}"
    
    # 1. Search for any CSV files first (e.g. Exportify exports)
    csv_files = glob.glob(f"{artist_dir}/*.csv")
    tracks = []
    source_file = None
    
    if csv_files:
        source_file = csv_files[0]
        print(f"\n[bold green]Found CSV tracklist file:[/bold green] {source_file}")
        tracks = extract_tracks_from_csv(source_file)
    else:
        # Fallback to txt file
        tracks_file = f"{artist_dir}/tracks.txt"
        if os.path.exists(tracks_file):
            source_file = tracks_file
            print(f"\n[bold green]Found text tracklist file:[/bold green] {source_file}")
            try:
                with open(tracks_file, "r", encoding="utf-8") as f:
                    tracks = [line.strip() for line in f if line.strip()]
            except Exception as e:
                print(f"Error reading tracks file: {e}")
                return False
                
    if not source_file:
        print(f"\nError: No tracklist file found in: {artist_dir}")
        print("\n--- To download without a Spotify Premium Account ---")
        print("1. Go to a free online playlist exporter (like Exportify, Soundiiz, or TunemyMusic).")
        print("2. Export your Spotify playlist as a CSV or Text tracklist file.")
        print(f"3. Place that file inside your artist folder: '{artist_dir}/'")
        print("4. Re-run this tool and choose Option 6 or the 'yt-download' action!\n")
        return False
        
    if not tracks:
        print(f"Error: No tracks could be extracted from {source_file}.")
        return False
        
    print(f"\nSuccessfully parsed {len(tracks)} tracks from {os.path.basename(source_file)}. Starting download via yt-dlp...\n")
    
    for i, track in enumerate(tracks):
        print(f"\n[{i+1}/{len(tracks)}] Searching & Downloading: {track}")
        cmd = [
            "./env/bin/yt-dlp",
            "--js-runtimes",
            "node",
            "--remote-components",
            "ejs:github",
            "--extract-audio",
            "--audio-format",
            audio_format,
            "--output",
            f"{artist_dir}/%(title)s.%(ext)s",
            f"ytsearch1:{track}"
        ]
        
        if cookies_path and os.path.exists(cookies_path):
            cmd.extend(["--cookies", cookies_path])
            
        try:
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1
            )
            for line in process.stdout:
                line_str = line.strip()
                if "[download]" in line_str or "[ExtractAudio]" in line_str:
                    print("  " + line_str)
            process.wait()
            if process.returncode != 0:
                print(f"  Warning: Failed to download '{track}' (exit code {process.returncode})")
        except Exception as e:
            print(f"  Error downloading '{track}': {e}")
            
    print("\nAll direct downloads finished!")
    return True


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
    elif args.action == "yt-download":
        actions_queue = ["yt-download"]
    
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
        if action == "yt-download":
            success = run_yt_download(artist_name, args.cookies, args.format)
            if not success:
                sys.exit(1)
        else:
            cmd = build_spotdl_command(
                action=action,
                artist_name=artist_name,
                query=query,
                credentials=credentials,
                cookies_path=args.cookies,
                audio_format=args.format
            )
            success = run_spotdl_process(cmd)
            if not success:
                if action == "search":
                    print("\n[bold yellow]Spotify API Premium Restriction Detected![/bold yellow]")
                    print("Spotify now requires App owners to have an active Premium Subscription.")
                    print("To bypass this block completely and download for free:")
                    print("1. Export your playlist tracks to a text list.")
                    print(f"2. Save the track list as: songs/{artist_name}/tracks.txt")
                    print(f"3. Run this command to download directly from YouTube:\n")
                    print(f"   python artist_manager.py -n \"{artist_name}\" -a yt-download\n")
                print(f"\nAction '{action}' failed! Stopping execution.")
                sys.exit(1)
    print("\nAll actions completed successfully!")


console = Console()


def run_interactive_mode():
    console.print(Panel.fit(
        "[bold green]Spotify Artist Discography Manager[/bold green]\n"
        "Powered by spotdl 4.4.0 and uv",
        border_style="green"
    ))
    
    # 1. Credentials Prompt if missing
    credentials = load_spotify_credentials()
    if not credentials.get("client_id") or not credentials.get("client_secret"):
        console.print("[yellow]Warning: Spotify API Client credentials not configured in `.env`![/yellow]")
        if Confirm.ask("Would you like to configure your Spotify credentials now to avoid rate limits?"):
            client_id = Prompt.ask("Enter your Spotify Client ID")
            client_secret = Prompt.ask("Enter your Spotify Client Secret")
            # Save to .env
            with open(".env", "a") as f:
                f.write(f"\nSPOTIFY_CLIENT_ID={client_id}\nSPOTIFY_CLIENT_SECRET={client_secret}\n")
            credentials = {"client_id": client_id, "client_secret": client_secret}
            console.print("[green]Saved credentials to .env file.[/green]\n")
    
    # 2. Prompts
    artist_raw = Prompt.ask("Enter the Artist Name")
    artist_name = sanitize_artist_name(artist_raw)
    
    # Ensure artist directory exists
    os.makedirs(f"songs/{artist_name}", exist_ok=True)
    
    console.print("\n[bold cyan]Select Action Lifecycle:[/bold cyan]")
    console.print("1. [bold]Search & Download[/bold] (Fetch tracklist, then download all songs)")
    console.print("2. [bold]Search & Sync[/bold] (Fetch tracklist, then sync folder - deletes old, downloads new)")
    console.print("3. [bold]Search Only[/bold] (Fetch tracklist & save list file; do not download)")
    console.print("4. [bold]Download Only[/bold] (Download tracks from existing saved list file)")
    console.print("5. [bold]Sync Only[/bold] (Sync folder from existing saved list file)")
    console.print("6. [bold]Download from Text File (yt-dlp)[/bold] (No Spotify Premium required!)")
    
    choice = Prompt.ask("Select option", choices=["1", "2", "3", "4", "5", "6"], default="1")
    
    # Determine action chain
    actions_queue = []
    if choice == "1":
        actions_queue = ["search", "download"]
    elif choice == "2":
        actions_queue = ["search", "sync"]
    elif choice == "3":
        actions_queue = ["search"]
    elif choice == "4":
        actions_queue = ["download"]
    elif choice == "5":
        actions_queue = ["sync"]
    elif choice == "6":
        actions_queue = ["yt-download"]
        
    query = None
    if "search" in actions_queue:
        playlist_raw = Prompt.ask("Enter Spotify Playlist URL/URI")
        query = validate_playlist_query(playlist_raw)
        while not query:
            console.print("[red]Invalid Spotify Playlist URL/URI format. Try again.[/red]")
            playlist_raw = Prompt.ask("Enter Spotify Playlist URL/URI")
            query = validate_playlist_query(playlist_raw)
            
    # Path to cookies
    cookies_path = "songs/ytcookies.txt" if os.path.exists("songs/ytcookies.txt") else None
    
    # Prompt for audio format
    console.print("\n[bold cyan]Select Audio Format:[/bold cyan] (Direct m4a is faster and lossless for YouTube)")
    audio_format = Prompt.ask("Select format", choices=["m4a", "mp3", "flac", "wav"], default="m4a")
    
    # Execute Action Queue
    for action in actions_queue:
        if action == "yt-download":
            success = run_yt_download(artist_name, cookies_path, audio_format)
            if not success:
                console.print(Panel(f"[red]Error: Direct download fallback failed![/red]", border_style="red"))
                sys.exit(1)
        else:
            console.print(Panel(f"Starting Lifecycle Action: [bold cyan]{action}[/bold cyan]...", border_style="cyan"))
            cmd = build_spotdl_command(
                action=action,
                artist_name=artist_name,
                query=query,
                credentials=credentials,
                cookies_path=cookies_path,
                audio_format=audio_format
            )
            success = run_spotdl_process(cmd)
            if not success:
                if action == "search":
                    console.print("\n[bold yellow]Spotify API Premium Restriction Detected![/bold yellow]")
                    console.print("Spotify now requires App owners to have an active Premium Subscription.")
                    console.print("To bypass this block completely and download for free:")
                    console.print("1. Export your playlist tracks to a text list (e.g. using Soundiiz or Exportify).")
                    console.print(f"2. Save the track list as a text file at: [bold]songs/{artist_name}/tracks.txt[/bold]")
                    console.print(f"3. Run this tool again and choose [bold]Option 6[/bold] to download via YouTube!\n")
                console.print(Panel(f"[red]Error: Action '{action}' failed! Stopping pipeline.[/red]", border_style="red"))
                sys.exit(1)
            
    console.print(Panel("[bold green]Success: All tasks completed successfully![/bold green]", border_style="green"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Spotify Artist Discography Manager (Playlist-Sourced)")
    parser.add_argument("-n", "--name", help="Artist Name (for folder and file naming)")
    parser.add_argument("-q", "--query", help="Spotify Playlist URL or URI")
    parser.add_argument("-a", "--action", choices=["search", "download", "sync", "search-download", "search-sync", "yt-download"], help="Target action lifecycle")
    parser.add_argument("-f", "--format", choices=["m4a", "mp3", "flac", "wav"], default="m4a", help="Audio download format (m4a, mp3, flac, wav)")
    parser.add_argument("-o", "--output-dir", help="Override output directory path")
    parser.add_argument("-c", "--cookies", default="songs/ytcookies.txt", help="Path to cookies file")
    
    args = parser.parse_args()
    
    # If no arguments are passed, fallback to TUI
    if len(sys.argv) == 1:
        run_interactive_mode()
    else:
        if not args.name:
            parser.error("Artist Name (-n/--name) is required in CLI mode.")
        run_cli_mode(args)


