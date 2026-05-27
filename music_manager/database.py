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
