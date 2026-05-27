#!/usr/bin/env python3
"""
Metadata embedding test script.
Fetches metadata from iTunes Search API + LRCLIB, embeds into m4a via mutagen.
Uses spotdl's M4A_TAG_PRESET as the reference for atom names.
"""

import json
import os
import shutil
import urllib.parse
import urllib.request
from pathlib import Path

from mutagen.mp4 import MP4, MP4Cover

# ── spotdl's M4A tag mapping (copied as reference) ──────────────────────
M4A_TAG_PRESET = {
    "album": "\xa9alb",
    "artist": "\xa9ART",
    "date": "\xa9day",
    "title": "\xa9nam",
    "year": "\xa9day",
    "comment": "\xa9cmt",
    "group": "\xa9grp",
    "writer": "\xa9wrt",
    "genre": "\xa9gen",
    "tracknumber": "trkn",
    "albumartist": "aART",
    "discnumber": "disk",
    "cpil": "cpil",
    "albumart": "covr",
    "encodedby": "\xa9too",
    "copyright": "cprt",
    "tempo": "tmpo",
    "lyrics": "\xa9lyr",
    "explicit": "rtng",
}

# ── Source file ──────────────────────────────────────────────────────────
SRC = "songs/Lana Del Ray/Lana Del Rey - Summertime Sadness (Official Music Video).m4a"
DST_DIR = "outputs"
DST = os.path.join(DST_DIR, os.path.basename(SRC))

# ── Helper: HTTP GET JSON ────────────────────────────────────────────────
def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))

# ── Helper: Download bytes ───────────────────────────────────────────────
def fetch_bytes(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read()

# ── Step 1: Copy source to outputs ───────────────────────────────────────
print(f"\n{'='*60}")
print("STEP 1: Copy source file")
print(f"{'='*60}")
shutil.copy2(SRC, DST)
print(f"  ✓ Copied to {DST}")

# ── Step 2: Show BEFORE metadata ─────────────────────────────────────────
print(f"\n{'='*60}")
print("STEP 2: BEFORE metadata")
print(f"{'='*60}")
audio = MP4(DST)
for k, v in audio.tags.items():
    if k == "covr":
        print(f"  {k}: [{len(v)} cover(s), {len(v[0])} bytes]")
    elif k == "\xa9lyr":
        print(f"  {k}: [{len(str(v[0]))} chars of lyrics]")
    else:
        print(f"  {k}: {str(v)[:100]}")
print(f"  Total tags: {len(audio.tags)}")

# ── Step 3: Fetch metadata from iTunes Search API ────────────────────────
print(f"\n{'='*60}")
print("STEP 3: Fetch metadata from iTunes Search API")
print(f"{'='*60}")

search_query = "Lana Del Rey Summertime Sadness"
itunes_url = "https://itunes.apple.com/search?" + urllib.parse.urlencode({
    "term": search_query,
    "media": "music",
    "entity": "song",
    "limit": 5,
})
print(f"  Querying: {search_query}")
itunes_data = fetch_json(itunes_url)

# Find the best match (prefer non-remix, original album version)
best = None
for result in itunes_data.get("results", []):
    name = result.get("trackName", "").lower()
    # Skip remixes
    if "remix" in name or "radio edit" in name:
        continue
    best = result
    break

if not best and itunes_data.get("results"):
    best = itunes_data["results"][0]

if not best:
    print("  ✗ No results found!")
    exit(1)

print(f"  ✓ Found: {best['trackName']} by {best['artistName']}")
print(f"    Album:     {best.get('collectionName', 'N/A')}")
print(f"    Genre:     {best.get('primaryGenreName', 'N/A')}")
print(f"    Track#:    {best.get('trackNumber', 'N/A')} / {best.get('trackCount', 'N/A')}")
print(f"    Disc#:     {best.get('discNumber', 'N/A')} / {best.get('discCount', 'N/A')}")
print(f"    Released:  {best.get('releaseDate', 'N/A')}")
print(f"    Copyright: {best.get('copyright', 'N/A')}")
print(f"    Art URL:   {best.get('artworkUrl100', 'N/A')}")

# ── Step 4: Download high-res album art ──────────────────────────────────
print(f"\n{'='*60}")
print("STEP 4: Download high-res album art from iTunes")
print(f"{'='*60}")

art_url = best.get("artworkUrl100", "")
# iTunes trick: replace 100x100 with 1200x1200 for max resolution
art_url_hires = art_url.replace("100x100bb", "1200x1200bb")
print(f"  Fetching: {art_url_hires}")
cover_data = fetch_bytes(art_url_hires)
print(f"  ✓ Downloaded {len(cover_data):,} bytes of album art ({len(cover_data)//1024} KB)")

# Save a copy for visual inspection
art_path = os.path.join(DST_DIR, "album_art_preview.jpg")
with open(art_path, "wb") as f:
    f.write(cover_data)
print(f"  ✓ Saved preview to {art_path}")

# ── Step 5: Fetch synced lyrics from LRCLIB ──────────────────────────────
print(f"\n{'='*60}")
print("STEP 5: Fetch synced lyrics from LRCLIB")
print(f"{'='*60}")

# Use structured search for better accuracy
lrc_url = "https://lrclib.net/api/search?" + urllib.parse.urlencode({
    "track_name": best["trackName"],
    "artist_name": best["artistName"],
    "album_name": best.get("collectionName", ""),
})
print(f"  Searching: {best['trackName']} - {best['artistName']}")
lrc_results = fetch_json(lrc_url)

synced_lyrics = None
plain_lyrics = None
for res in lrc_results:
    if res.get("syncedLyrics") and not synced_lyrics:
        synced_lyrics = res["syncedLyrics"]
    if res.get("plainLyrics") and not plain_lyrics:
        plain_lyrics = res["plainLyrics"]
    if synced_lyrics:
        break

if not synced_lyrics and lrc_results:
    # Fallback: try broader search
    lrc_url2 = "https://lrclib.net/api/search?" + urllib.parse.urlencode({
        "q": f"{best['artistName']} {best['trackName']}",
    })
    lrc_results2 = fetch_json(lrc_url2)
    for res in lrc_results2:
        if res.get("syncedLyrics"):
            synced_lyrics = res["syncedLyrics"]
            break

if synced_lyrics:
    lines = synced_lyrics.strip().split("\n")
    print(f"  ✓ Got synced lyrics: {len(lines)} lines")
    print(f"    Preview: {lines[0]}")
    print(f"             {lines[1]}")
    print(f"             ...")
else:
    print("  ⚠ No synced lyrics found, using plain if available")

lyrics_to_embed = synced_lyrics or plain_lyrics or ""

# ── Step 6: Embed everything using mutagen (spotdl pattern) ──────────────
print(f"\n{'='*60}")
print("STEP 6: Embed metadata using mutagen (spotdl M4A_TAG_PRESET)")
print(f"{'='*60}")

audio = MP4(DST)

# Clear existing tags that we're replacing
audio.tags.clear()

# Title
audio[M4A_TAG_PRESET["title"]] = [best["trackName"]]
print(f"  ✓ ©nam (title):       {best['trackName']}")

# Artist
audio[M4A_TAG_PRESET["artist"]] = [best["artistName"]]
print(f"  ✓ ©ART (artist):      {best['artistName']}")

# Album
album = best.get("collectionName", "")
if album:
    audio[M4A_TAG_PRESET["album"]] = [album]
    print(f"  ✓ ©alb (album):       {album}")

# Album Artist
audio["aART"] = [best["artistName"]]
print(f"  ✓ aART (albumartist): {best['artistName']}")

# Genre
genre = best.get("primaryGenreName", "")
if genre:
    audio[M4A_TAG_PRESET["genre"]] = [genre]
    print(f"  ✓ ©gen (genre):       {genre}")

# Release Date
release_date = best.get("releaseDate", "")
if release_date:
    # Format: 2012-06-11T07:00:00Z → 2012-06-11
    date_clean = release_date.split("T")[0]
    audio[M4A_TAG_PRESET["date"]] = [date_clean]
    print(f"  ✓ ©day (date):        {date_clean}")

# Track Number / Track Count (spotdl format: list of tuples)
track_num = best.get("trackNumber", 0)
track_count = best.get("trackCount", 0)
if track_num:
    audio[M4A_TAG_PRESET["tracknumber"]] = [(track_num, track_count)]
    print(f"  ✓ trkn (track):       {track_num}/{track_count}")

# Disc Number / Disc Count
disc_num = best.get("discNumber", 1)
disc_count = best.get("discCount", 1)
audio[M4A_TAG_PRESET["discnumber"]] = [(disc_num, disc_count)]
print(f"  ✓ disk (disc):        {disc_num}/{disc_count}")

# Copyright
copyright_text = best.get("copyright", "")
if copyright_text:
    audio[M4A_TAG_PRESET["copyright"]] = [copyright_text]
    print(f"  ✓ cprt (copyright):   {copyright_text[:60]}")

# Encoder
audio[M4A_TAG_PRESET["encodedby"]] = [best.get("collectionArtistName", best["artistName"])]
print(f"  ✓ ©too (encoder):     {best.get('collectionArtistName', best['artistName'])}")

# Explicit rating (spotdl: 4 = explicit, 2 = clean)
explicit = best.get("trackExplicitness", "notExplicit")
rating = 4 if explicit == "explicit" else 2
audio[M4A_TAG_PRESET["explicit"]] = (rating,)
print(f"  ✓ rtng (explicit):    {rating} ({'explicit' if rating == 4 else 'clean'})")

# Comment — store the iTunes preview URL or track view URL
track_url = best.get("trackViewUrl", "")
if track_url:
    audio[M4A_TAG_PRESET["comment"]] = [track_url]
    print(f"  ✓ ©cmt (comment):     {track_url[:60]}...")

# Album Art (high-res JPEG from iTunes)
audio[M4A_TAG_PRESET["albumart"]] = [
    MP4Cover(cover_data, imageformat=MP4Cover.FORMAT_JPEG)
]
print(f"  ✓ covr (albumart):    {len(cover_data):,} bytes JPEG")

# Synced Lyrics
if lyrics_to_embed:
    audio[M4A_TAG_PRESET["lyrics"]] = [lyrics_to_embed]
    print(f"  ✓ ©lyr (lyrics):      {len(lyrics_to_embed)} chars")

# Save
audio.save()
print(f"\n  ✓✓ Saved to: {DST}")

# ── Step 7: Verify AFTER metadata ────────────────────────────────────────
print(f"\n{'='*60}")
print("STEP 7: AFTER metadata (verification)")
print(f"{'='*60}")
audio = MP4(DST)
for k, v in sorted(audio.tags.items()):
    if k == "covr":
        print(f"  {k}: [{len(v)} cover(s), {len(v[0]):,} bytes]")
    elif k == "\xa9lyr":
        val = str(v[0])
        print(f"  {k}: [{len(val)} chars] {val[:80]}...")
    else:
        print(f"  {k}: {str(v)[:100]}")
print(f"  Total tags: {len(audio.tags)}")

# Also save the .lrc sidecar file
if synced_lyrics:
    lrc_path = DST.replace(".m4a", ".lrc")
    with open(lrc_path, "w", encoding="utf-8") as f:
        f.write(synced_lyrics)
    print(f"\n  ✓ Also saved sidecar: {lrc_path}")

print(f"\n{'='*60}")
print("DONE! Check outputs/ directory.")
print(f"{'='*60}")
