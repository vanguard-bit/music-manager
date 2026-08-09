"""Optional faster-whisper first-line alignment for lyrics repair."""
from __future__ import annotations

import os
import re


def whisper_available() -> bool:
    try:
        import faster_whisper  # noqa: F401

        return True
    except ImportError:
        return False


def _normalize_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _load_model():
    from faster_whisper import WhisperModel

    name = os.environ.get("MUSIC_MANAGER_WHISPER_MODEL", "base")
    return WhisperModel(name, device="cpu", compute_type="int8")


def find_first_line_offset(
    audio_path: str,
    first_line_text: str,
    *,
    lrc_first_time: float,
    max_seconds: float = 60.0,
) -> float | None:
    if not whisper_available():
        raise RuntimeError(
            "faster-whisper not installed. Install with: pip install -e '.[lyrics-repair]'"
        )
    target = _normalize_words(first_line_text)
    if not target:
        return None
    model = _load_model()
    segments, _ = model.transcribe(
        audio_path,
        beam_size=1,
        vad_filter=True,
    )
    needle = " ".join(target[:6])
    for seg in segments:
        if seg.start is not None and seg.start > max_seconds:
            break
        hay = " ".join(_normalize_words(seg.text or ""))
        if needle and needle in hay or (
            target and all(w in hay.split() for w in target[:3])
        ):
            return float(seg.start) - float(lrc_first_time)
    return None
