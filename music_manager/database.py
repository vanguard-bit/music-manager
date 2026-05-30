import os
import sqlite3
import re
import csv
import glob
from contextlib import contextmanager
from music_manager.config import DB_PATH, MUSIC_DIR


class CollectionNameConflictError(Exception):
    """Artist and playlist collection names must be globally unique."""


@contextmanager
def get_db_connection():
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    try:
        yield conn
    finally:
        conn.close()

def migrate_database_schema(conn):
    """Checks the database schema and upgrades columns if necessary (modular schema migration)."""
    cursor = conn.execute("PRAGMA table_info(artists);")
    columns = [row["name"] for row in cursor.fetchall()]
    if "is_playlist" not in columns:
        conn.execute("ALTER TABLE artists ADD COLUMN is_playlist INTEGER DEFAULT 0;")

def init_db():
    from music_manager.config import setup_directories
    setup_directories()
    
    with get_db_connection() as conn:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS artists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            sanitized_name TEXT NOT NULL,
            is_playlist INTEGER DEFAULT 0,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        """)
        conn.execute("""
        CREATE TABLE IF NOT EXISTS tracks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            artist_id INTEGER NOT NULL,
            spotify_uri TEXT UNIQUE,
            query TEXT NOT NULL,
            title TEXT NOT NULL,
            album TEXT,
            file_path TEXT,
            status TEXT NOT NULL,
            failure_reason TEXT,
            last_attempt DATETIME,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (artist_id) REFERENCES artists(id) ON DELETE CASCADE
        );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tracks_artist_id ON tracks(artist_id);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tracks_status ON tracks(status);")
        conn.commit()
        
        # Run schema migration dynamically to handle older databases
        migrate_database_schema(conn)
        conn.commit()

def sanitize_artist_name(name):
    sanitized = re.sub(r'[^\w\s\-]', '_', name)
    return sanitized.strip()

def get_collection_dir(name, is_playlist=False):
    """Resolves the collection directory dynamically depending on collection type."""
    sanitized = sanitize_artist_name(name)
    if is_playlist:
        return os.path.join(MUSIC_DIR, "playlist", sanitized)
    return os.path.join(MUSIC_DIR, "artist", sanitized)

def get_or_create_collection(conn, name, is_playlist=False):
    """Return the collection id, creating it if needed.

    Collection names are globally unique: an artist and a playlist cannot share
    the same display name (use e.g. ``chill-spotify`` for the playlist folder).
    """
    cursor = conn.cursor()
    want_playlist = 1 if is_playlist else 0
    cursor.execute(
        "SELECT id, is_playlist FROM artists WHERE name = ?",
        (name,),
    )
    rows = cursor.fetchall()
    if len(rows) > 1:
        raise CollectionNameConflictError(
            f"Database has multiple collections named '{name}' (artist and playlist). "
            f"Remove or rename one (e.g. playlist folder '{name}-playlist') before continuing."
        )
    if rows:
        row = rows[0]
        if int(row["is_playlist"] or 0) == want_playlist:
            return row["id"]
        existing_kind = "playlist" if row["is_playlist"] else "artist"
        requested_kind = "playlist" if is_playlist else "artist"
        raise CollectionNameConflictError(
            f"Cannot create {requested_kind} '{name}': an {existing_kind} with that name "
            f"already exists. Rename the {requested_kind} (e.g. '{name}-playlist') or "
            f"remove/rename the existing {existing_kind}."
        )
    sanitized = sanitize_artist_name(name)
    cursor.execute(
        "INSERT INTO artists (name, sanitized_name, is_playlist) VALUES (?, ?, ?)",
        (name, sanitized, want_playlist),
    )
    return cursor.lastrowid

def get_or_create_artist(conn, name):
    """Legacy wrapper for backwards-compatibility."""
    return get_or_create_collection(conn, name, is_playlist=False)

def upsert_track(conn, artist_id, spotify_uri, query, title, status, file_path=None, album=None):
    cursor = conn.cursor()
    if spotify_uri:
        cursor.execute("SELECT id FROM tracks WHERE spotify_uri = ?", (spotify_uri,))
        row = cursor.fetchone()
        if row:
            cursor.execute(
                "UPDATE tracks SET status = ?, file_path = ?, spotify_uri = ?, album = COALESCE(?, album) WHERE id = ?",
                (status, file_path, spotify_uri, album, row["id"])
            )
            return row["id"]
    
    cursor.execute("SELECT id FROM tracks WHERE artist_id = ? AND query = ?", (artist_id, query))
    row = cursor.fetchone()
    if row:
        cursor.execute(
            "UPDATE tracks SET status = ?, file_path = ?, spotify_uri = COALESCE(?, spotify_uri), album = COALESCE(?, album) WHERE id = ?",
            (status, file_path, spotify_uri, album, row["id"])
        )
        return row["id"]
    else:
        cursor.execute(
            "INSERT INTO tracks (artist_id, spotify_uri, query, title, status, file_path, album) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (artist_id, spotify_uri, query, title, status, file_path, album)
        )
        return cursor.lastrowid

def get_pending_tracks(conn, artist_id):
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM tracks WHERE artist_id = ? AND status != 'completed'", (artist_id,))
    return [dict(row) for row in cursor.fetchall()]


def count_tracks_by_file_path(file_path):
    """Return number of DB rows currently referencing an exact file path."""
    if not file_path:
        return 0
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) AS n FROM tracks WHERE file_path = ?", (file_path,))
        row = cursor.fetchone()
        return int(row["n"] if row else 0)

def get_all_artist_stats() -> list:
    """Return per-artist track counts (total/completed/pending/failed), ordered by name.

    This is the canonical query shared by the CLI and TUI to avoid duplication.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT a.name,
                   a.is_playlist,
                   COUNT(t.id)                                                  AS total,
                   SUM(CASE WHEN t.status = 'completed' THEN 1 ELSE 0 END)     AS completed,
                   SUM(CASE WHEN t.status = 'pending'   THEN 1 ELSE 0 END)     AS pending,
                   SUM(CASE WHEN t.status = 'failed'    THEN 1 ELSE 0 END)     AS failed
            FROM artists a
            LEFT JOIN tracks t ON t.artist_id = a.id
            GROUP BY a.id
            ORDER BY a.name COLLATE NOCASE
            """
        )
        return [dict(r) for r in cursor.fetchall()]

def parse_track_query(track):
    if " - " in track:
        artist, title = track.split(" - ", 1)
        return artist.strip(), title.strip()
    return "", track.strip()

def sanitize_filename(name):
    cleaned = re.sub(r'[<>:"/\\|?*]', "_", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or "track"

def _make_track_entry(artist, title, album=None):
    query = f"{artist.strip()} - {title.strip()}"
    normalized_album = (album or "").strip() or None
    return {
        "query": query,
        "artist": artist.strip(),
        "title": title.strip(),
        "album": normalized_album,
    }


def extract_tracks_from_csv(csv_path):
    entries = []
    try:
        with open(csv_path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            headers = reader.fieldnames
            if not headers:
                return []
            track_key = None
            artist_key = None
            album_key = None
            for h in headers:
                h_lower = h.lower().replace(" ", "").replace("_", "").replace("-", "")
                if "trackname" in h_lower or h_lower == "title" or h_lower == "track":
                    track_key = h
                elif "artistname" in h_lower or h_lower == "artist" or "artists" in h_lower:
                    if h_lower == "artistname" or artist_key is None:
                        artist_key = h
                elif "albumname" in h_lower or h_lower == "album":
                    album_key = h
            if track_key and artist_key:
                for row in reader:
                    track_name = row.get(track_key)
                    artist_name = row.get(artist_key)
                    if track_name and artist_name:
                        album_name = row.get(album_key) if album_key else None
                        entries.append(
                            _make_track_entry(artist_name, track_name, album_name)
                        )
            else:
                f.seek(0)
                next(f)
                fallback_reader = csv.reader(f)
                for row in fallback_reader:
                    if len(row) > 3:
                        album_name = row[4].strip() if len(row) > 4 else None
                        entries.append(
                            _make_track_entry(row[3].strip(), row[1].strip(), album_name)
                        )
    except Exception:
        pass
    return entries

def load_collection_tracklist(name, is_playlist=False):
    """Load track entries from the collection's CSV or tracks.txt file."""
    artist_dir = get_collection_dir(name, is_playlist=is_playlist)

    entries = []
    
    # 1. Prefer default names if they exist
    default_name = "playlist.csv" if is_playlist else "tracks.csv"
    default_path = os.path.join(artist_dir, default_name)
    if os.path.exists(default_path):
        entries = extract_tracks_from_csv(default_path)
    else:
        # 2. Otherwise discover existing non-report CSV files
        csv_files = [
            f for f in glob.glob(os.path.join(artist_dir, "*.csv"))
            if not (
                f.endswith(".missing.csv")
                or "discard" in os.path.basename(f).lower()
                or "conflict" in os.path.basename(f).lower()
            )
        ]
        if csv_files:
            csv_files.sort()
            entries = extract_tracks_from_csv(csv_files[0])

    if not entries:
        tracks_file = os.path.join(artist_dir, "tracks.txt")
        if os.path.exists(tracks_file):
            with open(tracks_file, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    artist, title = parse_track_query(line)
                    entries.append(_make_track_entry(artist or "", title or line))

    return entries


def _entry_query(entry):
    if isinstance(entry, str):
        return entry
    return entry["query"]


def find_tracklist_duplicates(entries):
    """Return entries that appear more than once, preserving first-seen order."""
    counts = {}
    order = []
    for entry in entries:
        query = _entry_query(entry)
        if query not in counts:
            counts[query] = 0
            order.append(query)
        counts[query] += 1
    return [
        {"query": query, "count": counts[query]}
        for query in order
        if counts[query] > 1
    ]


def dedupe_tracklist_preserve_order(entries):
    seen = set()
    deduped = []
    for entry in entries:
        query = _entry_query(entry)
        if query not in seen:
            seen.add(query)
            if isinstance(entry, str):
                artist, title = parse_track_query(entry)
                deduped.append(_make_track_entry(artist, title))
            else:
                deduped.append(entry)
    return deduped


def format_tracklist_duplicate_warning(duplicates, raw_count=None, unique_count=None):
    """Return Rich-markup lines describing duplicate tracklist rows."""
    if not duplicates:
        return []

    extra = sum(item["count"] - 1 for item in duplicates)
    if raw_count is not None and unique_count is not None:
        header = (
            f"[yellow]⚠ {extra} duplicate row(s) in tracklist "
            f"({raw_count} rows → {unique_count} unique)[/yellow]"
        )
    else:
        header = (
            f"[yellow]⚠ {extra} duplicate row(s) in tracklist "
            f"({len(duplicates)} repeated entries)[/yellow]"
        )

    lines = [header]
    for item in duplicates:
        lines.append(f"  [dim]•[/dim] {item['query']} [yellow](×{item['count']})[/yellow]")
    return lines


def bootstrap_collection(name, is_playlist=False, sync_delete=False):
    """Seed the database from the collection's tracklist file.

    Args:
        name:         Name of the collection (artist or playlist name).
        is_playlist:  When True, targets the playlist subdirectory under MUSIC_DIR/playlist.
                      When False (default), targets the root MUSIC_DIR directory.
        sync_delete:  When True, delete DB tracks whose query is no longer
                      present in the current tracklist (real sync behaviour).
                      When False (default), only upsert — never delete.

    Returns:
        dict with keys 'upserted', 'removed', 'raw_count', and 'duplicates'.
    """
    init_db()
    artist_dir = get_collection_dir(name, is_playlist=is_playlist)
    if not os.path.exists(artist_dir):
        os.makedirs(artist_dir, exist_ok=True)

    raw_tracks = load_collection_tracklist(name, is_playlist=is_playlist)
    duplicates = find_tracklist_duplicates(raw_tracks)
    tracks = dedupe_tracklist_preserve_order(raw_tracks)
    tracklist_set = {_entry_query(t) for t in tracks}

    # Cache files on disk once to avoid O(N^2) listdirs
    files_in_dir = os.listdir(artist_dir) if os.path.exists(artist_dir) else []
    files_lower_map = {f.lower(): f for f in files_in_dir}

    removed = 0
    deleted_queries = set()

    with get_db_connection() as conn:
        # Wrap everything in a single SQLite transaction block
        with conn:
            artist_id = get_or_create_collection(conn, name, is_playlist=is_playlist)

            # ── Remove stale tracks (sync_delete mode) ─────────────────────
            if sync_delete:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, query, file_path FROM tracks WHERE artist_id = ?",
                    (artist_id,),
                )
                stale_tracks = cursor.fetchall()
                stale_to_delete = [
                    row
                    for row in stale_tracks
                    if row["query"] not in tracklist_set
                ]
                if stale_to_delete:
                    for row in stale_to_delete:
                        fp = row["file_path"]
                        if fp:
                            safe_to_delete_file = True
                            if is_playlist:
                                # In reference-only mode, playlist rows can point to canonical
                                # artist files outside playlist/<name>; never delete external files.
                                try:
                                    safe_to_delete_file = os.path.commonpath(
                                        [os.path.abspath(fp), os.path.abspath(artist_dir)]
                                    ) == os.path.abspath(artist_dir)
                                except Exception:
                                    safe_to_delete_file = False
                            if safe_to_delete_file:
                                # Shared-reference guard: keep physical file when any other row
                                # still references this path (playlist or artist).
                                cursor.execute(
                                    "SELECT COUNT(*) AS n FROM tracks WHERE file_path = ? AND id != ?",
                                    (fp, row["id"]),
                                )
                                refs = cursor.fetchone()
                                if refs and int(refs["n"]) > 0:
                                    safe_to_delete_file = False
                            if safe_to_delete_file and os.path.exists(fp):
                                try:
                                    os.remove(fp)
                                except Exception:
                                    pass
                            lrc = os.path.splitext(fp)[0] + ".lrc"
                            if safe_to_delete_file and os.path.exists(lrc):
                                try:
                                    os.remove(lrc)
                                except Exception:
                                    pass
                    conn.executemany(
                        "DELETE FROM tracks WHERE id = ?",
                        [(row["id"],) for row in stale_to_delete],
                    )
                    removed = len(stale_to_delete)
                    deleted_queries = {row["query"] for row in stale_to_delete}

                    # Write the removed tracks to removed_tracks.txt in the artist/playlist directory
                    removed_file_path = os.path.join(artist_dir, "removed_tracks.txt")
                    try:
                        with open(removed_file_path, "w", encoding="utf-8") as rf:
                            rf.write("# Removed Tracks\n")
                            rf.write("The following tracks were removed during the sync because they were absent from the tracklist:\n\n")
                            for row in sorted(stale_to_delete, key=lambda x: x["query"]):
                                rf.write(f"- {row['query']}\n")
                    except Exception:
                        pass

            # ── Load existing completed rows (keyed by query) ───────────────
            # Used below to prevent downgrading tracks that were already
            # embedded and renamed to a canonical iTunes title that no longer
            # matches the expected filename derived from the tracklist entry.
            cursor = conn.cursor()
            cursor.execute(
                "SELECT query, status, file_path FROM tracks WHERE artist_id = ?",
                (artist_id,),
            )
            existing_rows = {
                row["query"]: dict(row) for row in cursor.fetchall()
            }

            # ── Upsert current tracklist ────────────────────────────────────
            matched_files = set()
            upsert_payloads = []

            # Pass 1: Exact-name physical matching
            for entry in tracks:
                if isinstance(entry, str):
                    artist, title = parse_track_query(entry)
                    query = entry
                    album = None
                else:
                    query = entry["query"]
                    artist = entry.get("artist") or parse_track_query(query)[0]
                    title = entry.get("title") or parse_track_query(query)[1]
                    album = entry.get("album")

                output_stem = sanitize_filename(title or query)
                expected_name = f"{output_stem}.m4a"

                file_path = None
                status = "pending"

                expected_key = expected_name.lower()
                expected_full_path = os.path.join(artist_dir, files_lower_map[expected_key]) if expected_key in files_lower_map else None

                if expected_full_path and expected_full_path not in matched_files:
                    status = "completed"
                    file_path = expected_full_path
                    matched_files.add(expected_full_path)

                upsert_payloads.append({
                    "entry": entry,
                    "query": query,
                    "title": title,
                    "album": album,
                    "status": status,
                    "file_path": file_path,
                })

            # Pass 2: Fuzzy matching and existing completed row fallback
            for payload in upsert_payloads:
                if payload["status"] == "completed":
                    continue

                title = payload["title"]
                query = payload["query"]
                album = payload["album"]
                status = payload["status"]
                file_path = payload["file_path"]

                sanitized_title = sanitize_filename(title).lower()
                # Ignore generic fallback "track" to avoid false matches
                if sanitized_title != "track":
                    for f_lower, f_original in files_lower_map.items():
                        candidate_path = os.path.join(artist_dir, f_original)
                        if candidate_path in matched_files:
                            continue
                        if f_lower.endswith(".m4a") and sanitized_title in f_lower:
                            status = "completed"
                            file_path = candidate_path
                            matched_files.add(candidate_path)
                            break

                # ── Key safety: never downgrade a completed track ───────────
                # If disk detection failed (status still "pending") but the DB
                # already records this track as completed with a file that
                # physically exists, keep it completed.  This handles tracks
                # that were renamed to a canonical iTunes title after embedding
                # (e.g. tracklist says "West Coast", iTunes name is
                # "West Coast - The GRADES Icon Mix"), so the expected filename
                # no longer matches anything in files_lower_map.
                if status == "pending":
                    existing = existing_rows.get(query)
                    if (
                        existing
                        and existing["status"] == "completed"
                        and existing["file_path"]
                        and os.path.exists(existing["file_path"])
                        and existing["file_path"] not in matched_files
                    ):
                        status = "completed"
                        file_path = existing["file_path"]
                        matched_files.add(existing["file_path"])

                payload["status"] = status
                payload["file_path"] = file_path

            # Pass 3: Auto-discover untracked physical files in the folder and register them in the DB
            for f_lower, f_original in files_lower_map.items():
                if f_lower.endswith(".m4a"):
                    candidate_path = os.path.join(artist_dir, f_original)
                    if candidate_path not in matched_files:
                        # Auto-discover it: try reading actual Mutagen tags from the file
                        try:
                            from mutagen.mp4 import MP4
                            audio = MP4(candidate_path)
                            title = audio.get("\xa9nam", [None])[0]
                            artist = audio.get("\xa9ART", [None])[0]
                            album = audio.get("\xa9alb", [None])[0]
                        except Exception:
                            title, artist, album = None, None, None

                        if not title:
                            # Fallback to filename parsing
                            stem = os.path.splitext(f_original)[0]
                            if " - " in stem:
                                artist_part, title_part = stem.split(" - ", 1)
                                title = title_part.strip()
                                artist = artist_part.strip()
                            else:
                                title = stem.strip()
                                artist = name

                        if not artist:
                            artist = name

                        query = f"{artist} - {title}"
                        
                        if query not in deleted_queries:
                            # Register this discovered track in the SQLite database as completed
                            upsert_track(
                                conn,
                                artist_id,
                                None,
                                query,
                                title,
                                "completed",
                                candidate_path,
                                album=album
                            )
                            matched_files.add(candidate_path)

            # Now perform all database upserts
            for payload in upsert_payloads:
                upsert_track(
                    conn,
                    artist_id,
                    None,
                    payload["query"],
                    payload["title"],
                    payload["status"],
                    payload["file_path"],
                    album=payload["album"]
                )

    return {
        "upserted": len(tracks),
        "removed": removed,
        "raw_count": len(raw_tracks),
        "duplicates": duplicates,
    }

def bootstrap_artist(artist_name, sync_delete=False):
    """Deprecated: use bootstrap_collection(). Kept for external scripts."""
    return bootstrap_collection(artist_name, is_playlist=False, sync_delete=sync_delete)


def _path_within_dir(path, directory):
    try:
        return os.path.commonpath(
            [os.path.abspath(path), os.path.abspath(directory)]
        ) == os.path.abspath(directory)
    except ValueError:
        return False


def _resolve_source_audio_path(collection_dir, file_path, query, title):
    """Find the audio file for a track inside a collection directory."""
    from music_manager.metadata import titles_match

    if file_path and os.path.exists(file_path):
        # Reference-only playlists may point outside playlist/<name>/ to artist paths.
        if _path_within_dir(file_path, collection_dir):
            return file_path
        if "playlist" in os.path.abspath(collection_dir).lower():
            return file_path

    if file_path and os.path.exists(file_path) and _path_within_dir(file_path, collection_dir):
        return file_path

    for filename in os.listdir(collection_dir):
        if not filename.lower().endswith(".m4a"):
            continue
        stem = os.path.splitext(filename)[0]
        if titles_match(title, stem) or titles_match(query, stem):
            return os.path.join(collection_dir, filename)
    return None


def _rename_track_files(source_path, dest_path):
    """Rename an audio file and its sidecar .lrc within the same directory."""
    if os.path.exists(dest_path):
        os.remove(dest_path)
    os.rename(source_path, dest_path)

    source_lrc = os.path.splitext(source_path)[0] + ".lrc"
    dest_lrc = os.path.splitext(dest_path)[0] + ".lrc"
    if os.path.exists(source_lrc):
        if os.path.exists(dest_lrc):
            os.remove(dest_lrc)
        os.rename(source_lrc, dest_lrc)


def export_playlist_m3u(name, fail_on_missing=False):
    """Export playlist tracks to <playlist>/<name>.m3u and missing report.

    Includes only tracks with existing file paths in the M3U.
    Missing/unresolved entries are emitted to <name>.missing.csv.
    """
    init_db()
    playlist_dir = get_collection_dir(name, is_playlist=True)
    if not os.path.isdir(playlist_dir):
        raise FileNotFoundError(f"Collection directory not found: {playlist_dir}")

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id FROM artists WHERE name = ? AND is_playlist = 1",
            (name,),
        )
        row = cursor.fetchone()
        if not row:
            raise LookupError(f"Collection '{name}' not found in the database.")
        artist_id = row["id"]

        cursor.execute(
            "SELECT id, query, title, file_path, status FROM tracks WHERE artist_id = ? ORDER BY id",
            (artist_id,),
        )
        tracks = cursor.fetchall()

    m3u_path = os.path.join(playlist_dir, f"{name}.m3u")
    missing_csv_path = os.path.join(playlist_dir, f"{name}.missing.csv")

    exported = 0
    missing = []
    with open(m3u_path, "w", encoding="utf-8") as m3u:
        m3u.write("#EXTM3U\n")
        for track in tracks:
            fp = track["file_path"]
            if fp and os.path.exists(fp):
                m3u.write(f"{fp}\n")
                exported += 1
            else:
                reason = "missing_file_path" if not fp else "file_not_found"
                missing.append((track["query"], track["title"], track["status"], reason, fp or ""))

    with open(missing_csv_path, "w", encoding="utf-8", newline="") as mf:
        writer = csv.writer(mf)
        writer.writerow(["query", "title", "status", "reason", "file_path"])
        for row in missing:
            writer.writerow(row)

    if fail_on_missing and missing:
        raise RuntimeError(f"{len(missing)} unresolved track(s); see {missing_csv_path}")

    return {
        "m3u_path": m3u_path,
        "missing_csv_path": missing_csv_path,
        "exported": exported,
        "missing": len(missing),
        "total": len(tracks),
    }


def cleanup_playlist_links(name, dry_run=False):
    """Remove legacy playlist-local audio/lrc files after reference-mode migration."""
    init_db()
    playlist_dir = get_collection_dir(name, is_playlist=True)
    if not os.path.isdir(playlist_dir):
        raise FileNotFoundError(f"Collection directory not found: {playlist_dir}")

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id FROM artists WHERE name = ? AND is_playlist = 1",
            (name,),
        )
        row = cursor.fetchone()
        if not row:
            raise LookupError(f"Collection '{name}' not found in the database.")
        artist_id = row["id"]
        cursor.execute(
            "SELECT query, file_path, status FROM tracks WHERE artist_id = ?",
            (artist_id,),
        )
        tracks = cursor.fetchall()

    unresolved = []
    for track in tracks:
        fp = track["file_path"]
        if track["status"] == "completed" and (not fp or not os.path.exists(fp)):
            unresolved.append(track["query"])
    if unresolved:
        raise RuntimeError(
            f"Playlist has {len(unresolved)} completed track(s) without valid paths; "
            "run sync/export first."
        )

    removed_audio = 0
    removed_lrc = 0
    for filename in os.listdir(playlist_dir):
        full = os.path.join(playlist_dir, filename)
        if not os.path.isfile(full):
            continue
        if filename.lower().endswith(".m4a"):
            if not dry_run:
                os.remove(full)
            removed_audio += 1
            lrc = os.path.splitext(full)[0] + ".lrc"
            if os.path.exists(lrc):
                if not dry_run:
                    os.remove(lrc)
                removed_lrc += 1

    return {
        "removed_audio": removed_audio,
        "removed_lrc": removed_lrc,
        "dry_run": dry_run,
    }


def repair_collection_paths(name, is_playlist=False, dry_run=False):
    """Rename completed tracks to canonical titles and refresh DB file_path values.

    Only files inside the target collection directory are renamed. Other hardlinks
    (e.g. playlist copies of an artist file) keep their paths until repaired separately.
    """
    from music_manager.metadata import resolve_itunes_metadata, resolve_canonical_title

    init_db()
    collection_dir = get_collection_dir(name, is_playlist=is_playlist)
    if not os.path.isdir(collection_dir):
        raise FileNotFoundError(f"Collection directory not found: {collection_dir}")

    results = {
        "renamed": 0,
        "db_updated": 0,
        "unchanged": 0,
        "skipped": 0,
        "failed": [],
    }

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id FROM artists WHERE name = ? AND is_playlist = ?",
            (name, 1 if is_playlist else 0),
        )
        row = cursor.fetchone()
        if not row:
            raise LookupError(f"Collection '{name}' not found in the database.")
        artist_id = row["id"]

        cursor.execute(
            "SELECT id, query, title, album, file_path, status FROM tracks WHERE artist_id = ?",
            (artist_id,),
        )
        tracks = cursor.fetchall()

        with conn:
            for track in tracks:
                if track["status"] != "completed":
                    results["skipped"] += 1
                    continue

                query = track["query"]
                title = track["title"]
                album = track["album"]
                artist, parsed_title = parse_track_query(query)
                lookup_title = parsed_title or title

                try:
                    match = resolve_itunes_metadata(artist, lookup_title, album)
                except Exception:
                    match = None

                if match:
                    canonical_title = resolve_canonical_title(match["trackName"], lookup_title)
                else:
                    canonical_title = lookup_title

                expected_path = os.path.join(
                    collection_dir,
                    f"{sanitize_filename(canonical_title)}.m4a",
                )
                current_path = track["file_path"]

                if (
                    current_path
                    and os.path.abspath(current_path) == os.path.abspath(expected_path)
                    and os.path.exists(expected_path)
                ):
                    results["unchanged"] += 1
                    continue

                source_path = _resolve_source_audio_path(
                    collection_dir, current_path, query, lookup_title
                )
                if not source_path:
                    results["failed"].append(
                        {"query": query, "reason": "no audio file found in collection folder"}
                    )
                    continue

                # Reference-only playlists may point to canonical artist files.
                # Never rename/move external files from playlist repair.
                if is_playlist and not _path_within_dir(source_path, collection_dir):
                    if current_path != source_path and not dry_run:
                        conn.execute(
                            "UPDATE tracks SET file_path = ? WHERE id = ?",
                            (source_path, track["id"]),
                        )
                        results["db_updated"] += 1
                    results["unchanged"] += 1
                    continue

                if os.path.abspath(source_path) != os.path.abspath(expected_path):
                    if not dry_run:
                        _rename_track_files(source_path, expected_path)
                    results["renamed"] += 1
                elif os.path.abspath(source_path) == os.path.abspath(expected_path):
                    results["unchanged"] += 1

                if current_path != expected_path:
                    if not dry_run:
                        conn.execute(
                            "UPDATE tracks SET file_path = ? WHERE id = ?",
                            (expected_path, track["id"]),
                        )
                    results["db_updated"] += 1

    return results


def _tracks_match_selection(track, track_fragments, all_tracks=False, failed_only=False):
    if failed_only:
        return track["status"] == "failed"
    if all_tracks:
        return True
    if not track_fragments:
        return False
    title_lower = track["title"].lower()
    query_lower = track["query"].lower()
    return any(
        fragment.lower() in title_lower or fragment.lower() in query_lower
        for fragment in track_fragments
    )


def _resolve_sidecar_lrc_path(collection_dir, file_path, query, title):
    """Return .lrc path beside the track's audio file, if it exists."""
    audio_path = _resolve_source_audio_path(collection_dir, file_path, query, title)
    if not audio_path:
        return None
    lrc_path = os.path.splitext(audio_path)[0] + ".lrc"
    if os.path.isfile(lrc_path):
        return lrc_path
    return None


def _romanize_one_lrc(
    lrc_path,
    *,
    method="rules",
    dry_run=False,
    backup=False,
    informal_hindi=True,
):
    """Romanize one .lrc file. Returns outcome dict."""
    from music_manager.lyrics_romanize import (
        has_ai_romanization_marker,
        lrc_needs_romanization,
        romanize_lrc_file,
    )

    try:
        with open(lrc_path, encoding="utf-8") as handle:
            original = handle.read()
    except OSError as exc:
        return {
            "lrc_path": lrc_path,
            "ok": False,
            "reason": str(exc),
            "modified": False,
            "skipped": None,
        }

    if has_ai_romanization_marker(original):
        return {
            "lrc_path": lrc_path,
            "ok": True,
            "reason": None,
            "modified": False,
            "skipped": "already_ai_marked",
        }

    if not lrc_needs_romanization(original):
        return {
            "lrc_path": lrc_path,
            "ok": True,
            "reason": None,
            "modified": False,
            "skipped": "below_indic_threshold",
        }

    if dry_run:
        preview = romanize_lrc_file(
            lrc_path, dry_run=True, informal_hindi=informal_hindi
        )
        return {
            "lrc_path": lrc_path,
            "ok": True,
            "reason": None,
            "modified": preview.get("modified", False),
            "skipped": None,
            "changed_lines": preview.get("changed_lines", 0),
        }

    if backup:
        backup_path = lrc_path + ".bak"
        if not os.path.exists(backup_path):
            import shutil

            shutil.copy2(lrc_path, backup_path)

    if method == "ai":
        from music_manager.lyrics_romanize_ai import romanize_lrc_file_ai

        result = romanize_lrc_file_ai(lrc_path, dry_run=False)
        if result.get("skipped"):
            return {
                "lrc_path": lrc_path,
                "ok": True,
                "reason": None,
                "modified": False,
                "skipped": result["skipped"],
            }
        return {
            "lrc_path": lrc_path,
            "ok": True,
            "reason": None,
            "modified": result.get("modified", False),
            "skipped": None,
            "changed_lines": result.get("changed_lines", 0),
        }

    result = romanize_lrc_file(
        lrc_path, in_place=True, dry_run=False, informal_hindi=informal_hindi
    )
    return {
        "lrc_path": lrc_path,
        "ok": True,
        "reason": None,
        "modified": result.get("modified", False),
        "skipped": None,
        "changed_lines": result.get("changed_lines", 0),
    }


def romanize_collection_lrc(
    name,
    is_playlist=False,
    track_fragments=None,
    all_tracks=False,
    method="rules",
    dry_run=False,
    backup=False,
    informal_hindi=True,
    progress_callback=None,
    threads=1,
):
    """Romanize sidecar .lrc files for tracks in a collection.

    method: 'rules' (Aksharamukha/indic, offline) or 'ai' (Gemma via GEMINI_API_KEY).
    progress_callback(current, total, label, event) — events: init, start, success, fail, skip
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import threading

    def _report(current, total, label, event):
        if progress_callback:
            progress_callback(current, total, label, event)

    init_db()
    collection_dir = get_collection_dir(name, is_playlist=is_playlist)
    if not os.path.isdir(collection_dir):
        raise FileNotFoundError(f"Collection directory not found: {collection_dir}")

    results = {
        "selected": 0,
        "romanized": 0,
        "skipped": 0,
        "no_lrc": 0,
        "failed": [],
    }

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id FROM artists WHERE name = ? AND is_playlist = ?",
            (name, 1 if is_playlist else 0),
        )
        row = cursor.fetchone()
        if not row:
            raise LookupError(f"Collection '{name}' not found in the database.")

        cursor.execute(
            "SELECT id, query, title, album, file_path, status FROM tracks WHERE artist_id = ?",
            (row["id"],),
        )
        tracks = cursor.fetchall()

    selected = [
        t for t in tracks
        if _tracks_match_selection(t, track_fragments, all_tracks)
    ]
    results["selected"] = len(selected)

    jobs: list[tuple[dict, str | None]] = []
    for track in selected:
        lrc_path = _resolve_sidecar_lrc_path(
            collection_dir, track["file_path"], track["query"], track["title"]
        )
        jobs.append((track, lrc_path))

    total = len(jobs)
    _report(0, total, "", "init")

    def _process(job):
        track, lrc_path = job
        label = track["query"]
        if not lrc_path:
            return {
                "query": label,
                "ok": True,
                "event": "skip",
                "skip_reason": "no_lrc",
                "modified": False,
            }
        try:
            outcome = _romanize_one_lrc(
                lrc_path,
                method=method,
                dry_run=dry_run,
                backup=backup,
                informal_hindi=informal_hindi,
            )
        except Exception as exc:
            return {
                "query": label,
                "ok": False,
                "event": "fail",
                "reason": str(exc),
                "modified": False,
            }
        if outcome.get("skipped"):
            return {
                "query": label,
                "ok": True,
                "event": "skip",
                "skip_reason": outcome["skipped"],
                "modified": False,
            }
        if outcome.get("modified"):
            return {
                "query": label,
                "ok": True,
                "event": "success",
                "modified": True,
            }
        return {
            "query": label,
            "ok": True,
            "event": "skip",
            "skip_reason": "unchanged",
            "modified": False,
        }

    workers = max(1, threads)
    use_parallel = workers > 1 and method == "rules" and not dry_run and total > 1

    if not use_parallel:
        for index, job in enumerate(jobs, 1):
            track, lrc_path = job
            _report(index, total, track["query"], "start")
            item = _process(job)
            if item["event"] == "fail":
                results["failed"].append(
                    {"query": item["query"], "reason": item.get("reason", "unknown")}
                )
                _report(index, total, item["query"], "fail")
            elif item.get("skip_reason") == "no_lrc":
                results["no_lrc"] += 1
                _report(index, total, item["query"], "skip")
            elif item.get("skip_reason"):
                results["skipped"] += 1
                _report(index, total, item["query"], "skip")
            elif item.get("modified"):
                results["romanized"] += 1
                _report(index, total, item["query"], "success")
            else:
                results["skipped"] += 1
                _report(index, total, item["query"], "skip")
        return results

    progress_lock = threading.Lock()
    completed = 0

    def _handle(item):
        nonlocal completed
        with progress_lock:
            completed += 1
            idx = completed
        if item["event"] == "fail":
            with progress_lock:
                results["failed"].append(
                    {"query": item["query"], "reason": item.get("reason", "unknown")}
                )
            _report(idx, total, item["query"], "fail")
        elif item.get("skip_reason") == "no_lrc":
            with progress_lock:
                results["no_lrc"] += 1
            _report(idx, total, item["query"], "skip")
        elif item.get("modified"):
            with progress_lock:
                results["romanized"] += 1
            _report(idx, total, item["query"], "success")
        else:
            with progress_lock:
                results["skipped"] += 1
            _report(idx, total, item["query"], "skip")

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(_process, job) for job in jobs]
        for future in as_completed(futures):
            _handle(future.result())

    return results


def _reembed_one_track(track, collection_dir, dry_run):
    """Embed a single track; returns a result dict (no DB writes)."""
    from music_manager.metadata import embed_m4a_metadata, parse_track_query

    query = track["query"]
    title = track["title"]
    album = track["album"]
    artist, parsed_title = parse_track_query(query)
    lookup_title = parsed_title or title

    source_path = _resolve_source_audio_path(
        collection_dir, track["file_path"], query, lookup_title
    )
    if not source_path:
        return {
            "track_id": track["id"],
            "query": query,
            "ok": False,
            "reason": "no audio file found in collection folder",
            "final_path": None,
        }

    if dry_run:
        return {
            "track_id": track["id"],
            "query": query,
            "ok": True,
            "reason": None,
            "final_path": source_path,
        }

    try:
        success, final_path = embed_m4a_metadata(
            source_path, artist, lookup_title, album=album
        )
    except Exception as exc:
        return {
            "track_id": track["id"],
            "query": query,
            "ok": False,
            "reason": str(exc),
            "final_path": None,
        }

    if not success:
        return {
            "track_id": track["id"],
            "query": query,
            "ok": False,
            "reason": f"No iTunes metadata match found for '{query}'",
            "final_path": None,
        }

    return {
        "track_id": track["id"],
        "query": query,
        "ok": True,
        "reason": None,
        "final_path": final_path,
    }


def _apply_reembed_result(result):
    """Persist one re-embed outcome to the database."""
    with get_db_connection() as conn:
        with conn:
            if result["ok"]:
                conn.execute(
                    "UPDATE tracks SET status = 'completed', file_path = ?, failure_reason = NULL, last_attempt = CURRENT_TIMESTAMP WHERE id = ?",
                    (result["final_path"], result["track_id"]),
                )
            else:
                conn.execute(
                    "UPDATE tracks SET status = 'failed', failure_reason = ?, last_attempt = CURRENT_TIMESTAMP WHERE id = ?",
                    (result["reason"], result["track_id"]),
                )


def reembed_collection(
    name,
    is_playlist=False,
    track_fragments=None,
    all_tracks=False,
    failed_only=False,
    dry_run=False,
    progress_callback=None,
    threads=1,
):
    """Re-fetch iTunes metadata and embed tags into existing audio files.

    Works on any track status (completed, pending, failed) as long as an audio
    file exists in the collection folder. Uses the artist from each track query,
    not the collection folder name.

    progress_callback(current, total, query, event) is optional. Events:
      init, start, success, fail
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import threading

    def _report(current, total, query, event):
        if progress_callback:
            progress_callback(current, total, query, event)

    init_db()
    collection_dir = get_collection_dir(name, is_playlist=is_playlist)
    if not os.path.isdir(collection_dir):
        raise FileNotFoundError(f"Collection directory not found: {collection_dir}")

    results = {
        "embedded": 0,
        "failed": [],
        "selected": 0,
    }

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id FROM artists WHERE name = ? AND is_playlist = ?",
            (name, 1 if is_playlist else 0),
        )
        row = cursor.fetchone()
        if not row:
            raise LookupError(f"Collection '{name}' not found in the database.")

        cursor.execute(
            "SELECT id, query, title, album, file_path, status FROM tracks WHERE artist_id = ?",
            (row["id"],),
        )
        tracks = cursor.fetchall()

    selected = [
        track for track in tracks
        if _tracks_match_selection(track, track_fragments, all_tracks, failed_only=failed_only)
    ]
    results["selected"] = len(selected)
    total = len(selected)
    _report(0, total, "", "init")

    workers = max(1, threads)
    use_parallel = workers > 1 and not dry_run and total > 1

    if not use_parallel:
        for index, track in enumerate(selected, 1):
            _report(index, total, track["query"], "start")
            outcome = _reembed_one_track(track, collection_dir, dry_run)
            if outcome["ok"]:
                results["embedded"] += 1
                if not dry_run:
                    _apply_reembed_result(outcome)
                _report(index, total, outcome["query"], "success")
            else:
                results["failed"].append(
                    {"query": outcome["query"], "reason": outcome["reason"]}
                )
                if not dry_run:
                    _apply_reembed_result(outcome)
                _report(index, total, outcome["query"], "fail")
        return results

    progress_lock = threading.Lock()
    completed = 0

    def _handle_outcome(outcome):
        nonlocal completed
        if not dry_run:
            _apply_reembed_result(outcome)
        with progress_lock:
            completed += 1
            if outcome["ok"]:
                results["embedded"] += 1
            else:
                results["failed"].append(
                    {"query": outcome["query"], "reason": outcome["reason"]}
                )
            _report(completed, total, outcome["query"], "success" if outcome["ok"] else "fail")

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [
            executor.submit(_reembed_one_track, track, collection_dir, dry_run)
            for track in selected
        ]
        for future in as_completed(futures):
            _handle_outcome(future.result())

    return results
