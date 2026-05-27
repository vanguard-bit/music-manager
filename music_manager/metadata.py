from functools import lru_cache
import json
import os
import re
import urllib.parse
import urllib.request

from mutagen.mp4 import MP4, MP4Cover

M4A_TAG_PRESET = {
    "album": "\xa9alb",
    "artist": "\xa9ART",
    "date": "\xa9day",
    "title": "\xa9nam",
    "genre": "\xa9gen",
    "tracknumber": "trkn",
    "albumartist": "aART",
    "discnumber": "disk",
    "albumart": "covr",
    "encodedby": "\xa9too",
    "copyright": "cprt",
    "lyrics": "\xa9lyr",
    "explicit": "rtng",
    "comment": "\xa9cmt",
}


def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_bytes(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as response:
        return response.read()


def parse_track_query(track):
    if " - " in track:
        artist, title = track.split(" - ", 1)
        return artist.strip(), title.strip()
    return "", track.strip()


def sanitize_filename(name):
    cleaned = re.sub(r'[<>:"/\\|?*]', "_", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or "track"


def normalize_for_match(text):
    if not text:
        return ""
    text = text.lower()
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = text.replace("—", "-").replace("–", "-")
    text = " ".join(text.split())
    # Keep alphanumeric characters, spaces, and asterisks (important for censorship pattern matches)
    text = re.sub(r"[^\w\s\*]", "", text)
    return text.strip()


def titles_match(raw_title1, raw_title2):
    t1 = normalize_for_match(raw_title1)
    t2 = normalize_for_match(raw_title2)
    
    words1 = t1.split()
    words2 = t2.split()
    if len(words1) != len(words2):
        return False
        
    for w1, w2 in zip(words1, words2):
        if w1 == w2:
            continue
        if "*" in w1 or "*" in w2:
            censored_word = w1 if "*" in w1 else w2
            uncensored_word = w2 if "*" in w1 else w1
            
            cleaned_cw = re.sub(r"\*+", "*", censored_word)
            pattern_str = "^" + re.escape(cleaned_cw).replace("\\*", "[a-z\\*]*") + "$"
            if not re.match(pattern_str, uncensored_word):
                return False
        else:
            if w1 != w2:
                return False
    return True


def is_censorship_masked(text):
    """True when a title uses asterisks to censor words (e.g. F****d)."""
    return bool(text) and "*" in text


def resolve_canonical_title(itunes_track_name, tracklist_title):
    """Prefer uncensored tracklist title when iTunes returns a masked name."""
    if not itunes_track_name:
        return tracklist_title or ""
    if (
        is_censorship_masked(itunes_track_name)
        and tracklist_title
        and not is_censorship_masked(tracklist_title)
        and titles_match(tracklist_title, itunes_track_name)
    ):
        return tracklist_title
    return itunes_track_name


@lru_cache(maxsize=128)
def _get_artist_collection_ids(artist):
    """Resolve and cache album collection IDs for an artist (safe from title keyword filtering)."""
    artist_url = "https://itunes.apple.com/search?" + urllib.parse.urlencode({
        "term": artist,
        "media": "music",
        "entity": "musicArtist",
        "limit": 1,
    })
    try:
        artist_results = fetch_json(artist_url).get("results", [])
        if not artist_results:
            return ()
        artist_id = artist_results[0].get("artistId")
        if not artist_id:
            return ()

        lookup_url = f"https://itunes.apple.com/lookup?id={artist_id}&entity=album&limit=100"
        album_results = fetch_json(lookup_url).get("results", [])

        return tuple(
            r["collectionId"] for r in album_results
            if r.get("wrapperType") == "collection" and "collectionId" in r
        )
    except Exception:
        return ()


def _resolve_censored_track_fallback(artist, title):
    """
    Fallback for tracks where direct iTunes song search is filtered or inconclusive.
    Walks the artist's album tracklists and fuzzy-matches the title.
    """
    for col_id in _get_artist_collection_ids(artist):
        try:
            col_url = f"https://itunes.apple.com/lookup?id={col_id}&entity=song"
            track_results = fetch_json(col_url).get("results", [])
            for r in track_results:
                if r.get("wrapperType") == "track" and r.get("kind") == "song":
                    track_name = r.get("trackName", "")
                    if titles_match(title, track_name):
                        return r
        except Exception:
            continue
    return None


@lru_cache(maxsize=256)
def search_itunes(artist, title):
    term = f"{artist} {title}".strip()
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode(
        {"term": term, "media": "music", "entity": "song", "limit": 25}
    )
    
    try:
        results = fetch_json(url).get("results", [])
    except Exception:
        results = []

    # 1. First Pass: Try exact normalized match (supporting wildcard censorship)
    for result in results:
        track_name = result.get("trackName", "")
        if titles_match(title, track_name):
            return result

    # 2. Second Pass: Try substring match of normalized titles (excluding remixes)
    title_norm = normalize_for_match(title)
    for result in results:
        track_name = result.get("trackName", "")
        track_name_norm = normalize_for_match(track_name)
        if "remix" in track_name.lower() or "radio edit" in track_name.lower():
            continue
        if title_norm in track_name_norm or track_name_norm in title_norm:
            return result

    # 3. Third Pass: Substring match including remixes
    for result in results:
        track_name = result.get("trackName", "")
        track_name_norm = normalize_for_match(track_name)
        if title_norm in track_name_norm or track_name_norm in title_norm:
            return result

    # 4. Fallback Pass: Deep Artist Lookup for Censored Keywords
    fallback_match = _resolve_censored_track_fallback(artist, title)
    if fallback_match:
        return fallback_match

    return None


def fetch_synced_lyrics(artist, title, album=None):
    params = {"track_name": title, "artist_name": artist}
    if album:
        params["album_name"] = album
    url = "https://lrclib.net/api/search?" + urllib.parse.urlencode(params)
    try:
        results = fetch_json(url)
    except Exception:
        results = []

    if not isinstance(results, list):
        results = []

    for result in results:
        synced = result.get("syncedLyrics")
        if synced:
            return synced

    fallback_url = "https://lrclib.net/api/search?" + urllib.parse.urlencode(
        {"q": f"{artist} {title}".strip()}
    )
    try:
        results = fetch_json(fallback_url)
    except Exception:
        return None

    if not isinstance(results, list):
        results = []

    for result in results:
        synced = result.get("syncedLyrics")
        if synced:
            return synced
    return None


def embed_m4a_metadata(m4a_path, artist, title):
    if not os.path.exists(m4a_path):
        return False, m4a_path

    try:
        match = search_itunes(artist, title)
    except Exception:
        match = None
    if not match:
        return False, m4a_path

    cover_data = None
    art_url = match.get("artworkUrl100", "")
    if art_url:
        art_url = art_url.replace("100x100bb", "1200x1200bb")
        try:
            cover_data = fetch_bytes(art_url)
        except Exception:
            cover_data = None

    album = match.get("collectionName", "")
    canonical_title = resolve_canonical_title(match["trackName"], title)
    synced_lyrics = fetch_synced_lyrics(
        match.get("artistName", artist),
        canonical_title,
        album or None,
    )

    audio = MP4(m4a_path)
    if audio.tags is None:
        audio.add_tags()
    else:
        audio.tags.clear()

    audio[M4A_TAG_PRESET["title"]] = [canonical_title]
    audio[M4A_TAG_PRESET["artist"]] = [match["artistName"]]
    if album:
        audio[M4A_TAG_PRESET["album"]] = [album]
    audio["aART"] = [match["artistName"]]

    genre = match.get("primaryGenreName", "")
    if genre:
        audio[M4A_TAG_PRESET["genre"]] = [genre]

    release_date = match.get("releaseDate", "")
    if release_date:
        audio[M4A_TAG_PRESET["date"]] = [release_date.split("T")[0]]

    track_num = match.get("trackNumber", 0)
    track_count = match.get("trackCount", 0)
    if track_num:
        audio[M4A_TAG_PRESET["tracknumber"]] = [(track_num, track_count)]

    disc_num = match.get("discNumber", 1)
    disc_count = match.get("discCount", 1)
    audio[M4A_TAG_PRESET["discnumber"]] = [(disc_num, disc_count)]

    copyright_text = match.get("copyright", "")
    if copyright_text:
        audio[M4A_TAG_PRESET["copyright"]] = [copyright_text]

    audio[M4A_TAG_PRESET["encodedby"]] = [
        match.get("collectionArtistName", match["artistName"])
    ]

    explicit = match.get("trackExplicitness", "notExplicit")
    audio[M4A_TAG_PRESET["explicit"]] = (4 if explicit == "explicit" else 2,)

    track_url = match.get("trackViewUrl", "")
    if track_url:
        audio[M4A_TAG_PRESET["comment"]] = [track_url]

    if cover_data:
        audio[M4A_TAG_PRESET["albumart"]] = [
            MP4Cover(cover_data, imageformat=MP4Cover.FORMAT_JPEG)
        ]

    if synced_lyrics:
        audio[M4A_TAG_PRESET["lyrics"]] = [synced_lyrics]

    audio.save()

    canonical_name = sanitize_filename(canonical_title)
    artist_dir = os.path.dirname(m4a_path)
    final_path = os.path.join(artist_dir, f"{canonical_name}.m4a")

    if os.path.abspath(final_path) != os.path.abspath(m4a_path):
        if os.path.exists(final_path):
            os.remove(final_path)
        os.rename(m4a_path, final_path)
        m4a_path = final_path

    if synced_lyrics:
        lrc_path = os.path.splitext(m4a_path)[0] + ".lrc"
        with open(lrc_path, "w", encoding="utf-8") as handle:
            handle.write(synced_lyrics)

    cleanup_track_artifacts(m4a_path)
    return True, m4a_path


def cleanup_track_artifacts(audio_path):
    base, _ = os.path.splitext(audio_path)
    directory = os.path.dirname(audio_path)
    basename = os.path.basename(base)

    for filename in os.listdir(directory):
        name, ext = os.path.splitext(filename)
        if name != basename:
            continue
        path = os.path.join(directory, filename)
        if path == audio_path or path == f"{base}.lrc":
            continue
        if os.path.isfile(path):
            os.remove(path)


def cleanup_artist_dir(artist_dir, audio_ext="m4a"):
    allowed = {f".{audio_ext.lower()}", ".lrc", ".csv", ".txt", ".spotdl", ".jpg", ".jpeg", ".png"}
    for filename in os.listdir(artist_dir):
        path = os.path.join(artist_dir, filename)
        if not os.path.isfile(path):
            continue
        _, ext = os.path.splitext(filename)
        if ext.lower() not in allowed:
            os.remove(path)
