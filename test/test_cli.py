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
        for cmd in (
            "sync", "bootstrap", "status", "list", "remove", "delete",
            "repair-paths", "repair-lyrics", "re-embed", "romanize-lrc", "romanize-embed",
            "export-m3u", "cleanup-playlist-links", "pull-playlist",
        ):
            extra = ["ArtistName"]
            if cmd == "list":
                extra = []
            elif cmd == "romanize-embed":
                extra = ["--dry-run"]
            elif cmd in ("re-embed", "repair-lyrics", "romanize-lrc"):
                extra = ["ArtistName", "--all"]
            elif cmd in ("remove", "delete"):
                extra = ["ArtistName", "--all"]
            elif cmd == "export-m3u":
                extra = ["PlaylistName"]
            elif cmd == "cleanup-playlist-links":
                extra = ["PlaylistName", "--dry-run"]
            elif cmd == "pull-playlist":
                extra = [
                    "PlaylistName",
                    "--url", "https://open.spotify.com/playlist/example",
                    "--browser", "firefox",
                ]
            args = p.parse_args([cmd] + extra)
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

    def test_remove_and_delete_parsing(self):
        from music_manager.cli import build_parser
        p = build_parser()
        
        # Test remove command options
        args = p.parse_args(["remove", "ArtistName", "--failed"])
        assert args.command == "remove"
        assert args.artist == "ArtistName"
        assert args.failed is True
        
        args = p.parse_args(["remove", "ArtistName", "--track", "Feather", "-p"])
        assert args.playlist is True
        assert args.track == "Feather"
        
        # Test delete command options
        args = p.parse_args(["delete", "ArtistName", "--all"])
        assert args.command == "delete"
        assert args.artist == "ArtistName"
        assert args.all is True
        
        args = p.parse_args(["delete", "ArtistName", "--track", "Feather", "-p"])
        assert args.playlist is True
        assert args.track == "Feather"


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

    def test_status_shows_tracklist_duplicates(self, tmp_path, monkeypatch, capsys):
        music_dir = tmp_path / "music"
        music_dir.mkdir()
        db_path = music_dir / "music_manager.db"
        _init_test_db(db_path, monkeypatch)

        import music_manager.config as cfg
        import music_manager.database as db_mod
        monkeypatch.setattr(cfg, "MUSIC_DIR", str(music_dir))
        monkeypatch.setattr(db_mod, "MUSIC_DIR", str(music_dir))

        artist_dir = music_dir / "artist" / "Dup Artist"
        artist_dir.mkdir(parents=True)
        (artist_dir / "tracks.txt").write_text(
            "Dup Artist - Song A\n"
            "Dup Artist - Song B\n"
            "Dup Artist - Song A\n"
        )

        with db_mod.get_db_connection() as conn:
            with conn:
                aid = db_mod.get_or_create_artist(conn, "Dup Artist")
                db_mod.upsert_track(conn, aid, None, "Dup Artist - Song A", "Song A", "completed")
                db_mod.upsert_track(conn, aid, None, "Dup Artist - Song B", "Song B", "pending")

        from music_manager.cli import build_parser, cmd_status
        args = build_parser().parse_args(["status", "Dup Artist"])
        cmd_status(args)

        output = capsys.readouterr().out
        assert "duplicate row(s) in tracklist" in output
        assert "Dup Artist - Song A" in output
        assert "×2" in output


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


# ─────────────────────────────────────────────────────────────────────────────
# cmd_remove and cmd_delete tests
# ─────────────────────────────────────────────────────────────────────────────

class TestCmdRemoveAndDelete:
    def test_remove_leaves_files_untouched(self, tmp_path, monkeypatch):
        import os
        _init_test_db(tmp_path / "music_manager.db", monkeypatch)
        import music_manager.database as db_mod
        
        # Create physical files on disk
        song_dir = tmp_path / "Born Artist"
        song_dir.mkdir()
        m4a_file = song_dir / "Born To Die.m4a"
        lrc_file = song_dir / "Born To Die.lrc"
        m4a_file.write_text("dummy audio content")
        lrc_file.write_text("dummy lyrics content")
        
        # Populate database entry
        with db_mod.get_db_connection() as conn:
            with conn:
                aid = db_mod.get_or_create_artist(conn, "Born Artist")
                db_mod.upsert_track(
                    conn,
                    aid,
                    "spotify:uri:borntodie",
                    "Born Artist - Born To Die",
                    "Born To Die",
                    "completed",
                    file_path=str(m4a_file)
                )

        from music_manager.cli import build_parser, cmd_remove
        
        # Verify both files are on disk and 1 track in DB
        assert m4a_file.exists()
        assert lrc_file.exists()
        with db_mod.get_db_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0] == 1
            
        # Run remove command with --all
        args = build_parser().parse_args(["remove", "Born Artist", "--all"])
        cmd_remove(args)
        
        # Verify track is removed from DB
        with db_mod.get_db_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0] == 0
            
        # Verify physical files STILL exist!
        assert m4a_file.exists()
        assert lrc_file.exists()

    def test_delete_purges_files_and_db(self, tmp_path, monkeypatch):
        import os
        _init_test_db(tmp_path / "music_manager.db", monkeypatch)
        import music_manager.database as db_mod
        
        # Create physical files on disk
        song_dir = tmp_path / "Born Artist"
        song_dir.mkdir()
        m4a_file = song_dir / "Born To Die.m4a"
        lrc_file = song_dir / "Born To Die.lrc"
        m4a_file.write_text("dummy audio content")
        lrc_file.write_text("dummy lyrics content")
        
        # Populate database entry
        with db_mod.get_db_connection() as conn:
            with conn:
                aid = db_mod.get_or_create_artist(conn, "Born Artist")
                db_mod.upsert_track(
                    conn,
                    aid,
                    "spotify:uri:borntodie",
                    "Born Artist - Born To Die",
                    "Born To Die",
                    "completed",
                    file_path=str(m4a_file)
                )

        from music_manager.cli import build_parser, cmd_delete
        
        # Verify both files are on disk and 1 track in DB
        assert m4a_file.exists()
        assert lrc_file.exists()
        
        # Run delete command with --all
        args = build_parser().parse_args(["delete", "Born Artist", "--all"])
        cmd_delete(args)
        
        # Verify track is removed from DB
        with db_mod.get_db_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0] == 0
            
        # Verify physical files are DELETED!
        assert not m4a_file.exists()
        assert not lrc_file.exists()

    def test_remove_failed_leaves_files_untouched(self, tmp_path, monkeypatch):
        import os
        _init_test_db(tmp_path / "music_manager.db", monkeypatch)
        import music_manager.database as db_mod
        
        song_dir = tmp_path / "Failed Artist"
        song_dir.mkdir()
        failed_m4a = song_dir / "Failed Song.m4a"
        failed_lrc = song_dir / "Failed Song.lrc"
        failed_m4a.write_text("partial download")
        failed_lrc.write_text("partial lyrics")
        
        with db_mod.get_db_connection() as conn:
            with conn:
                aid = db_mod.get_or_create_artist(conn, "Failed Artist")
                db_mod.upsert_track(
                    conn,
                    aid,
                    "spotify:uri:failed",
                    "Failed Artist - Failed Song",
                    "Failed Song",
                    "failed",
                    file_path=str(failed_m4a)
                )

        from music_manager.cli import build_parser, cmd_remove
        
        args = build_parser().parse_args(["remove", "Failed Artist", "--failed"])
        cmd_remove(args)
        
        # Verify DB entry gone
        with db_mod.get_db_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM tracks WHERE status = 'failed'").fetchone()[0] == 0
            
        # Verify files STILL exist
        assert failed_m4a.exists()
        assert failed_lrc.exists()

    def test_delete_failed_purges_files(self, tmp_path, monkeypatch):
        import os
        _init_test_db(tmp_path / "music_manager.db", monkeypatch)
        import music_manager.database as db_mod
        
        song_dir = tmp_path / "Failed Artist"
        song_dir.mkdir()
        failed_m4a = song_dir / "Failed Song.m4a"
        failed_lrc = song_dir / "Failed Song.lrc"
        failed_m4a.write_text("partial download")
        failed_lrc.write_text("partial lyrics")
        
        with db_mod.get_db_connection() as conn:
            with conn:
                aid = db_mod.get_or_create_artist(conn, "Failed Artist")
                db_mod.upsert_track(
                    conn,
                    aid,
                    "spotify:uri:failed",
                    "Failed Artist - Failed Song",
                    "Failed Song",
                    "failed",
                    file_path=str(failed_m4a)
                )

        from music_manager.cli import build_parser, cmd_delete
        
        args = build_parser().parse_args(["delete", "Failed Artist", "--failed"])
        cmd_delete(args)
        
        # Verify DB entry gone
        with db_mod.get_db_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM tracks WHERE status = 'failed'").fetchone()[0] == 0
            
        # Verify files are deleted
        assert not failed_m4a.exists()
        assert not failed_lrc.exists()

    def test_remove_track_leaves_other_files_untouched(self, tmp_path, monkeypatch):
        import os
        _init_test_db(tmp_path / "music_manager.db", monkeypatch)
        import music_manager.database as db_mod
        
        song_dir = tmp_path / "Mix Artist"
        song_dir.mkdir()
        song1_m4a = song_dir / "Keep.m4a"
        song2_m4a = song_dir / "Remove.m4a"
        song1_m4a.write_text("audio 1")
        song2_m4a.write_text("audio 2")
        
        with db_mod.get_db_connection() as conn:
            with conn:
                aid = db_mod.get_or_create_artist(conn, "Mix Artist")
                db_mod.upsert_track(conn, aid, "uri:keep", "Mix Artist - Keep", "Keep", "completed", file_path=str(song1_m4a))
                db_mod.upsert_track(conn, aid, "uri:remove", "Mix Artist - Remove", "Remove", "completed", file_path=str(song2_m4a))

        from music_manager.cli import build_parser, cmd_remove
        
        args = build_parser().parse_args(["remove", "Mix Artist", "--track", "remove"])
        cmd_remove(args)
        
        with db_mod.get_db_connection() as conn:
            rows = conn.execute("SELECT title FROM tracks").fetchall()
            assert len(rows) == 1
            assert rows[0]["title"] == "Keep"
            
        # Verify BOTH files still exist on disk!
        assert song1_m4a.exists()
        assert song2_m4a.exists()

    def test_delete_track_purges_from_disk(self, tmp_path, monkeypatch):
        import os
        _init_test_db(tmp_path / "music_manager.db", monkeypatch)
        import music_manager.database as db_mod
        
        song_dir = tmp_path / "Mix Artist"
        song_dir.mkdir()
        song1_m4a = song_dir / "Keep.m4a"
        song2_m4a = song_dir / "Remove.m4a"
        song1_m4a.write_text("audio 1")
        song2_m4a.write_text("audio 2")
        
        with db_mod.get_db_connection() as conn:
            with conn:
                aid = db_mod.get_or_create_artist(conn, "Mix Artist")
                db_mod.upsert_track(conn, aid, "uri:keep", "Mix Artist - Keep", "Keep", "completed", file_path=str(song1_m4a))
                db_mod.upsert_track(conn, aid, "uri:remove", "Mix Artist - Remove", "Remove", "completed", file_path=str(song2_m4a))

        from music_manager.cli import build_parser, cmd_delete
        
        args = build_parser().parse_args(["delete", "Mix Artist", "--track", "remove"])
        cmd_delete(args)
        
        with db_mod.get_db_connection() as conn:
            rows = conn.execute("SELECT title FROM tracks").fetchall()
            assert len(rows) == 1
            assert rows[0]["title"] == "Keep"
            
        # Verify "Keep" file remains, but "Remove" file is deleted!
        assert song1_m4a.exists()
        assert not song2_m4a.exists()

    def test_delete_artist_track_keeps_file_when_playlist_still_references(self, tmp_path, monkeypatch):
        _init_test_db(tmp_path / "music_manager.db", monkeypatch)
        import music_manager.database as db_mod

        artist_file = tmp_path / "shared" / "Blue Banisters.m4a"
        artist_file.parent.mkdir(parents=True, exist_ok=True)
        artist_file.write_text("audio")

        with db_mod.get_db_connection() as conn:
            with conn:
                artist_id = db_mod.get_or_create_collection(conn, "Lana Del Rey", is_playlist=False)
                playlist_id = db_mod.get_or_create_collection(conn, "current", is_playlist=True)
                db_mod.upsert_track(
                    conn, artist_id, None, "Lana Del Rey - Blue Banisters", "Blue Banisters",
                    "completed", file_path=str(artist_file)
                )
                db_mod.upsert_track(
                    conn, playlist_id, None, "Lana Del Rey - Blue Banisters", "Blue Banisters",
                    "completed", file_path=str(artist_file)
                )

        from music_manager.cli import build_parser, cmd_delete
        args = build_parser().parse_args(["delete", "Lana Del Rey", "--track", "Blue Banisters"])
        cmd_delete(args)

        # Artist row removed; playlist row still present.
        with db_mod.get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT COUNT(*) AS n FROM tracks t JOIN artists a ON t.artist_id=a.id "
                "WHERE a.name='Lana Del Rey' AND a.is_playlist=0"
            )
            assert cursor.fetchone()["n"] == 0
            cursor.execute(
                "SELECT COUNT(*) AS n FROM tracks t JOIN artists a ON t.artist_id=a.id "
                "WHERE a.name='current' AND a.is_playlist=1"
            )
            assert cursor.fetchone()["n"] == 1

        # Shared canonical file is kept because playlist still references it.
        assert artist_file.exists()


class TestCmdReembed:
    def test_reembed_parser(self):
        from music_manager.cli import build_parser

        p = build_parser()
        args = p.parse_args(["re-embed", "Lana Del Rey", "--all"])
        assert args.command == "re-embed"
        assert args.all is True
        assert args.track is None

        args = p.parse_args(["re-embed", "Lana Del Rey", "--track", "Honeymoon", "Diet Mountain Dew"])
        assert args.track == ["Honeymoon", "Diet Mountain Dew"]

        args = p.parse_args(["re-embed", "Lana Del Rey", "--all", "--threads", "5"])
        assert args.threads == 5

    def test_reembed_single_track(self, tmp_path, monkeypatch):
        music_dir = tmp_path / "music"
        music_dir.mkdir()
        db_path = music_dir / "music_manager.db"
        _init_test_db(db_path, monkeypatch)

        import music_manager.config as cfg
        import music_manager.database as db_mod
        monkeypatch.setattr(cfg, "MUSIC_DIR", str(music_dir))
        monkeypatch.setattr(db_mod, "MUSIC_DIR", str(music_dir))

        artist_dir = music_dir / "artist" / "Lana Del Rey"
        artist_dir.mkdir(parents=True)
        audio = artist_dir / "Diet Mountain Dew.m4a"
        audio.write_bytes(b"\x00" * 64)

        with db_mod.get_db_connection() as conn:
            with conn:
                aid = db_mod.get_or_create_artist(conn, "Lana Del Rey")
                db_mod.upsert_track(
                    conn,
                    aid,
                    None,
                    "Lana Del Rey - Diet Mountain Dew",
                    "Diet Mountain Dew",
                    "failed",
                    album="Born to Die",
                )

        from unittest.mock import patch
        from music_manager.cli import build_parser, cmd_reembed

        final_path = str(artist_dir / "Diet Mountain Dew.m4a")
        with patch("music_manager.metadata.embed_m4a_metadata", return_value=(True, final_path)):
            args = build_parser().parse_args(
                ["re-embed", "Lana Del Rey", "--track", "Diet Mountain Dew"]
            )
            cmd_reembed(args)

        with db_mod.get_db_connection() as conn:
            row = conn.execute(
                "SELECT status, file_path, failure_reason FROM tracks"
            ).fetchone()
            assert row["status"] == "completed"
            assert row["file_path"] == final_path
            assert row["failure_reason"] is None


class TestCmdRepairLyrics:
    def test_repair_lyrics_parser_exists(self):
        from music_manager.cli import build_parser

        parser = build_parser()
        args = parser.parse_args(["repair-lyrics", "Lana Del Rey", "--dry-run", "--all"])
        assert args.func.__name__ == "cmd_repair_lyrics"
        assert args.dry_run is True
        assert args.all is True

        args = parser.parse_args(
            ["repair-lyrics", "Lana Del Rey", "--track", "Honeymoon", "Diet Mountain Dew"]
        )
        assert args.track == ["Honeymoon", "Diet Mountain Dew"]

        args = parser.parse_args(
            ["repair-lyrics", "Lana Del Rey", "--all", "--threads", "5", "--redownload", "--asr", "--backup"]
        )
        assert args.threads == 5
        assert args.redownload is True
        assert args.asr is True
        assert args.backup is True
