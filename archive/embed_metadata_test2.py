#!/usr/bin/env python3
"""
Niche song metadata embedding test: Burnt Norton (Interlude)
"""

import json
import os
import shutil
import urllib.parse
import urllib.request
from mutagen.mp4 import MP4, MP4Cover

M4A_TAG_PRESET = {
    "album": "\xa9alb", "artist": "\xa9ART", "date": "\xa9day",
    "title": "\xa9nam", "genre": "\xa9gen", "tracknumber": "trkn",
    "albumartist": "aART", "discnumber": "disk", "albumart": "covr",
    "encodedby": "\xa9too", "copyright": "cprt", "lyrics": "\xa9lyr",
    "explicit": "rtng", "comment": "\xa9cmt",
}

SRC = "songs/Lana Del Ray/Burnt Norton (Interlude).m4a"
DST = "outputs/Burnt Norton (Interlude).m4a"

def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))

def fetch_bytes(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read()

# ── Copy ─────────────────────────────────────────────────────────────────
shutil.copy2(SRC, DST)

# ── BEFORE ───────────────────────────────────────────────────────────────
print("BEFORE:")
audio = MP4(DST)
for k, v in audio.tags.items():
    if k == "covr":
        print(f"  {k}: [{len(v[0]):,} bytes]")
    elif k == "\xa9lyr":
        print(f"  {k}: [{len(str(v[0]))} chars]")
    else:
        print(f"  {k}: {str(v)[:100]}")
print(f"  Total: {len(audio.tags)} tags\n")

# ── iTunes Search ────────────────────────────────────────────────────────
print("Fetching from iTunes...")
itunes_url = "https://itunes.apple.com/search?" + urllib.parse.urlencode({
    "term": "Lana Del Rey Burnt Norton Interlude",
    "media": "music", "entity": "song", "limit": 5,
})
results = fetch_json(itunes_url).get("results", [])
best = None
for r in results:
    if "burnt norton" in r.get("trackName", "").lower():
        best = r
        break
if not best and results:
    best = results[0]

if not best:
    print("  ✗ No iTunes results!")
    exit(1)

print(f"  ✓ {best['trackName']} — {best['collectionName']}")
print(f"    Track {best['trackNumber']}/{best['trackCount']}, Disc {best['discNumber']}/{best['discCount']}")
print(f"    Genre: {best.get('primaryGenreName')}, Date: {best.get('releaseDate','')[:10]}")
print(f"    Copyright: {best.get('copyright', 'N/A')}")

# ── Album Art ────────────────────────────────────────────────────────────
print("\nFetching album art...")
art_url = best.get("artworkUrl100", "").replace("100x100bb", "1200x1200bb")
cover_data = fetch_bytes(art_url)
print(f"  ✓ {len(cover_data):,} bytes ({len(cover_data)//1024} KB)")

art_path = "outputs/burnt_norton_art.jpg"
with open(art_path, "wb") as f:
    f.write(cover_data)

# ── LRCLIB ───────────────────────────────────────────────────────────────
print("\nFetching synced lyrics from LRCLIB...")
lrc_url = "https://lrclib.net/api/search?" + urllib.parse.urlencode({
    "track_name": best["trackName"],
    "artist_name": best["artistName"],
})
lrc_results = fetch_json(lrc_url)
synced = None
for r in lrc_results:
    if r.get("syncedLyrics"):
        synced = r["syncedLyrics"]
        break

if synced:
    lines = synced.strip().split("\n")
    print(f"  ✓ {len(lines)} synced lines")
else:
    print("  ⚠ No synced lyrics")

# ── Embed ────────────────────────────────────────────────────────────────
print("\nEmbedding metadata...")
audio = MP4(DST)
audio.tags.clear()

audio[M4A_TAG_PRESET["title"]] = [best["trackName"]]
audio[M4A_TAG_PRESET["artist"]] = [best["artistName"]]
audio[M4A_TAG_PRESET["album"]] = [best.get("collectionName", "")]
audio["aART"] = [best["artistName"]]
audio[M4A_TAG_PRESET["genre"]] = [best.get("primaryGenreName", "")]
audio[M4A_TAG_PRESET["date"]] = [best.get("releaseDate", "")[:10]]
audio[M4A_TAG_PRESET["tracknumber"]] = [(best.get("trackNumber", 0), best.get("trackCount", 0))]
audio[M4A_TAG_PRESET["discnumber"]] = [(best.get("discNumber", 1), best.get("discCount", 1))]
if best.get("copyright"):
    audio[M4A_TAG_PRESET["copyright"]] = [best["copyright"]]
audio[M4A_TAG_PRESET["encodedby"]] = [best.get("collectionArtistName", best["artistName"])]
explicit = 4 if best.get("trackExplicitness") == "explicit" else 2
audio[M4A_TAG_PRESET["explicit"]] = (explicit,)
if best.get("trackViewUrl"):
    audio[M4A_TAG_PRESET["comment"]] = [best["trackViewUrl"]]
audio[M4A_TAG_PRESET["albumart"]] = [MP4Cover(cover_data, imageformat=MP4Cover.FORMAT_JPEG)]
if synced:
    audio[M4A_TAG_PRESET["lyrics"]] = [synced]

audio.save()

# ── AFTER ────────────────────────────────────────────────────────────────
print("\nAFTER:")
audio = MP4(DST)
for k, v in sorted(audio.tags.items()):
    if k == "covr":
        print(f"  {k}: [{len(v[0]):,} bytes]")
    elif k == "\xa9lyr":
        print(f"  {k}: [{len(str(v[0]))} chars]")
    else:
        print(f"  {k}: {str(v)[:100]}")
print(f"  Total: {len(audio.tags)} tags")

if synced:
    lrc_path = DST.replace(".m4a", ".lrc")
    with open(lrc_path, "w", encoding="utf-8") as f:
        f.write(synced)
    print(f"\n  ✓ Sidecar: {lrc_path}")

print("\n✓ Done!")
