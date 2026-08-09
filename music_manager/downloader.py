import json
import os
import subprocess
import shutil
import threading
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from rich.console import Console

from music_manager.config import PROJECT_ROOT, COOKIES_PATH, MUSIC_DIR
from music_manager.metadata import (
    sanitize_filename,
    parse_track_query,
    primary_artist,
    cleanup_artist_dir,
    embed_m4a_metadata,
    resolve_canonical_title,
    resolve_itunes_metadata,
)
from music_manager.lyrics_sync import resolve_expected_duration

console = Console()
print_lock = threading.Lock()
_STRICT_VARIANT_TOKENS = (
    "edit",
    "remix",
    "live",
    "acoustic",
    "demo",
    "instrumental",
    "karaoke",
)


def safe_print(*args, **kwargs):
    """Prints messages to the console in a thread-safe manner."""
    with print_lock:
        console.print(*args, **kwargs)


def _normalized_text(value):
    if not value:
        return ""
    return re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()


def _split_people_tokens(fragment):
    cleaned = _normalized_text(fragment)
    if not cleaned:
        return []
    parts = re.split(r"\b(?:and|x|with)\b|,|&", cleaned)
    tokens = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        for token in p.split():
            if len(token) >= 3:
                tokens.append(token)
    return tokens


def _extract_collaborator_tokens(title):
    if not title:
        return []
    title_str = str(title)
    tokens = []
    # Parenthesized forms: "(with X)", "(feat. X)"
    for marker in ("with", "feat", "featuring"):
        pattern = re.compile(rf"\({marker}\.?\s+([^)]+)\)", re.IGNORECASE)
        for m in pattern.finditer(title_str):
            tokens.extend(_split_people_tokens(m.group(1)))
    # Inline forms: "- feat X", " feat. X", " with X"
    inline = re.search(r"(?:^|[\s\-])(?:with|feat\.?|featuring)\s+(.+)$", title_str, re.IGNORECASE)
    if inline:
        tokens.extend(_split_people_tokens(inline.group(1)))
    return sorted(set(tokens))


def _variant_guard_failed(requested_title, match):
    """Return True when canonical reuse is unsafe for a variant query."""
    req = _normalized_text(requested_title)
    if not req:
        return False

    cand_title = _normalized_text((match or {}).get("trackName"))
    cand_artist = _normalized_text((match or {}).get("artistName"))
    candidate_text = f"{cand_title} {cand_artist}".strip()

    # Strict version qualifiers must exist in candidate metadata too.
    for token in _STRICT_VARIANT_TOKENS:
        if re.search(rf"\b{re.escape(token)}\b", req) and not re.search(rf"\b{re.escape(token)}\b", candidate_text):
            return True

    # For collaborator qualifiers, at least one collaborator token should appear.
    collaborator_tokens = _extract_collaborator_tokens(requested_title)
    if collaborator_tokens and not any(t in candidate_text for t in collaborator_tokens):
        return True

    return False


def hardlink_cache_key(track_query=None, artist=None, title=None):
    """Cache key for cross-collection dedup; must include artist (not title alone)."""
    if track_query:
        return track_query.lower().strip()
    if artist and title:
        return f"{artist.strip()} - {title.strip()}".lower()
    return None


def deduplicate_by_hardlink(expected_path, completed_cache, track_query, artist=None, title=None):
    """Match completed library files by full query (artist + title), then hardlink if found.

    Returns:
        (success, resolved_cached_path)
    """
    if not completed_cache:
        return False, None
    key = hardlink_cache_key(track_query, artist, title)
    if not key:
        return False, None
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


def _pick_youtube_entry(entries, expected_duration):
    from music_manager.lyrics_sync import YT_DURATION_TOLERANCE_S

    if not entries:
        return None, "no search results"
    if expected_duration is None:
        return entries[0], None
    good = []
    for e in entries:
        d = e.get("duration")
        try:
            d_f = float(d) if d is not None else None
        except (TypeError, ValueError):
            d_f = None
        if d_f is None:
            continue
        if abs(d_f - expected_duration) <= YT_DURATION_TOLERANCE_S:
            good.append((abs(d_f - expected_duration), e))
    if good:
        good.sort(key=lambda x: x[0])
        return good[0][1], None
    return entries[0], (
        f"no YT candidate within {YT_DURATION_TOLERANCE_S}s of "
        f"{expected_duration:.1f}s; using best search hit"
    )


def _append_ytdlp_cookies(cmd, cookies_from_browser=None):
    if cookies_from_browser:
        cmd.extend(["--cookies-from-browser", cookies_from_browser])
    elif COOKIES_PATH and os.path.exists(COOKIES_PATH):
        cmd.extend(["--cookies", COOKIES_PATH])
    return cmd


def _yt_search_entries(ytdlp_bin, query, cookies_from_browser=None):
    cmd = [
        ytdlp_bin,
        "--js-runtimes",
        "node",
        "--remote-components",
        "ejs:github",
        "--flat-playlist",
        "--dump-single-json",
        "--no-warnings",
        f"ytsearch3:{query}",
    ]
    _append_ytdlp_cookies(cmd, cookies_from_browser)
    process = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if process.returncode != 0:
        return []
    try:
        data = json.loads(process.stdout)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(data, dict):
        return []
    entries = data.get("entries") or []
    return [e for e in entries if isinstance(e, dict)]


def download_single_track(track_query, artist_dir, cookies_from_browser=None, audio_format="m4a", index=1, total=1, completed_cache=None, artist_id=None, album=None, reference_only=False):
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

    # 1.5 Try deduplication from completed cache.
    # In reference-only mode we reuse the canonical path directly (no playlist hardlinks).
    if completed_cache:
        cache_key = hardlink_cache_key(track_query, artist=artist, title=title)
        cached_path = completed_cache.get(cache_key) if cache_key else None
        if cached_path and os.path.exists(cached_path):
            if reference_only:
                safe_print(f"[{index}/{total}] [bold green]Reused cached file:[/bold green] {track_query}")
                return True, cached_path, True
            success, linked_path = deduplicate_by_hardlink(
                expected_path, completed_cache, track_query, artist=artist, title=title
            )
            if success:
                safe_print(f"[{index}/{total}] [bold green]Linked from cache (disk space saved!):[/bold green] {track_query}")
                return True, expected_path, True

    # 2. Check if the canonical embedded file already exists on the filesystem
    if audio_format == "m4a":
        try:
            match = resolve_itunes_metadata(artist, title, album)
            if match:
                if _variant_guard_failed(title, match):
                    safe_print(
                        f"[{index}/{total}] [dim]Canonical reuse skipped for variant request:[/dim] {track_query}"
                    )
                else:
                    canonical_name = sanitize_filename(
                        resolve_canonical_title(match["trackName"], title)
                    )
                    canonical_path = os.path.join(artist_dir, f"{canonical_name}.{audio_format}")
                    if os.path.exists(canonical_path) and os.path.getsize(canonical_path) > 0:
                        query_stem = sanitize_filename(title or track_query)
                        variant_note = ""
                        if canonical_name.lower() != query_stem.lower():
                            variant_note = f" (canonical title differs from query title '{title}')"
                        safe_print(
                            f"[{index}/{total}] [bold cyan]No download needed:[/bold cyan] "
                            f"found existing canonical file '{os.path.basename(canonical_path)}' for {track_query}{variant_note}"
                        )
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
    lookup_artist = primary_artist(artist)
    if lookup_artist and title:
        search_query = f"{lookup_artist} - {title}"
    else:
        search_query = track_query

    expected_duration = resolve_expected_duration(lookup_artist, title, album)

    # 4. Probe ytsearch3 results, pick by duration, then download chosen URL
    def _build_download_cmd(target):
        return [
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
            target,
        ]

    def _run_download(target):
        cmd = _build_download_cmd(target)
        _append_ytdlp_cookies(cmd, cookies_from_browser)
        return subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    def _attempt_query(query):
        entries = _yt_search_entries(ytdlp_bin, query, cookies_from_browser)
        picked, note = _pick_youtube_entry(entries, expected_duration)
        if picked is None:
            return None, note
        if note:
            safe_print(f"[{index}/{total}] [dim]{note}[/dim]")
        target = picked.get("webpage_url") or picked.get("url")
        if not target and picked.get("id"):
            target = f"https://www.youtube.com/watch?v={picked['id']}"
        if not target:
            return None, "no usable URL in search result"
        return _run_download(target), note

    try:
        process, _ = _attempt_query(search_query) or (None, None)
        if process and process.returncode == 0 and os.path.exists(expected_path):
            safe_print(f"[{index}/{total}] [bold green]Successfully downloaded:[/bold green] {track_query}")
            return True, expected_path, False

        # Edge case: punctuation-only titles (e.g. "!!!!!!!") often return zero results.
        # Retry once with album context to disambiguate the intro/interlude track.
        punctuation_only_title = bool(title) and not re.search(r"[a-zA-Z0-9]", title)
        if punctuation_only_title and album and lookup_artist:
            fallback_query = f"{lookup_artist} {album} intro".strip()
            safe_print(
                f"[{index}/{total}] [dim]Retrying with album context for punctuation-only title:[/dim] {track_query}"
            )
            process, _ = _attempt_query(fallback_query) or (None, None)
            if process and process.returncode == 0 and os.path.exists(expected_path):
                safe_print(f"[{index}/{total}] [bold green]Successfully downloaded:[/bold green] {track_query}")
                return True, expected_path, False

        err_msg = (process.stderr or process.stdout if process else "") or ""
        last_lines = "\n".join(
            [line.strip() for line in err_msg.strip().split("\n") if line.strip()][-3:]
        )
        safe_print(f"[{index}/{total}] [bold red]Failed to download '{track_query}':[/bold red]\n{last_lines}")
        return False, None, False
    except Exception as e:
        safe_print(f"[{index}/{total}] [bold red]Error downloading '{track_query}':[/bold red] {e}")
        return False, None, False


def download_track_audio(
    artist,
    title,
    album=None,
    dest_path=None,
    cookies_from_browser=None,
    audio_format="m4a",
):
    """Download audio to an explicit destination path using duration-filtered search.

    Returns (success, error_message).
    """
    if not dest_path:
        return False, "dest_path required"

    dest_dir = os.path.dirname(os.path.abspath(dest_path))
    os.makedirs(dest_dir, exist_ok=True)
    output_stem = os.path.splitext(os.path.basename(dest_path))[0]
    expected_path = os.path.join(dest_dir, f"{output_stem}.{audio_format}")

    ytdlp_bin = os.path.join(PROJECT_ROOT, "env", "bin", "yt-dlp")
    if not os.path.exists(ytdlp_bin):
        ytdlp_bin = shutil.which("yt-dlp") or "yt-dlp"

    lookup_artist = primary_artist(artist)
    if lookup_artist and title:
        search_query = f"{lookup_artist} - {title}"
    else:
        search_query = f"{artist} - {title}".strip(" -")

    expected_duration = resolve_expected_duration(lookup_artist, title, album)

    def _build_download_cmd(target):
        return [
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
            f"{dest_dir}/{output_stem}.%(ext)s",
            target,
        ]

    def _run_download(target):
        cmd = _build_download_cmd(target)
        _append_ytdlp_cookies(cmd, cookies_from_browser)
        return subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    def _attempt_query(query):
        entries = _yt_search_entries(ytdlp_bin, query, cookies_from_browser)
        picked, note = _pick_youtube_entry(entries, expected_duration)
        if picked is None:
            return None, note or "no search results"
        target = picked.get("webpage_url") or picked.get("url")
        if not target and picked.get("id"):
            target = f"https://www.youtube.com/watch?v={picked['id']}"
        if not target:
            return None, "no usable URL in search result"
        return _run_download(target), note

    try:
        process, err_note = _attempt_query(search_query) or (None, "search failed")
        if process and process.returncode == 0 and os.path.exists(expected_path):
            if os.path.abspath(expected_path) != os.path.abspath(dest_path):
                os.replace(expected_path, dest_path)
            return True, None

        punctuation_only_title = bool(title) and not re.search(r"[a-zA-Z0-9]", title)
        if punctuation_only_title and album and lookup_artist:
            fallback_query = f"{lookup_artist} {album} intro".strip()
            process, err_note = _attempt_query(fallback_query) or (None, err_note)
            if process and process.returncode == 0 and os.path.exists(expected_path):
                if os.path.abspath(expected_path) != os.path.abspath(dest_path):
                    os.replace(expected_path, dest_path)
                return True, None

        err_msg = ""
        if process:
            err_msg = (process.stderr or process.stdout or "").strip()
        last_lines = "\n".join(
            [line.strip() for line in err_msg.split("\n") if line.strip()][-3:]
        )
        return False, last_lines or err_note or "download failed"
    except Exception as exc:
        return False, str(exc)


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


def _playlist_track_storage_dir(track_query):
    """Canonical storage directory for playlist tracks in reference-only mode."""
    from music_manager.database import sanitize_artist_name
    artist, _ = parse_track_query(track_query)
    root_artist = sanitize_artist_name(primary_artist(artist) or "Unknown Artist")
    return os.path.join(MUSIC_DIR, "artist", root_artist)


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
    reference_only = bool(is_playlist)
    os.makedirs(artist_dir, exist_ok=True)
 
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM artists WHERE name = ?", (artist_name,))
        row = cursor.fetchone()
        if row:
            artist_id = row["id"]
        else:
            artist_id = get_or_create_collection(conn, artist_name, is_playlist=is_playlist)
 
    # Build completed tracks cache: full "Artist - Title" query only (avoids title collisions)
    completed_cache = {}
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT query, file_path FROM tracks WHERE status = 'completed' AND file_path IS NOT NULL")
            for r in cursor.fetchall():
                fp = r["file_path"]
                key = hardlink_cache_key(track_query=r["query"])
                if fp and key:
                    completed_cache[key] = fp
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
            target_dir = artist_dir
            if reference_only:
                target_dir = _playlist_track_storage_dir(track["query"])
                os.makedirs(target_dir, exist_ok=True)
            future = download_executor.submit(
                download_single_track,
                track["query"],
                target_dir,
                cookies_from_browser=cookies_from_browser,
                audio_format=audio_format,
                index=i,
                total=total,
                completed_cache=completed_cache,
                artist_id=artist_id,
                album=track.get("album"),
                reference_only=reference_only,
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

    if reference_only:
        try:
            from music_manager.database import export_playlist_m3u
            export_playlist_m3u(artist_name, fail_on_missing=False)
        except Exception as exc:
            safe_print(f"[yellow]⚠ Playlist M3U export skipped ({exc})[/yellow]")

    safe_print(f"\n[bold green]Sync process for '{artist_name}' completed.[/bold green]")
    return True
