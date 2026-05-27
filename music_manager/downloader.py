import os
import subprocess
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from rich.console import Console

from music_manager.config import PROJECT_ROOT, COOKIES_PATH, MUSIC_DIR
from music_manager.metadata import (
    search_itunes,
    sanitize_filename,
    parse_track_query,
    cleanup_artist_dir,
    embed_m4a_metadata,
)

console = Console()
print_lock = threading.Lock()


def safe_print(*args, **kwargs):
    """Prints messages to the console in a thread-safe manner."""
    with print_lock:
        console.print(*args, **kwargs)


def download_single_track(track_query, artist_dir, cookies_from_browser=None, audio_format="m4a", index=1, total=1):
    """
    Downloads a single track using yt-dlp.
    Checks the SQLite database and filesystem first to skip already downloaded or canonical files.
    
    Returns:
        (success, file_path, skipped)
    """
    safe_print(f"[{index}/{total}] Starting search & download: {track_query}")
    
    # 1. Check SQLite database first
    try:
        from music_manager.database import get_db_connection
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT status, file_path FROM tracks WHERE query = ?", (track_query,))
            row = cursor.fetchone()
            if row and row["status"] == "completed" and row["file_path"] and os.path.exists(row["file_path"]):
                safe_print(f"[{index}/{total}] [bold yellow]Skipping download (database shows completed):[/bold yellow] {track_query}")
                return True, row["file_path"], True
    except Exception:
        # Ignore DB error in download_single_track and proceed to filesystem checks
        pass

    artist, title = parse_track_query(track_query)
    output_stem = sanitize_filename(title or track_query)
    expected_path = os.path.join(artist_dir, f"{output_stem}.{audio_format}")

    # 2. Check if the canonical embedded file already exists on the filesystem
    if audio_format == "m4a":
        try:
            match = search_itunes(artist, title)
            if match:
                canonical_name = sanitize_filename(match["trackName"])
                canonical_path = os.path.join(artist_dir, f"{canonical_name}.{audio_format}")
                if os.path.exists(canonical_path) and os.path.getsize(canonical_path) > 0:
                    safe_print(f"[{index}/{total}] [bold yellow]Skipping download (already fully embedded):[/bold yellow] {track_query}")
                    return True, canonical_path, True
        except Exception:
            pass

    # 3. Check if the original expected file already exists on the filesystem
    if os.path.exists(expected_path) and os.path.getsize(expected_path) > 0:
        safe_print(f"[{index}/{total}] [bold yellow]Skipping download (file already exists):[/bold yellow] {track_query}")
        return True, expected_path, False

    ytdlp_bin = os.path.join(PROJECT_ROOT, "env", "bin", "yt-dlp")
    if not os.path.exists(ytdlp_bin):
        ytdlp_bin = shutil.which("yt-dlp") or "yt-dlp"

    # 4. Trigger yt-dlp to download the track
    cmd = [
        ytdlp_bin,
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
        f"ytsearch1:{track_query}",
    ]

    # Add cookies if available
    if cookies_from_browser:
        cmd.extend(["--cookies-from-browser", cookies_from_browser])
    elif COOKIES_PATH and os.path.exists(COOKIES_PATH):
        cmd.extend(["--cookies", COOKIES_PATH])

    try:
        process = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if process.returncode == 0 and os.path.exists(expected_path):
            safe_print(f"[{index}/{total}] [bold green]Successfully downloaded:[/bold green] {track_query}")
            return True, expected_path, False

        err_msg = process.stderr or process.stdout or ""
        last_lines = "\n".join(
            [line.strip() for line in err_msg.strip().split("\n") if line.strip()][-3:]
        )
        safe_print(f"[{index}/{total}] [bold red]Failed to download '{track_query}':[/bold red]\n{last_lines}")
        return False, None, False
    except Exception as e:
        safe_print(f"[{index}/{total}] [bold red]Error downloading '{track_query}':[/bold red] {e}")
        return False, None, False


def embed_track_task(track_id, audio_path, artist, title):
    """Embedded task runner for embedding metadata in a track."""
    try:
        success, final_path = embed_m4a_metadata(audio_path, artist, title)
        if success:
            from music_manager.database import get_db_connection
            with get_db_connection() as conn:
                with conn:
                    conn.execute(
                        "UPDATE tracks SET status = 'completed', file_path = ?, failure_reason = NULL, last_attempt = CURRENT_TIMESTAMP WHERE id = ?",
                        (final_path, track_id)
                    )
            return True, final_path
        else:
            raise Exception("Failed to embed metadata (no iTunes match found or mutagen error)")
    except Exception as e:
        from music_manager.database import get_db_connection
        with get_db_connection() as conn:
            with conn:
                conn.execute(
                    "UPDATE tracks SET status = 'failed', failure_reason = ?, last_attempt = CURRENT_TIMESTAMP WHERE id = ?",
                    (str(e), track_id)
                )
        raise e


def run_yt_download(artist_name, cookies_from_browser=None, audio_format="m4a", threads=3):
    """
    Executes the concurrent download queue process for an artist.
    
    1. Bootstraps the artist tracks into the SQLite database first.
    2. Resolves the artist_id from the database.
    3. Queries the SQLite database for all tracks with status != 'completed'.
    4. Runs concurrent downloads using a ThreadPoolExecutor (max workers = threads) and a separate executor for metadata embedding.
    5. Cleans up the artist folder at the end of the sync process.
    """
    from music_manager.database import bootstrap_artist, get_db_connection, get_or_create_artist

    # 1. Bootstrap artist tracks (true sync: add new + remove stale)
    result = bootstrap_artist(artist_name, sync_delete=True)
    removed = result.get("removed", 0)
    if removed:
        safe_print(f"[dim]Removed {removed} track(s) no longer in tracklist.[/dim]")

    # 2. Resolve artist_id from database
    artist_dir = os.path.join(MUSIC_DIR, artist_name)
    os.makedirs(artist_dir, exist_ok=True)

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, sanitized_name FROM artists WHERE name = ?", (artist_name,))
        row = cursor.fetchone()
        if row:
            artist_id = row["id"]
        else:
            artist_id = get_or_create_artist(conn, artist_name)

    # 3. Query the SQLite database for all tracks with status != 'completed'
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, query, title FROM tracks WHERE artist_id = ? AND status != 'completed'",
            (artist_id,)
        )
        pending_tracks = [dict(r) for r in cursor.fetchall()]

    if not pending_tracks:
        safe_print(f"No pending tracks to download for artist '{artist_name}'.")
        cleanup_artist_dir(artist_dir, audio_ext=audio_format)
        return True

    safe_print(
        f"\nStarting concurrent downloads for {len(pending_tracks)} pending tracks "
        f"via yt-dlp using {threads} threads...\n"
    )

    # 4. Runs concurrent downloads and separate executor for metadata embedding
    with ThreadPoolExecutor(max_workers=threads) as download_executor, \
         ThreadPoolExecutor(max_workers=1) as embed_executor:

        download_futures = {}
        embed_futures = []

        total = len(pending_tracks)
        for i, track in enumerate(pending_tracks, 1):
            future = download_executor.submit(
                download_single_track,
                track["query"],
                artist_dir,
                cookies_from_browser=cookies_from_browser,
                audio_format=audio_format,
                index=i,
                total=total
            )
            download_futures[future] = track

        for future in as_completed(download_futures):
            track = download_futures[future]
            track_id = track["id"]
            track_query = track["query"]
            title = track["title"]

            try:
                success, audio_path, skipped = future.result()
                if success:
                    if skipped:
                        # Update database to completed and skip embedding
                        with get_db_connection() as conn:
                            with conn:
                                conn.execute(
                                    "UPDATE tracks SET status = 'completed', file_path = ?, failure_reason = NULL, last_attempt = CURRENT_TIMESTAMP WHERE id = ?",
                                    (audio_path, track_id)
                                )
                    else:
                        # Submit to embedding executor
                        embed_future = embed_executor.submit(
                            embed_track_task,
                            track_id,
                            audio_path,
                            artist_name,
                            title
                        )
                        embed_futures.append(embed_future)
                else:
                    # Update track status to failed and log the failure_reason
                    with get_db_connection() as conn:
                        with conn:
                            conn.execute(
                                "UPDATE tracks SET status = 'failed', failure_reason = ?, last_attempt = CURRENT_TIMESTAMP WHERE id = ?",
                                ("Download failed or returned empty path", track_id)
                            )
            except Exception as e:
                with get_db_connection() as conn:
                    with conn:
                        conn.execute(
                            "UPDATE tracks SET status = 'failed', failure_reason = ?, last_attempt = CURRENT_TIMESTAMP WHERE id = ?",
                            (str(e), track_id)
                        )

        # Wait for all metadata embedding tasks to finish
        for embed_future in as_completed(embed_futures):
            try:
                embed_future.result()
            except Exception:
                pass

    # 5. Clean up the artist folder at the end of the sync process
    cleanup_artist_dir(artist_dir, audio_ext=audio_format)

    safe_print(f"\n[bold green]Sync process for '{artist_name}' completed.[/bold green]")
    return True
