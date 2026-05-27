import os
import re
import subprocess
import sys
import argparse
import csv
import glob
import threading
import urllib.request
import urllib.parse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt, Confirm

from metadata_embedder import (
    cleanup_artist_dir,
    embed_m4a_metadata,
    parse_track_query,
    sanitize_filename,
    search_itunes,
)

console = Console()
print_lock = threading.Lock()

def safe_print(message):
    with print_lock:
        console.print(message)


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


def download_single_track(track, artist_dir, cookies_path, cookies_from_browser, audio_format, index, total):
    safe_print(f"[{index}/{total}] Starting search & download: {track}")
    artist, title = parse_track_query(track)
    output_stem = sanitize_filename(title or track)
    expected_path = os.path.join(artist_dir, f"{output_stem}.{audio_format}")

    # 1. Check if the canonical embedded file already exists
    if audio_format == "m4a":
        try:
            match = search_itunes(artist, title)
            if match:
                canonical_name = sanitize_filename(match["trackName"])
                canonical_path = os.path.join(artist_dir, f"{canonical_name}.{audio_format}")
                if os.path.exists(canonical_path) and os.path.getsize(canonical_path) > 0:
                    safe_print(f"[{index}/{total}] [bold yellow]Skipping download (already fully embedded):[/bold yellow] {track}")
                    return True, canonical_path, True
        except Exception:
            pass

    # 2. Check if the original expected file already exists on disk
    if os.path.exists(expected_path) and os.path.getsize(expected_path) > 0:
        safe_print(f"[{index}/{total}] [bold yellow]Skipping download (file already exists):[/bold yellow] {track}")
        return True, expected_path, False

    cmd = [
        "./env/bin/yt-dlp",
        "--js-runtimes",
        "node",
        "--remote-components",
        "ejs:github",
        "--extract-audio",
        "--audio-format",
        audio_format,
        "--no-embed-thumbnail",
        "--no-embed-metadata",
        "--no-write-thumbnail",
        "--force-overwrites",
        "--output",
        f"{artist_dir}/{output_stem}.%(ext)s",
        f"ytsearch1:{track}",
    ]

    if cookies_from_browser:
        cmd.extend(["--cookies-from-browser", cookies_from_browser])
    elif cookies_path and os.path.exists(cookies_path):
        cmd.extend(["--cookies", cookies_path])

    try:
        process = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if process.returncode == 0 and os.path.exists(expected_path):
            safe_print(f"[{index}/{total}] [bold green]Successfully downloaded:[/bold green] {track}")
            return True, expected_path, False

        err_msg = process.stderr or process.stdout or ""
        last_lines = "\n".join(
            [line.strip() for line in err_msg.strip().split("\n") if line.strip()][-3:]
        )
        safe_print(f"[{index}/{total}] [bold red]Failed to download '{track}':[/bold red]\n{last_lines}")
        return False, None, False
    except Exception as e:
        safe_print(f"[{index}/{total}] [bold red]Error downloading '{track}':[/bold red] {e}")
        return False, None, False


def embed_downloaded_track(track, audio_path, index, total, audio_format):
    if audio_format != "m4a":
        safe_print(
            f"[{index}/{total}] [yellow]Skipping metadata embed for non-m4a file:[/yellow] {track}"
        )
        return False

    artist, title = parse_track_query(track)
    safe_print(f"[{index}/{total}] Embedding metadata: {track}")
    try:
        success, final_path = embed_m4a_metadata(audio_path, artist, title)
        if success:
            safe_print(
                f"[{index}/{total}] [bold green]Metadata embedded:[/bold green] {os.path.basename(final_path)}"
            )
            return True
        safe_print(f"[{index}/{total}] [yellow]Metadata embed skipped (no match):[/yellow] {track}")
        return False
    except Exception as e:
        safe_print(f"[{index}/{total}] [bold red]Metadata embed failed for '{track}':[/bold red] {e}")
        return False


def download_lyrics_for_all_m4a(artist_name):
    artist_dir = f"songs/{artist_name}"
    if not os.path.exists(artist_dir):
        safe_print(f"[bold red]Error: Artist directory not found at '{artist_dir}'[/bold red]")
        return
        
    m4a_files = glob.glob(f"{artist_dir}/*.m4a")
    if not m4a_files:
        safe_print(f"[bold yellow]No .m4a audio files found inside '{artist_dir}' to fetch lyrics for.[/bold yellow]")
        return
        
    safe_print(f"\nScanning [bold cyan]{len(m4a_files)}[/bold cyan] audio files for synced lyrics from LRCLIB...")
    
    lyrics_count = 0
    for m4a_path in m4a_files:
        base_name = os.path.splitext(os.path.basename(m4a_path))[0]
        lrc_path = os.path.join(artist_dir, f"{base_name}.lrc")
        
        # Skip if LRC file already exists
        if os.path.exists(lrc_path):
            continue
            
        # Clean search query (remove YouTube noise)
        query = base_name
        query = re.sub(r'\s*[\(\[][^)]*official[^)]*[\)\]]', '', query, flags=re.IGNORECASE)
        query = re.sub(r'\s*[\(\[][^)]*video[^)]*[\)\]]', '', query, flags=re.IGNORECASE)
        query = re.sub(r'\s*[\(\[][^)]*lyrics[^)]*[\)\]]', '', query, flags=re.IGNORECASE)
        query = re.sub(r'\s*[\(\[][^)]*audio[^)]*[\)\]]', '', query, flags=re.IGNORECASE)
        query = re.sub(r'\s*[\(\[][^)]*hq[^)]*[\)\]]', '', query, flags=re.IGNORECASE)
        query = query.strip()
        
        safe_print(f"Searching synced lyrics for: [dim]{query}[/dim]")
        url = "https://lrclib.net/api/search?" + urllib.parse.urlencode({"q": query})
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                results = json.loads(r.read().decode("utf-8"))
                if results and isinstance(results, list):
                    # Find the first result that has synced lyrics
                    for res in results:
                       synced = res.get("syncedLyrics")
                       if synced:
                           with open(lrc_path, "w", encoding="utf-8") as lf:
                               lf.write(synced)
                           safe_print(f"  [bold green]✓ Synced lyrics saved:[/bold green] {base_name}.lrc")
                           lyrics_count += 1
                           break
        except Exception as e:
            # Silent skip on network/API errors
            pass
            
    safe_print(f"Synced lyrics update finished! Saved [green]{lyrics_count}[/green] new LRC files.")


def run_yt_download(artist_name, cookies_path=None, cookies_from_browser=None, audio_format="m4a", threads=3):
    artist_dir = f"songs/{artist_name}"
    
    if cookies_from_browser:
        safe_print(f"Extracting cookies directly from browser: [bold cyan]{cookies_from_browser}[/bold cyan]")
    elif cookies_path and os.path.exists(cookies_path):
        safe_print(f"Using cookies file: [bold cyan]{cookies_path}[/bold cyan]")
    else:
        safe_print(f"[bold yellow]Warning: Cookies file or browser source not specified. Downloads may fail for age-restricted or authenticated tracks.[/bold yellow]")
        
    # 1. Search for any CSV files first (e.g. Exportify exports)
    csv_files = glob.glob(f"{artist_dir}/*.csv")
    tracks = []
    source_file = None
    
    if csv_files:
        source_file = csv_files[0]
        safe_print(f"\n[bold green]Found CSV tracklist file:[/bold green] {source_file}")
        tracks = extract_tracks_from_csv(source_file)
    else:
        # Fallback to txt file
        tracks_file = f"{artist_dir}/tracks.txt"
        if os.path.exists(tracks_file):
            source_file = tracks_file
            safe_print(f"\n[bold green]Found text tracklist file:[/bold green] {source_file}")
            try:
                with open(tracks_file, "r", encoding="utf-8") as f:
                    tracks = [line.strip() for line in f if line.strip()]
            except Exception as e:
                safe_print(f"[red]Error reading tracks file: {e}[/red]")
                return False
                
    if not source_file:
        safe_print(f"\n[red]Error: No tracklist file found in: {artist_dir}[/red]")
        safe_print("\n--- To download without a Spotify Premium Account ---")
        safe_print("1. Go to a free online playlist exporter (like Exportify, Soundiiz, or TunemyMusic).")
        safe_print("2. Export your Spotify playlist as a CSV or Text tracklist file.")
        safe_print(f"3. Place that file inside your artist folder: '{artist_dir}/'")
        safe_print("4. Re-run this tool and choose Option 6 or the 'yt-download' action!\n")
        return False
        
    if not tracks:
        safe_print(f"[red]Error: No tracks could be extracted from {source_file}.[/red]")
        return False

    # Deduplicate tracks preserving order
    seen = set()
    deduped_tracks = []
    for track in tracks:
        if track not in seen:
            seen.add(track)
            deduped_tracks.append(track)
    tracks = deduped_tracks
        
    safe_print(f"\nSuccessfully parsed {len(tracks)} tracks from {os.path.basename(source_file)}.")
    safe_print(
        f"Starting concurrent downloads via yt-dlp using [bold cyan]{threads}[/bold cyan] threads "
        f"with metadata sidecar...\n"
    )

    success_count = 0
    failure_count = 0
    embed_success_count = 0
    embed_failure_count = 0
    track_indexes = {track: index + 1 for index, track in enumerate(tracks)}

    with ThreadPoolExecutor(max_workers=threads) as download_executor, ThreadPoolExecutor(
        max_workers=threads
    ) as embed_executor:
        download_futures = {
            download_executor.submit(
                download_single_track,
                track,
                artist_dir,
                cookies_path,
                cookies_from_browser,
                audio_format,
                track_indexes[track],
                len(tracks),
            ): track
            for track in tracks
        }
        embed_futures = []

        for future in as_completed(download_futures):
            track = download_futures[future]
            index = track_indexes[track]
            try:
                res = future.result()
                success = res[0]
                audio_path = res[1]
                skipped_embedding = res[2] if len(res) > 2 else False

                if success and audio_path:
                    success_count += 1
                    if not skipped_embedding:
                        embed_futures.append(
                            embed_executor.submit(
                                embed_downloaded_track,
                                track,
                                audio_path,
                                index,
                                len(tracks),
                                audio_format,
                            )
                        )
                    else:
                        embed_success_count += 1
                else:
                    failure_count += 1
            except Exception as exc:
                safe_print(f"[bold red]Exception occurred while downloading '{track}':[/bold red] {exc}")
                failure_count += 1

        for future in as_completed(embed_futures):
            try:
                if future.result():
                    embed_success_count += 1
                else:
                    embed_failure_count += 1
            except Exception as exc:
                safe_print(f"[bold red]Exception occurred during metadata embed:[/bold red] {exc}")
                embed_failure_count += 1

    cleanup_artist_dir(artist_dir, audio_format)

    safe_print(f"\n[bold green]All direct downloads finished![/bold green]")
    safe_print(f"Successfully downloaded: [green]{success_count}[/green]")
    if failure_count > 0:
        safe_print(f"Failed to download: [red]{failure_count}[/red]")
    safe_print(f"Metadata embedded: [green]{embed_success_count}[/green]")
    if embed_failure_count > 0:
        safe_print(f"Metadata embed skipped/failed: [yellow]{embed_failure_count}[/yellow]")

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
            success = run_yt_download(artist_name, args.cookies, args.cookies_from_browser, args.format, args.threads)
            if not success:
                sys.exit(1)
        elif action == "lyrics":
            download_lyrics_for_all_m4a(artist_name)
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
    console.print("6. [bold]Download from Text File (yt-dlp)[/bold] (No Spotify Premium required! Embeds metadata + lyrics sidecar)")
    console.print("7. [bold]Fetch Synced Lyrics (.lrc)[/bold] (Fetches high-quality synced lyrics from LRCLIB)")
    
    choice = Prompt.ask("Select option", choices=["1", "2", "3", "4", "5", "6", "7"], default="1")
    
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
    elif choice == "7":
        actions_queue = ["lyrics"]
        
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
    
    # Prompt for browser cookies if choice is yt-download
    cookies_from_browser = None
    if choice == "6" or "yt-download" in actions_queue:
        if Confirm.ask("Would you like to import cookies directly from your browser to bypass age restrictions?"):
            cookies_from_browser = Prompt.ask(
                "Select browser", 
                choices=["chrome", "firefox", "brave", "opera", "safari", "edge"], 
                default="chrome"
            )
            
    # Prompt for threads count if choice is yt-download
    threads = 3
    if choice == "6" or "yt-download" in actions_queue:
        threads_raw = Prompt.ask("Enter number of concurrent download threads", default="3")
        try:
            threads = int(threads_raw)
        except ValueError:
            threads = 3
            
    # Execute Action Queue
    for action in actions_queue:
        if action == "yt-download":
            success = run_yt_download(artist_name, cookies_path, cookies_from_browser, audio_format, threads)
            if not success:
                console.print(Panel("[red]Error: Direct download fallback failed![/red]", border_style="red"))
                sys.exit(1)
        elif action == "lyrics":
            download_lyrics_for_all_m4a(artist_name)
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
    parser.add_argument("-a", "--action", choices=["search", "download", "sync", "search-download", "search-sync", "yt-download", "lyrics"], help="Target action lifecycle")
    parser.add_argument("-f", "--format", choices=["m4a", "mp3", "flac", "wav"], default="m4a", help="Audio download format (m4a, mp3, flac, wav)")
    parser.add_argument("-t", "--threads", type=int, default=3, help="Number of concurrent download threads for yt-download (default: 3)")
    parser.add_argument("-b", "--cookies-from-browser", help="Extract cookies from browser (chrome, firefox, brave, opera, safari, edge, etc.)")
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


