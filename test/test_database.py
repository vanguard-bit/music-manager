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
