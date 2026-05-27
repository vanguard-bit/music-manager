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

