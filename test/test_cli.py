"""
test/test_cli.py
================
Unit/integration tests for music_manager/cli.py.

All tests use an in-memory SQLite database to avoid side effects.
The tests patch `music_manager.config.DB_PATH` with a temp-file path
so that `get_db_connection()` connects to an isolated database.
"""
import sys
import pytest

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _init_test_db(db_path, monkeypatch):
    """Patch DB_PATH and initialise the schema, returning the path."""
    import music_manager.config as cfg
    import music_manager.database as db_mod
    monkeypatch.setattr(cfg, "DB_PATH", str(db_path))
    monkeypatch.setattr(db_mod, "DB_PATH", str(db_path))
    db_mod.init_db()
    return db_path


# ─────────────────────────────────────────────────────────────────────────────
# Parser smoke tests
# ─────────────────────────────────────────────────────────────────────────────

class TestBuildParser:
    def test_parser_created(self):
        from music_manager.cli import build_parser
        p = build_parser()
        assert p is not None

    def test_all_subcommands_recognized(self):
        from music_manager.cli import build_parser
        p = build_parser()
        for cmd in ("sync", "bootstrap", "status", "list"):
            args = p.parse_args([cmd] + (["ArtistName"] if cmd != "list" else []))
            assert args.command == cmd

    def test_sync_defaults(self):
        from music_manager.cli import build_parser
        args = build_parser().parse_args(["sync", "Test Artist"])
        assert args.artist == "Test Artist"
        assert args.threads == 3
        assert args.format == "m4a"
        assert args.cookies_from_browser is None

    def test_sync_custom_flags(self):
        from music_manager.cli import build_parser
        args = build_parser().parse_args(
            ["sync", "Test Artist", "--threads", "5", "--format", "mp3"]
        )
        assert args.threads == 5
        assert args.format == "mp3"

    def test_status_show_failed_flag(self):
        from music_manager.cli import build_parser
        args = build_parser().parse_args(["status", "Test Artist", "--show-failed"])
        assert args.show_failed is True


# ─────────────────────────────────────────────────────────────────────────────
# cmd_list
# ─────────────────────────────────────────────────────────────────────────────

class TestCmdList:
    def test_list_empty_db(self, tmp_path, monkeypatch, capsys):
        _init_test_db(tmp_path / "music_manager.db", monkeypatch)
        from music_manager.cli import build_parser, cmd_list
        args = build_parser().parse_args(["list"])
        cmd_list(args)  # should not raise

    def test_list_with_artists(self, tmp_path, monkeypatch, capsys):
        _init_test_db(tmp_path / "music_manager.db", monkeypatch)
        import music_manager.database as db_mod
        with db_mod.get_db_connection() as conn:
            with conn:
                aid = db_mod.get_or_create_artist(conn, "Neon Rain")
                db_mod.upsert_track(conn, aid, None, "Neon Rain - Pulse", "Pulse", "completed")
                db_mod.upsert_track(conn, aid, None, "Neon Rain - Echo", "Echo", "pending")

        from music_manager.cli import build_parser, cmd_list
        args = build_parser().parse_args(["list"])
        cmd_list(args)  # should print a table without raising


# ─────────────────────────────────────────────────────────────────────────────
# cmd_status
# ─────────────────────────────────────────────────────────────────────────────

class TestCmdStatus:
    def test_status_unknown_artist(self, tmp_path, monkeypatch, capsys):
        _init_test_db(tmp_path / "music_manager.db", monkeypatch)
        from music_manager.cli import build_parser, cmd_status
        args = build_parser().parse_args(["status", "Ghost Artist"])
        cmd_status(args)  # should print a warning, not raise

    def test_status_known_artist(self, tmp_path, monkeypatch, capsys):
        _init_test_db(tmp_path / "music_manager.db", monkeypatch)
        import music_manager.database as db_mod
        with db_mod.get_db_connection() as conn:
            with conn:
                aid = db_mod.get_or_create_artist(conn, "Known Artist")
                db_mod.upsert_track(conn, aid, None, "Known Artist - Track A", "Track A", "completed")
                db_mod.upsert_track(conn, aid, None, "Known Artist - Track B", "Track B", "failed")

        from music_manager.cli import build_parser, cmd_status
        args = build_parser().parse_args(["status", "Known Artist"])
        cmd_status(args)  # should print a status table without raising

    def test_status_show_failed(self, tmp_path, monkeypatch, capsys):
        _init_test_db(tmp_path / "music_manager.db", monkeypatch)
        import music_manager.database as db_mod
        with db_mod.get_db_connection() as conn:
            with conn:
                aid = db_mod.get_or_create_artist(conn, "Fail Artist")
                db_mod.upsert_track(conn, aid, None, "Fail Artist - Broken", "Broken", "failed")
                # Manually set a failure reason
                conn.execute(
                    "UPDATE tracks SET failure_reason = ? WHERE query = ?",
                    ("yt-dlp timeout", "Fail Artist - Broken"),
                )

        from music_manager.cli import build_parser, cmd_status
        args = build_parser().parse_args(["status", "Fail Artist", "--show-failed"])
        cmd_status(args)  # should render the failure detail table


# ─────────────────────────────────────────────────────────────────────────────
# cmd_sync — error path (no actual downloads triggered)
# ─────────────────────────────────────────────────────────────────────────────

class TestCmdSync:
    def test_sync_exits_nonzero_on_failure(self, tmp_path, monkeypatch):
        """cmd_sync calls sys.exit(1) when run_yt_download returns False."""
        _init_test_db(tmp_path / "music_manager.db", monkeypatch)

        # Patch run_yt_download to return False (simulate failure)
        import music_manager.downloader as dl_mod
        monkeypatch.setattr(dl_mod, "run_yt_download", lambda *a, **kw: False)
        # Also patch the import inside cli.py's cmd_sync
        import music_manager.cli as cli_mod
        import importlib
        # Re-import to pick up the patched module references isn't needed since
        # cli.py does a local import; we patch the module attribute directly.
        monkeypatch.setattr(
            "music_manager.downloader.run_yt_download",
            lambda *a, **kw: False,
        )

        from music_manager.cli import build_parser, cmd_sync
        args = build_parser().parse_args(["sync", "Any Artist"])

        with pytest.raises(SystemExit) as exc_info:
            cmd_sync(args)
        assert exc_info.value.code == 1


# ─────────────────────────────────────────────────────────────────────────────
# get_all_artist_stats (database helper)
# ─────────────────────────────────────────────────────────────────────────────

class TestGetAllArtistStats:
    def test_empty_returns_empty_list(self, tmp_path, monkeypatch):
        _init_test_db(tmp_path / "music_manager.db", monkeypatch)
        from music_manager.database import get_all_artist_stats
        assert get_all_artist_stats() == []

    def test_counts_are_correct(self, tmp_path, monkeypatch):
        _init_test_db(tmp_path / "music_manager.db", monkeypatch)
        import music_manager.database as db_mod
        with db_mod.get_db_connection() as conn:
            with conn:
                aid = db_mod.get_or_create_artist(conn, "Stats Artist")
                tracks = [
                    ("Stats Artist - Track 1", "Track 1", "completed"),
                    ("Stats Artist - Track 2", "Track 2", "completed"),
                    ("Stats Artist - Track 3", "Track 3", "pending"),
                    ("Stats Artist - Track 4", "Track 4", "failed"),
                ]
                for query, title, status in tracks:
                    db_mod.upsert_track(conn, aid, None, query, title, status)

        from music_manager.database import get_all_artist_stats
        rows = get_all_artist_stats()
        assert len(rows) == 1
        r = rows[0]
        assert r["name"] == "Stats Artist"
        assert r["completed"] == 2
        assert r["pending"] == 1
        assert r["failed"] == 1
        assert r["total"] == 4
