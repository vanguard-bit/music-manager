from music_manager.playlist_contract import (
    count_missing_albums,
    make_track_entry,
    validate_entries,
    write_spotify_csv,
)


def test_make_track_entry_and_csv_roundtrip(tmp_path):
    entries = [make_track_entry("Billie Eilish", "bad guy", "WHEN WE ALL FALL ASLEEP")]
    validate_entries(entries)
    csv_path = tmp_path / "playlist.csv"
    write_spotify_csv(entries, csv_path)
    text = csv_path.read_text(encoding="utf-8")
    assert "Album Name" in text
    assert "WHEN WE ALL FALL ASLEEP" in text
    assert count_missing_albums(entries) == 0


def test_count_missing_albums():
    entries = [
        make_track_entry("A", "B", "Alb"),
        make_track_entry("C", "D", None),
    ]
    assert count_missing_albums(entries) == 1
