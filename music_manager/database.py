import os
import sqlite3
from music_manager.config import DB_PATH, MUSIC_DIR

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    from music_manager.config import setup_directories
    setup_directories()
    
    with get_db_connection() as conn:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS artists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            sanitized_name TEXT NOT NULL,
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
        conn.commit()

import re

def sanitize_artist_name(name):
    sanitized = re.sub(r'[^\w\s\-]', '_', name)
    return sanitized.strip()

def get_or_create_artist(conn, name):
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM artists WHERE name = ?", (name,))
    row = cursor.fetchone()
    if row:
        return row["id"]
    sanitized = sanitize_artist_name(name)
    cursor.execute("INSERT INTO artists (name, sanitized_name) VALUES (?, ?)", (name, sanitized))
    conn.commit()
    return cursor.lastrowid

def upsert_track(conn, artist_id, spotify_uri, query, title, status, file_path=None):
    cursor = conn.cursor()
    if spotify_uri:
        cursor.execute("SELECT id FROM tracks WHERE spotify_uri = ?", (spotify_uri,))
        row = cursor.fetchone()
        if row:
            cursor.execute(
                "UPDATE tracks SET status = ?, file_path = ? WHERE id = ?",
                (status, file_path, row["id"])
            )
            conn.commit()
            return row["id"]
    
    cursor.execute("SELECT id FROM tracks WHERE artist_id = ? AND query = ?", (artist_id, query))
    row = cursor.fetchone()
    if row:
        cursor.execute(
            "UPDATE tracks SET status = ?, file_path = ? WHERE id = ?",
            (status, file_path, row["id"])
        )
        conn.commit()
        return row["id"]
    else:
        cursor.execute(
            "INSERT INTO tracks (artist_id, spotify_uri, query, title, status, file_path) VALUES (?, ?, ?, ?, ?, ?)",
            (artist_id, spotify_uri, query, title, status, file_path)
        )
        conn.commit()
        return cursor.lastrowid

def get_pending_tracks(conn, artist_id):
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM tracks WHERE artist_id = ? AND status != 'completed'", (artist_id,))
    return [dict(row) for row in cursor.fetchall()]

import glob
import csv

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

def bootstrap_artist(artist_name):
    init_db()
    artist_dir = os.path.join(MUSIC_DIR, artist_name)
    if not os.path.exists(artist_dir):
        os.makedirs(artist_dir, exist_ok=True)

    # Extract tracks from any available CSV or tracks.txt
    tracks = []
    csv_files = glob.glob(os.path.join(artist_dir, "*.csv"))
    if csv_files:
        tracks = extract_tracks_from_csv(csv_files[0])
    else:
        tracks_file = os.path.join(artist_dir, "tracks.txt")
        if os.path.exists(tracks_file):
            with open(tracks_file, "r", encoding="utf-8") as f:
                tracks = [line.strip() for line in f if line.strip()]

    # Deduplicate tracks preserving order
    seen = set()
    deduped = []
    for t in tracks:
        if t not in seen:
            seen.add(t)
            deduped.append(t)
    tracks = deduped

    with get_db_connection() as conn:
        artist_id = get_or_create_artist(conn, artist_name)
        
        # Match files on disk
        for track in tracks:
            artist, title = parse_track_query(track)
            output_stem = sanitize_filename(title or track)
            expected_path = os.path.join(artist_dir, f"{output_stem}.m4a")
            
            file_path = None
            status = "pending"
            
            if os.path.exists(expected_path) and os.path.getsize(expected_path) > 0:
                status = "completed"
                file_path = expected_path
            else:
                # We will add an option to query iTunes later, but for bootstrapping
                # if any file matches the sanitized expected path, it is completed.
                # Let's also check if there is any file ending with .m4a that matches the title
                if os.path.exists(artist_dir):
                    for filename in os.listdir(artist_dir):
                        if filename.endswith(".m4a") and sanitize_filename(title).lower() in filename.lower():
                            status = "completed"
                            file_path = os.path.join(artist_dir, filename)
                            break
            
            upsert_track(conn, artist_id, None, track, title, status, file_path)


