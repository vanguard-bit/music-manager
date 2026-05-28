from pathlib import Path

import pytest

from music_manager.lyrics_romanize import (
    _cleanup_latin,
    _informal_hindi,
    _is_mostly_latin,
    _needs_romanization,
    lrc_needs_romanization,
    romanize_lrc_content,
    romanize_lrc_file,
    romanize_lrc_line,
    romanize_text,
)


def test_lrc_needs_romanization_indic_only():
    assert not lrc_needs_romanization("[00:01.00]Hello, goodbye\n[00:02.00]Don't stop\n")
    assert not lrc_needs_romanization("[00:01.00]tum hi ho, duaon mein yaad rakhna\n")
    assert not lrc_needs_romanization("[00:01.00]She said “hello” — the end\n")
    assert not lrc_needs_romanization("[00:01.00]café au lait naïve\n")
    assert lrc_needs_romanization(
        "[00:01.00]तुम ही हो मेरे जीवन की पहली प्रेम कहानी अनंत सत्य\n"
    )
    assert lrc_needs_romanization(
        "[00:01.00]நான் காக்க கனவாய் நீ மாறிடு போல் நீளம்\n"
    )


def test_needs_romanization_line_runs():
    assert not _needs_romanization("Hello world")
    assert _needs_romanization("तुम ही हो")


def test_mostly_latin_skips():
    assert _is_mostly_latin("tum hi ho from LRCLIB")
    assert not _is_mostly_latin("तुम ही हो")


def test_romanize_lrc_preserves_timestamp():
    line = "[00:12.34]तुम ही हो"
    out = romanize_lrc_line(line)
    assert out.startswith("[00:12.34]")
    assert "तुम" not in out
    assert "hi" in out.lower()


def test_romanize_lrc_english_unchanged():
    line = "[00:12.34]Down on the West coast"
    assert romanize_lrc_line(line) == line


def test_romanize_lrc_metadata_unchanged():
    line = "[ar:Arijit Singh]"
    assert romanize_lrc_line(line) == line


def test_informal_hindi():
    assert _informal_hindi("tuma hii ho") == "tum hi ho"


def test_cleanup_latin_tamil_naan():
    assert "naan" in _cleanup_latin("naa_n")


@pytest.mark.skipif(
    not __import__("importlib").util.find_spec("aksharamukha"),
    reason="aksharamukha not installed",
)
def test_romanize_text_devanagari():
    out = romanize_text("तुम ही हो")
    assert "tum" in out.lower()
    assert "तुम" not in out


@pytest.mark.skipif(
    not __import__("importlib").util.find_spec("aksharamukha"),
    reason="aksharamukha not installed",
)
def test_romanize_tamil_no_native_chars():
    out = romanize_text("நான்")
    assert "ந" not in out
    assert _needs_romanization(out) is False or "naan" in out.lower() or "naa" in out.lower()


def test_romanize_lrc_content_mixed():
    content = "[00:01.00]Hello\n[00:02.00]तुम ही हो\n"
    out = romanize_lrc_content(content)
    assert "Hello" in out
    assert "तुम" not in out


def test_romanize_lrc_file_from_fixture(tmp_path):
    fixture = Path(__file__).resolve().parent / "fixtures" / "indic_sample.lrc"
    lrc = tmp_path / "indic_sample.lrc"
    lrc.write_text(fixture.read_text(encoding="utf-8"), encoding="utf-8")

    result = romanize_lrc_file(str(lrc), dry_run=True)
    assert result["modified"]
    assert result["changed_lines"] > 0
    before, after = result["samples"][0]
    assert before != after
    assert not _needs_romanization(after) or _is_mostly_latin(after)
