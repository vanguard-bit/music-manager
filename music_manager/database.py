import os
import sqlite3
import re
import csv
import glob
from contextlib import contextmanager
from music_manager.config import DB_PATH, MUSIC_DIR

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
    """Checks if collection exists in artists table; if not, inserts it with correct is_playlist flag."""
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM artists WHERE name = ?", (name,))
    row = cursor.fetchone()
    if row:
        return row["id"]
    sanitized = sanitize_artist_name(name)
    cursor.execute(
        "INSERT INTO artists (name, sanitized_name, is_playlist) VALUES (?, ?, ?)",
        (name, sanitized, 1 if is_playlist else 0)
    )
    return cursor.lastrowid

def get_or_create_artist(conn, name):
    """Legacy wrapper for backwards-compatibility."""
    return get_or_create_collection(conn, name, is_playlist=False)

def upsert_track(conn, artist_id, spotify_uri, query, title, status, file_path=None):
    cursor = conn.cursor()
    if spotify_uri:
        cursor.execute("SELECT id FROM tracks WHERE spotify_uri = ?", (spotify_uri,))
        row = cursor.fetchone()
        if row:
            cursor.execute(
                "UPDATE tracks SET status = ?, file_path = ?, spotify_uri = ? WHERE id = ?",
                (status, file_path, spotify_uri, row["id"])
            )
            return row["id"]
    
    cursor.execute("SELECT id FROM tracks WHERE artist_id = ? AND query = ?", (artist_id, query))
    row = cursor.fetchone()
    if row:
        cursor.execute(
            "UPDATE tracks SET status = ?, file_path = ?, spotify_uri = COALESCE(?, spotify_uri) WHERE id = ?",
            (status, file_path, spotify_uri, row["id"])
        )
        return row["id"]
    else:
        cursor.execute(
            "INSERT INTO tracks (artist_id, spotify_uri, query, title, status, file_path) VALUES (?, ?, ?, ?, ?, ?)",
            (artist_id, spotify_uri, query, title, status, file_path)
        )
        return cursor.lastrowid

def get_pending_tracks(conn, artist_id):
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM tracks WHERE artist_id = ? AND status != 'completed'", (artist_id,))
    return [dict(row) for row in cursor.fetchall()]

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

def extract_tracks_from_csv(csv_path):
    tracks = []
    try:
        with open(csv_path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            headers = reader.fieldnames
            if not headers:
                return []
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
                        tracks.append(f"{artist_name.strip()} - {track_name.strip()}")
            else:
                f.seek(0)
                next(f)
                fallback_reader = csv.reader(f)
                for row in fallback_reader:
                    if len(row) > 3:
                        tracks.append(f"{row[3].strip()} - {row[1].strip()}")
    except Exception:
        pass
    return tracks

def load_collection_tracklist(name, is_playlist=False):
    """Load raw track entries from the collection's CSV or tracks.txt file."""
    artist_dir = get_collection_dir(name, is_playlist=is_playlist)

    tracks = []
    csv_files = glob.glob(os.path.join(artist_dir, "*.csv"))
    if csv_files:
        tracks = extract_tracks_from_csv(csv_files[0])

    if not tracks:
        tracks_file = os.path.join(artist_dir, "tracks.txt")
        if os.path.exists(tracks_file):
            with open(tracks_file, "r", encoding="utf-8") as f:
                tracks = [line.strip() for line in f if line.strip()]

    return tracks


def find_tracklist_duplicates(tracks):
    """Return entries that appear more than once, preserving first-seen order."""
    counts = {}
    order = []
    for track in tracks:
        if track not in counts:
            counts[track] = 0
            order.append(track)
        counts[track] += 1
    return [
        {"query": track, "count": counts[track]}
        for track in order
        if counts[track] > 1
    ]


def dedupe_tracklist_preserve_order(tracks):
    seen = set()
    deduped = []
    for track in tracks:
        if track not in seen:
            seen.add(track)
            deduped.append(track)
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
    tracklist_set = set(tracks)

    # Cache files on disk once to avoid O(N^2) listdirs
    files_in_dir = os.listdir(artist_dir) if os.path.exists(artist_dir) else []
    files_lower_map = {f.lower(): f for f in files_in_dir}

    removed = 0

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
                            if os.path.exists(fp):
                                try:
                                    os.remove(fp)
                                except Exception:
                                    pass
                            lrc = os.path.splitext(fp)[0] + ".lrc"
                            if os.path.exists(lrc):
                                try:
                                    os.remove(lrc)
                                except Exception:
                                    pass
                    conn.executemany(
                        "DELETE FROM tracks WHERE id = ?",
                        [(row["id"],) for row in stale_to_delete],
                    )
                    removed = len(stale_to_delete)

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
            for track in tracks:
                artist, title = parse_track_query(track)
                output_stem = sanitize_filename(title or track)
                expected_name = f"{output_stem}.m4a"

                file_path = None
                status = "pending"

                # Fast O(1) checks on cached file names
                if expected_name.lower() in files_lower_map:
                    status = "completed"
                    file_path = os.path.join(artist_dir, files_lower_map[expected_name.lower()])
                else:
                    sanitized_title = sanitize_filename(title).lower()
                    # Ignore generic fallback "track" to avoid false matches
                    if sanitized_title != "track":
                        for f_lower, f_original in files_lower_map.items():
                            if f_lower.endswith(".m4a") and sanitized_title in f_lower:
                                status = "completed"
                                file_path = os.path.join(artist_dir, f_original)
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
                    existing = existing_rows.get(track)
                    if (
                        existing
                        and existing["status"] == "completed"
                        and existing["file_path"]
                        and os.path.exists(existing["file_path"])
                    ):
                        status = "completed"
                        file_path = existing["file_path"]

                upsert_track(conn, artist_id, None, track, title, status, file_path)

    return {
        "upserted": len(tracks),
        "removed": removed,
        "raw_count": len(raw_tracks),
        "duplicates": duplicates,
    }

def bootstrap_artist(artist_name, sync_delete=False):
    """Legacy wrapper for backwards-compatibility."""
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


def repair_collection_paths(name, is_playlist=False, dry_run=False):
    """Rename completed tracks to canonical titles and refresh DB file_path values.

    Only files inside the target collection directory are renamed. Other hardlinks
    (e.g. playlist copies of an artist file) keep their paths until repaired separately.
    """
    from music_manager.metadata import search_itunes, resolve_canonical_title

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
            "SELECT id, query, title, file_path, status FROM tracks WHERE artist_id = ?",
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
                artist, parsed_title = parse_track_query(query)
                lookup_title = parsed_title or title

                try:
                    match = search_itunes(artist, lookup_title)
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
