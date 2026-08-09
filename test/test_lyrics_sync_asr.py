from unittest.mock import MagicMock, patch

import pytest

from music_manager.lyrics_sync import compute_offset


@patch("music_manager.lyrics_sync_asr.whisper_available", return_value=True)
@patch("music_manager.lyrics_sync_asr._load_model")
def test_find_first_line_offset_matches_word(mock_load, _mock_avail):
    from music_manager.lyrics_sync_asr import find_first_line_offset

    segment = MagicMock()
    segment.start = 12.0
    segment.text = "Feet don't fail me now"
    model = MagicMock()
    model.transcribe.return_value = ([segment], None)
    mock_load.return_value = model
    delta = find_first_line_offset(
        "/fake.m4a",
        "Feet don't fail me now",
        lrc_first_time=5.0,
    )
    assert delta == pytest.approx(7.0)


@patch("music_manager.lyrics_sync_asr.whisper_available", return_value=False)
def test_find_first_line_offset_raises_without_whisper(_mock_avail):
    from music_manager.lyrics_sync_asr import find_first_line_offset

    with pytest.raises(RuntimeError, match="faster-whisper not installed"):
        find_first_line_offset("/fake.m4a", "hello", lrc_first_time=0.0)


@patch("music_manager.lyrics_sync_asr.find_first_line_offset", return_value=7.0)
def test_compute_offset_use_asr_when_low_confidence(mock_asr):
    lrc = "[00:05.00] Feet don't fail me now\n[00:10.00] next line\n"
    kind, delta = compute_offset(
        180.0,
        None,
        lrc,
        audio_path="/fake.m4a",
        use_asr=True,
    )
    assert kind == "offset"
    assert delta == pytest.approx(7.0)
    mock_asr.assert_called_once_with(
        "/fake.m4a",
        "Feet don't fail me now",
        lrc_first_time=5.0,
    )


def test_compute_offset_skips_asr_when_ok():
    lrc = "[00:05.00] hello\n"
    kind, delta = compute_offset(180.0, 179.0, lrc, use_asr=True)
    assert kind == "ok"
    assert delta == 0.0
