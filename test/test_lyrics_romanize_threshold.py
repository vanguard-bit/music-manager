from music_manager.lyrics_romanize import (
    AI_ROMANIZATION_MARKER,
    ensure_ai_romanization_marker,
    has_ai_romanization_marker,
    indic_letter_ratio,
    lrc_needs_romanization,
)


def test_indic_ratio_threshold():
    # ~10% Indic (one word in a short English line) — skip
    mixed = "[00:01.00]Hello world hello world hello world तुम\n"
    assert indic_letter_ratio(mixed) < 0.20
    assert not lrc_needs_romanization(mixed)

    hindi = "[00:01.00]तुम ही हो मेरे जीवन की पहली प्रेम कहानी\n"
    assert indic_letter_ratio(hindi) > 0.20
    assert lrc_needs_romanization(hindi)


def test_ai_marker_idempotent():
    body = "[00:01.00]tum hi ho\n"
    marked = ensure_ai_romanization_marker(body)
    assert AI_ROMANIZATION_MARKER in marked
    assert has_ai_romanization_marker(marked)
    again = ensure_ai_romanization_marker(marked)
    assert again.count(AI_ROMANIZATION_MARKER) == 1


def test_lrc_needs_romanization_skips_ai_marked():
    text = ensure_ai_romanization_marker("[00:01.00]तुम ही हो बहुत सारे शब्द\n")
    assert has_ai_romanization_marker(text)
    assert not lrc_needs_romanization(text)
