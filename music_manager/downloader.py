import os
import subprocess
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from rich.console import Console

from music_manager.config import PROJECT_ROOT, COOKIES_PATH, MUSIC_DIR
from music_manager.metadata import (
    sanitize_filename,
    parse_track_query,
    cleanup_artist_dir,
    embed_m4a_metadata,
    resolve_canonical_title,
    resolve_itunes_metadata,
)

console = Console()
print_lock = threading.Lock()


def safe_print(*args, **kwargs):
    """Prints messages to the console in a thread-safe manner."""
    with print_lock:
        console.print(*args, **kwargs)


def deduplicate_by_hardlink(expected_path, completed_cache, title):
    """Checks the in-memory completed_cache for title matching, and creates a hardlink if found.

    Returns:
        (success, resolved_cached_path)
    """
    if not completed_cache:
        return False, None
    key = title.lower().strip()
    if key in completed_cache:
        cached_path = completed_cache[key]
        if cached_path and os.path.exists(cached_path):
            try:
                # Ensure the parent directory exists
                os.makedirs(os.path.dirname(expected_path), exist_ok=True)
                # Create the hardlink
                if os.path.exists(expected_path):
                    os.remove(expected_path)
                os.link(cached_path, expected_path)
                
                # Also link the .lrc file if it exists
                cached_lrc = os.path.splitext(cached_path)[0] + ".lrc"
                expected_lrc = os.path.splitext(expected_path)[0] + ".lrc"
                if os.path.exists(cached_lrc):
                    if os.path.exists(expected_lrc):
                        os.remove(expected_lrc)
                    os.link(cached_lrc, expected_lrc)
                    
                return True, cached_path
            except Exception as e:
                safe_print(f"[yellow]⚠ Hardlinking failed ({e}). Falling back to download.[/yellow]")
    return False, None


def download_single_track(track_query, artist_dir, cookies_from_browser=None, audio_format="m4a", index=1, total=1, completed_cache=None, artist_id=None, album=None):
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
            if artist_id is not None:
                cursor.execute("SELECT status, file_path FROM tracks WHERE artist_id = ? AND query = ?", (artist_id, track_query))
            else:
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

    # 1.5 Try hardlink deduplication from the completed tracks cache
    if completed_cache:
        success, linked_path = deduplicate_by_hardlink(expected_path, completed_cache, title or track_query)
        if success:
            safe_print(f"[{index}/{total}] [bold green]Linked from cache (disk space saved!):[/bold green] {track_query}")
            return True, expected_path, True

    # 2. Check if the canonical embedded file already exists on the filesystem
    if audio_format == "m4a":
        try:
            match = resolve_itunes_metadata(artist, title, album)
            if match:
                canonical_name = sanitize_filename(
                    resolve_canonical_title(match["trackName"], title)
                )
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

    # Clean up the search query for YouTube to avoid fuzzy search mismatches
    # e.g., "Artist1, Artist2, Artist3 - Song Title" -> "Artist1 - Song Title"
    primary_artist = artist.split(",")[0].strip() if artist else ""
    if primary_artist and title:
        search_query = f"{primary_artist} - {title}"
    else:
        search_query = track_query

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
        f"ytsearch1:{search_query}",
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


def embed_track_task(track_id, audio_path, artist, title, album=None):
    """Embedded task runner for embedding metadata in a track."""
    try:
        success, final_path = embed_m4a_metadata(audio_path, artist, title, album=album)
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
            raise Exception(f"No iTunes metadata match found for '{artist} - {title}'")
    except Exception as e:
        from music_manager.database import get_db_connection
        with get_db_connection() as conn:
            with conn:
                conn.execute(
                    "UPDATE tracks SET status = 'failed', failure_reason = ?, last_attempt = CURRENT_TIMESTAMP WHERE id = ?",
                    (str(e), track_id)
                )
        raise e


def run_yt_download(artist_name, cookies_from_browser=None, audio_format="m4a", threads=3, is_playlist=False, sync_delete=True):
    """
    Executes the concurrent download queue process for an artist or playlist.
    
    1. Bootstraps the collection tracks into the SQLite database first.
    2. Resolves the artist_id from the database.
    3. Queries the SQLite database for all tracks with status != 'completed'.
    4. Runs concurrent downloads using a ThreadPoolExecutor (max workers = threads) and a separate executor for metadata embedding.
    5. Cleans up the artist folder at the end of the sync process.
    """
    from music_manager.database import bootstrap_collection, get_db_connection, get_or_create_collection, get_collection_dir
 
    # 1. Bootstrap artist tracks (true sync: add new + remove stale)
    result = bootstrap_collection(artist_name, is_playlist=is_playlist, sync_delete=sync_delete)
    removed = result.get("removed", 0)
    from music_manager.database import format_tracklist_duplicate_warning

    duplicate_lines = format_tracklist_duplicate_warning(
        result.get("duplicates", []),
        raw_count=result.get("raw_count"),
        unique_count=result.get("upserted"),
    )
    for line in duplicate_lines:
        safe_print(line)
    if duplicate_lines:
        safe_print("")
    if removed:
        safe_print(f"[dim]Removed {removed} track(s) no longer in tracklist.[/dim]")
 
    # 2. Resolve artist_id from database
    artist_dir = get_collection_dir(artist_name, is_playlist=is_playlist)
    os.makedirs(artist_dir, exist_ok=True)
 
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM artists WHERE name = ?", (artist_name,))
        row = cursor.fetchone()
        if row:
            artist_id = row["id"]
        else:
            artist_id = get_or_create_collection(conn, artist_name, is_playlist=is_playlist)
 
    # Build completed tracks cache mapping lowercase title and query to physical file path
    completed_cache = {}
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT query, title, file_path FROM tracks WHERE status = 'completed' AND file_path IS NOT NULL")
            for r in cursor.fetchall():
                fp = r["file_path"]
                if fp:
                    if r["title"]:
                        completed_cache[r["title"].lower().strip()] = fp
                    if r["query"]:
                        completed_cache[r["query"].lower().strip()] = fp
    except Exception:
        pass

    # 3. Query the SQLite database for all tracks with status != 'completed'
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, query, title, album FROM tracks WHERE artist_id = ? AND status != 'completed'",
            (artist_id,)
        )
        pending_tracks = [dict(r) for r in cursor.fetchall()]
 
    if not pending_tracks:
        safe_print(f"No pending tracks to download for collection '{artist_name}'.")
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
                total=total,
                completed_cache=completed_cache,
                artist_id=artist_id,
                album=track.get("album"),
            )
            download_futures[future] = track

        for future in as_completed(download_futures):
            track = download_futures[future]
            track_id = track["id"]
            track_query = track["query"]
            title = track["title"]
            album = track.get("album")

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
                        # Use the artist from the track query, not the collection name.
                        # For playlists, artist_name is e.g. "current" which is useless
                        # for iTunes lookup. The query is "Adele - Skyfall" → artist="Adele".
                        embed_artist, _ = parse_track_query(track_query)
                        embed_artist = embed_artist or artist_name
                        embed_future = embed_executor.submit(
                            embed_track_task,
                            track_id,
                            audio_path,
                            embed_artist,
                            title,
                            album,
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
