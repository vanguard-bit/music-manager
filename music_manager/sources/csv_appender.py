import os
import csv

STANDARD_HEADERS = ["Track Name", "Artist Name(s)", "Album Name"]

def append_track_to_csv(csv_path: str, title: str, artist: str, album: str | None = None) -> bool:
    os.makedirs(os.path.dirname(os.path.abspath(csv_path)), exist_ok=True)
    album_val = album or ""
    
    if not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0:
        with open(csv_path, "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(STANDARD_HEADERS)
            writer.writerow([title, artist, album_val])
        return True

    try:
        with open(csv_path, "r", encoding="utf-8") as f:
            reader = csv.reader(f)
            headers = next(reader)
    except Exception:
        headers = STANDARD_HEADERS

    track_idx = -1
    artist_idx = -1
    album_idx = -1
    
    for idx, h in enumerate(headers):
        h_lower = h.lower().replace(" ", "").replace("_", "").replace("-", "")
        if "trackname" in h_lower or h_lower == "title" or h_lower == "track":
            track_idx = idx
        elif "artistname" in h_lower or h_lower == "artist" or "artists" in h_lower:
            if h_lower == "artistname" or artist_idx == -1:
                artist_idx = idx
        elif "albumname" in h_lower or h_lower == "album":
            album_idx = idx

    new_row = [""] * len(headers)
    if track_idx != -1:
        new_row[track_idx] = title
    if artist_idx != -1:
        new_row[artist_idx] = artist
    if album_idx != -1:
        new_row[album_idx] = album_val

    with open(csv_path, "a", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(new_row)
    return True
