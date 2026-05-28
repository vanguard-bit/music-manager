from unittest.mock import MagicMock, patch

import pytest

from music_manager.lyrics_romanize_pipeline import discover_lrc_jobs


def test_discover_skips_latin_and_requires_m4a(tmp_path):
    artist_dir = tmp_path / "artist" / "Pritam"
    artist_dir.mkdir(parents=True)

    native_lrc = artist_dir / "Hindi.lrc"
    native_lrc.write_text("[00:01.00]तुम ही हो\n", encoding="utf-8")
    (artist_dir / "Hindi.m4a").write_bytes(b"\x00")

    latin_lrc = artist_dir / "English.lrc"
    latin_lrc.write_text(
        "[00:01.00]She said “hello” — don't stop\n",
        encoding="utf-8",
    )
    (artist_dir / "English.m4a").write_bytes(b"\x00")

    latin_only_lrc = artist_dir / "LatinOnly.lrc"
    latin_only_lrc.write_text(
        "[00:01.00]tum hi ho, duaon mein yaad rakhna\n",
        encoding="utf-8",
    )
    (artist_dir / "LatinOnly.m4a").write_bytes(b"\x00")

    orphan_lrc = artist_dir / "Orphan.lrc"
    orphan_lrc.write_text("[00:01.00]தமிழ்\n", encoding="utf-8")

    jobs, stats = discover_lrc_jobs(str(tmp_path))
    assert len(jobs) == 1
    assert jobs[0].lrc_path == str(native_lrc)
    assert stats["scanned_lrc"] == 4
    assert stats["below_indic_threshold"] == 2
    assert stats["no_m4a"] == 1


@patch("music_manager.metadata.read_m4a_lyrics_tag")
def test_discover_plain_m4a_without_sidecar(mock_read_tag, tmp_path):
    artist_dir = tmp_path / "artist" / "Pritam"
    artist_dir.mkdir(parents=True)

    plain_m4a = artist_dir / "PlainHindi.m4a"
    plain_m4a.write_bytes(b"\x00")

    latin_m4a = artist_dir / "LatinOnly.m4a"
    latin_m4a.write_bytes(b"\x00")

    def read_tag(path):
        if path == str(plain_m4a):
            return "तुम ही हो\nमेरे लिए"
        if path == str(latin_m4a):
            return "She said hello"
        return None

    mock_read_tag.side_effect = read_tag

    jobs, stats = discover_lrc_jobs(str(tmp_path))
    assert len(jobs) == 1
    assert jobs[0].m4a_path == str(plain_m4a)
    assert jobs[0].source == "m4a_tag"
    assert jobs[0].lrc_path == str(artist_dir / "PlainHindi.lrc")
    assert stats["scanned_m4a"] == 2
    assert stats["from_m4a_tag"] == 1
    assert stats["below_indic_threshold"] == 1


@patch("music_manager.metadata.read_m4a_lyrics_tag")
def test_discover_prefers_sidecar_lrc_over_m4a_tag(mock_read_tag, tmp_path):
    artist_dir = tmp_path / "artist"
    artist_dir.mkdir(parents=True)

    m4a = artist_dir / "Track.m4a"
    m4a.write_bytes(b"\x00")
    lrc = artist_dir / "Track.lrc"
    lrc.write_text("[00:01.00]தமிழ்\n", encoding="utf-8")
    mock_read_tag.return_value = "தமிழ் plain tag should be ignored"

    jobs, stats = discover_lrc_jobs(str(tmp_path))
    assert len(jobs) == 1
    assert jobs[0].source == "lrc"
    assert jobs[0].lrc_path == str(lrc)
    assert stats["scanned_m4a"] == 0


@patch("music_manager.metadata.MP4")
def test_embed_lyrics_only_does_not_clear_tags(mock_mp4, tmp_path):
    from music_manager.metadata import embed_lyrics_only

    m4a = tmp_path / "track.m4a"
    m4a.write_bytes(b"\x00")

    audio = MagicMock()
    audio.tags = MagicMock()
    mock_mp4.return_value = audio

    embed_lyrics_only(str(m4a), "[00:01.00]tum hi ho\n")

    audio.tags.clear.assert_not_called()
    audio.save.assert_called_once()
    audio.__setitem__.assert_called_with("\xa9lyr", ["[00:01.00]tum hi ho\n"])
