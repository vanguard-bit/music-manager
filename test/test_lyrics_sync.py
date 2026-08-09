import hashlib
import shutil
import subprocess

import pytest
from mutagen.mp4 import MP4, MP4Cover
from unittest.mock import MagicMock, patch

from music_manager.lyrics_sync import (
    _repair_one_track,
    apply_lrc_offset,
    classify_sync,
    format_lrc_timestamp,
    parse_lrc_timestamp,
    pick_lyrics_from_results,
    probe_audio_duration,
    replace_audio_keep_tags,
    shift_lrc_content,
)


def _make_silence_m4a(path, seconds=1):
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=r=44100:cl=mono",
            "-t",
            str(seconds),
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def test_parse_and_format_roundtrip():
    assert parse_lrc_timestamp("01:02.50") == 62.5
    assert format_lrc_timestamp(62.5) == "01:02.50"


def test_shift_lrc_content_drops_negative_and_keeps_meta():
    src = "[ar:Test]\n[00:02.00] hello\n[00:10.00] world\n"
    out = shift_lrc_content(src, -3.0)
    assert "[ar:Test]" in out
    assert "hello" not in out  # would be -1.0
    assert "[00:07.00] world" in out


def test_pick_lyrics_prefers_closest_duration_synced():
    results = [
        {"duration": 200, "syncedLyrics": "[00:01.00] a\n", "plainLyrics": None},
        {"duration": 180, "syncedLyrics": "[00:01.00] b\n", "plainLyrics": None},
        {"duration": 181, "plainLyrics": "plain only"},
    ]
    text, source = pick_lyrics_from_results(results, target_duration=179.0)
    assert source == "synced"
    assert text.startswith("[00:01.00] b")


def test_pick_lyrics_falls_back_first_synced_without_duration():
    results = [
        {"syncedLyrics": "[00:01.00] first\n"},
        {"duration": 180, "syncedLyrics": "[00:01.00] second\n"},
    ]
    text, source = pick_lyrics_from_results(results, target_duration=None)
    assert text.startswith("[00:01.00] first")
    assert source == "synced"


def test_classify_ok_offset_wrong_cut():
    assert classify_sync(180.0, 179.0, 5.0, 170.0)[0] == "ok"
    kind, delta = classify_sync(190.0, 180.0, 15.0, 185.0)
    assert kind == "offset"
    assert delta == 10.0
    assert classify_sync(210.0, 180.0, 30.0, 200.0)[0] == "wrong_cut"


def test_itunes_duration_seconds():
    from music_manager.lyrics_sync import itunes_duration_seconds

    assert itunes_duration_seconds({"trackTimeMillis": 210500}) == 210.5
    assert itunes_duration_seconds({}) is None


def test_probe_audio_duration_missing():
    from music_manager.lyrics_sync import probe_audio_duration

    assert probe_audio_duration("/nonexistent/x.m4a") is None


@patch("music_manager.lyrics_sync.os.path.isfile", return_value=True)
@patch("music_manager.lyrics_sync.MP4")
def test_probe_audio_duration_mutagen(mock_mp4, _isfile):
    info = MagicMock(length=123.45)
    mock_mp4.return_value = MagicMock(info=info)
    assert probe_audio_duration("/tmp/track.m4a") == 123.45


def test_apply_lrc_offset_dry_run_no_write(tmp_path):
    lrc = tmp_path / "t.lrc"
    lrc.write_text("[00:05.00] hi\n", encoding="utf-8")
    m4a = tmp_path / "t.m4a"
    new = apply_lrc_offset(str(lrc), str(m4a), -2.0, dry_run=True)
    assert "[00:03.00] hi" in new
    assert lrc.read_text(encoding="utf-8") == "[00:05.00] hi\n"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
def test_replace_audio_keep_tags(tmp_path):
    dest = tmp_path / "dest.m4a"
    src = tmp_path / "src.m4a"
    _make_silence_m4a(dest, seconds=1)
    _make_silence_m4a(src, seconds=3)

    cover = MP4Cover(b"\xff\xd8\xff fake jpeg", imageformat=MP4Cover.FORMAT_JPEG)
    dest_audio = MP4(dest)
    dest_audio["\xa9nam"] = ["Tagged Title"]
    dest_audio["covr"] = [cover]
    dest_audio.save()

    replace_audio_keep_tags(str(dest), str(src))

    result = MP4(dest)
    assert result.get("\xa9nam") == ["Tagged Title"]
    assert result.get("covr") is not None
    dur = probe_audio_duration(str(dest))
    assert dur is not None
    assert abs(dur - 3.0) < 0.5


def _patch_repair_db(tmp_path):
    test_music_dir = tmp_path / "music"
    test_db_path = test_music_dir / "music_manager.db"
    return (
        test_music_dir,
        patch("music_manager.database.MUSIC_DIR", str(test_music_dir)),
        patch("music_manager.database.DB_PATH", str(test_db_path)),
        patch("music_manager.config.MUSIC_DIR", str(test_music_dir)),
        patch("music_manager.config.DB_PATH", str(test_db_path)),
    )


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
def test_repair_collection_lyrics_offset_dry_run_and_apply(tmp_path):
    patches = _patch_repair_db(tmp_path)
    test_music_dir = patches[0]

    with patches[1], patches[2], patches[3], patches[4]:
        from music_manager.database import (
            get_db_connection,
            get_or_create_artist,
            init_db,
            upsert_track,
        )
        from music_manager.lyrics_sync import repair_collection_lyrics

        init_db()
        artist_dir = test_music_dir / "artist" / "Test Artist"
        artist_dir.mkdir(parents=True)
        m4a = artist_dir / "Song.m4a"
        lrc = artist_dir / "Song.lrc"
        _make_silence_m4a(m4a, seconds=10)
        lrc.write_text("[00:05.00] hello\n[00:08.00] world\n", encoding="utf-8")

        with get_db_connection() as conn:
            with conn:
                artist_id = get_or_create_artist(conn, "Test Artist")
                upsert_track(
                    conn,
                    artist_id,
                    None,
                    "Test Artist - Song",
                    "Song",
                    "completed",
                    str(m4a),
                )

        file_d = probe_audio_duration(str(m4a))
        assert file_d is not None

        with patch(
            "music_manager.lyrics_sync.resolve_expected_duration",
            return_value=file_d - 10,
        ):
            dry = repair_collection_lyrics("Test Artist", dry_run=True)
            assert dry["offset"] == 1
            assert dry["results"][0]["status"] == "offset"
            assert lrc.read_text(encoding="utf-8") == "[00:05.00] hello\n[00:08.00] world\n"

            applied = repair_collection_lyrics("Test Artist", dry_run=False)
            assert applied["offset"] == 1
            assert applied["results"][0]["status"] == "offset"
            assert "[00:15.00] hello" in lrc.read_text(encoding="utf-8")


def _file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _wrong_cut_repair_fixture(tmp_path):
    """30s audio vs 180s reference → wrong_cut classification."""
    test_music_dir = tmp_path / "music"
    artist_dir = test_music_dir / "artist" / "Test Artist"
    artist_dir.mkdir(parents=True)
    m4a = artist_dir / "Song.m4a"
    lrc = artist_dir / "Song.lrc"
    _make_silence_m4a(m4a, seconds=30)
    lrc_text = "[00:05.00] hello\n[00:08.00] world\n"
    lrc.write_text(lrc_text, encoding="utf-8")
    track = {
        "query": "Test Artist - Song",
        "title": "Song",
        "album": None,
        "file_path": str(m4a),
    }
    return test_music_dir, artist_dir, m4a, lrc, lrc_text, track


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
def test_repair_wrong_cut_without_redownload_flagged_unchanged(tmp_path):
    test_music_dir, artist_dir, m4a, lrc, lrc_text, track = _wrong_cut_repair_fixture(
        tmp_path
    )
    audio_hash_before = _file_sha256(m4a)

    with patch(
        "music_manager.lyrics_sync.resolve_expected_duration", return_value=180.0
    ):
        outcome = _repair_one_track(
            track, str(artist_dir), dry_run=False, redownload=False
        )

    assert outcome["status"] == "flagged"
    assert "redownload" in (outcome.get("notes") or "").lower()
    assert _file_sha256(m4a) == audio_hash_before
    assert lrc.read_text(encoding="utf-8") == lrc_text


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
def test_repair_redownload_lyrics_fail_preserves_original_audio(tmp_path):
    test_music_dir, artist_dir, m4a, lrc, lrc_text, track = _wrong_cut_repair_fixture(
        tmp_path
    )
    audio_hash_before = _file_sha256(m4a)
    duration_before = probe_audio_duration(str(m4a))

    def fake_download(_artist, _title, _album, dest_path):
        _make_silence_m4a(dest_path, seconds=180)
        return True, None

    with patch(
        "music_manager.lyrics_sync.resolve_expected_duration", return_value=180.0
    ), patch(
        "music_manager.downloader.download_track_audio", side_effect=fake_download
    ), patch(
        "music_manager.metadata.fetch_lyrics", return_value=(None, None)
    ):
        outcome = _repair_one_track(
            track, str(artist_dir), dry_run=False, redownload=True
        )

    assert outcome["status"] == "redownload_failed"
    assert _file_sha256(m4a) == audio_hash_before
    assert probe_audio_duration(str(m4a)) == duration_before
    assert lrc.read_text(encoding="utf-8") == lrc_text


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
def test_repair_dry_run_redownload_skips_download(tmp_path):
    test_music_dir, artist_dir, m4a, lrc, lrc_text, track = _wrong_cut_repair_fixture(
        tmp_path
    )

    with patch(
        "music_manager.lyrics_sync.resolve_expected_duration", return_value=180.0
    ), patch("music_manager.downloader.download_track_audio") as mock_download:
        outcome = _repair_one_track(
            track, str(artist_dir), dry_run=True, redownload=True
        )

    mock_download.assert_not_called()
    assert outcome["status"] == "redownloaded"
    assert outcome["notes"] == "dry_run: would redownload"
