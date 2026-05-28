import sqlite3

import pytest

from music_manager.admin_db import (
    AdminDbError,
    DependencyError,
    SchemaGuardError,
    execute_plan,
    inspect,
    plan_remove_collection,
    plan_remove_tracks,
    plan_resolve_duplicate_name,
    remove_collection,
    resolve_duplicate_name,
    validate_schema,
)


def _make_db(path):
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE artists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            sanitized_name TEXT NOT NULL,
            is_playlist INTEGER DEFAULT 0
        );
        CREATE TABLE tracks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            artist_id INTEGER NOT NULL,
            spotify_uri TEXT UNIQUE,
            query TEXT NOT NULL,
            title TEXT NOT NULL,
            status TEXT NOT NULL,
            file_path TEXT,
            FOREIGN KEY (artist_id) REFERENCES artists(id) ON DELETE CASCADE
        );
        """
    )
    conn.execute(
        "INSERT INTO artists (name, sanitized_name, is_playlist) VALUES ('chill', 'chill', 0)"
    )
    conn.execute(
        "INSERT INTO artists (name, sanitized_name, is_playlist) VALUES ('chill', 'chill', 1)"
    )
    conn.execute(
        "INSERT INTO tracks (artist_id, query, title, status) VALUES (2, 'A - B', 'B', 'pending')"
    )
    conn.commit()
    return conn


def test_validate_schema_rejects_extra_table(tmp_path):
    conn = _make_db(tmp_path / "a.db")
    conn.execute("CREATE TABLE evil (id INTEGER)")
    with pytest.raises(SchemaGuardError, match="Unexpected table"):
        validate_schema(conn)


def test_inspect_finds_duplicates(tmp_path):
    conn = _make_db(tmp_path / "b.db")
    report = inspect(conn)
    assert "chill" in report.duplicate_names
    assert len(report.duplicate_names["chill"]) == 2


def test_remove_collection_requires_cascade_when_tracks_exist(tmp_path):
    conn = _make_db(tmp_path / "c.db")
    with pytest.raises(DependencyError, match="track"):
        plan_remove_collection(conn, 2, cascade_tracks=False)


def test_remove_collection_dry_run_vs_apply(tmp_path, monkeypatch):
    db = tmp_path / "d.db"
    conn = _make_db(db)
    monkeypatch.setattr("music_manager.admin_db.get_db_connection", lambda: _ctx(conn))
    monkeypatch.setattr("music_manager.database.DB_PATH", str(db))

    plan, result = remove_collection("chill", is_playlist=True, cascade_tracks=True, apply=False)
    assert result["applied"] is False
    assert conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0] == 1

    plan, result = remove_collection("chill", is_playlist=True, cascade_tracks=True, apply=True)
    assert result["applied"] is True
    assert conn.execute("SELECT COUNT(*) FROM tracks WHERE artist_id=2").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM artists WHERE id=2").fetchone()[0] == 0


def test_resolve_duplicate_keeps_playlist(tmp_path, monkeypatch):
    db = tmp_path / "e.db"
    conn = _make_db(db)
    monkeypatch.setattr("music_manager.admin_db.get_db_connection", lambda: _ctx(conn))
    monkeypatch.setattr("music_manager.database.DB_PATH", str(db))

    plan, result = resolve_duplicate_name(
        "chill", keep_playlist=True, cascade_tracks=True, apply=True
    )
    assert result["applied"] is True
    rows = conn.execute("SELECT id, is_playlist FROM artists WHERE name='chill'").fetchall()
    assert len(rows) == 1
    assert rows[0]["is_playlist"] == 1


def test_forbidden_sql_in_plan():
    from music_manager.admin_db import PlanStep

    with pytest.raises(SchemaGuardError):
        PlanStep("bad", "DROP TABLE artists", ())


class _ctx:
    def __init__(self, conn):
        self._conn = conn

    def __enter__(self):
        return self._conn

    def __exit__(self, *args):
        pass
