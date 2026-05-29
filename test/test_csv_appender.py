import os
import csv
from music_manager.sources.csv_appender import append_track_to_csv

def test_append_track_creates_new_csv(tmp_path):
    csv_path = tmp_path / "tracks.csv"
    success = append_track_to_csv(
        str(csv_path),
        title="Video Games",
        artist="Lana Del Rey",
        album="Born to Die"
    )
    assert success is True
    assert csv_path.exists()
    
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        assert len(rows) == 1
        assert rows[0]["Track Name"] == "Video Games"
        assert rows[0]["Artist Name(s)"] == "Lana Del Rey"
        assert rows[0]["Album Name"] == "Born to Die"

def test_append_track_aligns_to_existing_headers(tmp_path):
    csv_path = tmp_path / "playlist.csv"
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Track URI", "Artist Name(s)", "Track Name", "Popularity", "Album Name"])
        writer.writerow(["spotify:1", "Taylor Swift", "Cardigan", "90", "Folklore"])
        
    success = append_track_to_csv(
        str(csv_path),
        title="Willow",
        artist="Taylor Swift",
        album="Evermore"
    )
    assert success is True
    
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        assert len(rows) == 2
        assert rows[1]["Track Name"] == "Willow"
        assert rows[1]["Artist Name(s)"] == "Taylor Swift"
        assert rows[1]["Album Name"] == "Evermore"
        assert rows[1]["Track URI"] == ""
        assert rows[1]["Popularity"] == ""
