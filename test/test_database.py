import os
import sqlite3
from unittest.mock import patch
import pytest

def test_init_db(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"
    
    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):
         
        from music_manager.database import init_db, get_db_connection
        init_db()
        
        # Check if the tables exist
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
            tables = [row["name"] for row in cursor.fetchall()]
            assert "artists" in tables
            assert "tracks" in tables

def test_crud_helpers(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"
    
    with patch("music_manager.database.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.database.DB_PATH", str(test_db_path)), \
         patch("music_manager.config.MUSIC_DIR", str(test_music_dir)), \
         patch("music_manager.config.DB_PATH", str(test_db_path)):
        
        from music_manager.database import init_db, get_db_connection, get_or_create_artist, upsert_track, get_pending_tracks
        init_db()
        
        with get_db_connection() as conn:
            # Get or create artist
            artist_id = get_or_create_artist(conn, "Lana Del Rey")
            assert artist_id == 1
            
            # Try getting the same artist again
            artist_id_again = get_or_create_artist(conn, "Lana Del Rey")
            assert artist_id_again == 1
            
            # Upsert a pending track
            track_id = upsert_track(conn, artist_id, "spotify:track:123", "Lana Del Rey - Born To Die", "Born To Die", "pending")
            assert track_id == 1
            
            # Get pending tracks
            pending = get_pending_tracks(conn, artist_id)
            assert len(pending) == 1
            assert pending[0]["spotify_uri"] == "spotify:track:123"
            assert pending[0]["status"] == "pending"
            
            # Update the track status to completed
            upsert_track(conn, artist_id, "spotify:track:123", "Lana Del Rey - Born To Die", "Born To Die", "completed", "/path/to/Born To Die.m4a")
            
            # Pending tracks should now be empty
            pending_after = get_pending_tracks(conn, artist_id)
            assert len(pending_after) == 0

