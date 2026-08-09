import shutil
import subprocess

import pytest
from mutagen.mp4 import MP4, MP4Cover
from unittest.mock import MagicMock, patch

from music_manager.lyrics_sync import (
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
