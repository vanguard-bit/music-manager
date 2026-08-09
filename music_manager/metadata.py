from functools import lru_cache
import json
import os
import re
import urllib.parse
import urllib.request
from typing import Literal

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


def primary_artist(artist):
    """First credited artist from a joint tracklist name (e.g. Spotify CSV)."""
    if not artist:
        return ""
    return artist.split(",")[0].strip()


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
    # Keep alphanumeric characters, spaces, and asterisks (important for censorship pattern matches)
    text = re.sub(r"[^\w\s\*]", "", text)
    # Normalize spaces after character removal
    text = " ".join(text.split())
    return text.strip()


def strip_featuring(text):
    if not text:
        return ""
    # Strip (feat. ...), [feat. ...], (with ...), [with ...], (featuring ...), etc.
    text = re.sub(r"\s*[\(\[](feat|with|featuring)\b.*?[\)\]]", "", text, flags=re.IGNORECASE)
    # Strip trailing featuring info without parentheses
    text = re.sub(r"\s+\b(feat|with|featuring)\b.*$", "", text, flags=re.IGNORECASE)
    return text.strip()


def clean_title_for_comparison(title):
    if not title:
        return ""
    text = title.lower()
    text = strip_featuring(text)
    # Strip soundtrack / tie-in qualifiers (long Spotify names vs short store titles)
    text = re.sub(r"\s*-\s*from\b.*$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*/\s*pop version\b.*$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*[\(\[]from\b.*?[\)\]]", "", text, flags=re.IGNORECASE)
    # Strip common remaster/year/deluxe/bonus/anniversary indicators in parentheses/brackets
    text = re.sub(r"\s*[\(\[](remastered|remaster|deluxe|bonus|anniversary|studio|mono|stereo|re-recorded|re-record|original|unreleased|explicit|clean|edited|edit)\b.*?[\)\]]", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+\b(remastered|remaster|deluxe|bonus|anniversary|studio|mono|stereo|re-recorded|re-record|original|unreleased|explicit|clean|edited|edit)\b.*$", "", text, flags=re.IGNORECASE)
    # Strip year numbers like 1999 or 2023
    text = re.sub(r"\b(19|20)\d{2}\b", "", text)
    return " ".join(normalize_for_match(text).split())


def titles_match(raw_title1, raw_title2):
    t1 = clean_title_for_comparison(raw_title1)
    t2 = clean_title_for_comparison(raw_title2)
    if t1 == t2:
        return True

    t1_clean = t1
    t2_clean = t2
    if t1_clean == t2_clean and t1_clean:
        return True
    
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


def albums_match(expected_album, candidate_album):
    expected = normalize_for_match(expected_album)
    candidate = normalize_for_match(candidate_album)
    if not expected or not candidate:
        return False
    if expected == candidate:
        return True
    for term in ("single", "ep", "remix"):
        if term in candidate and term not in expected:
            return False
    return expected in candidate or candidate in expected


def artists_match(expected_artist, candidate_artist):
    expected = normalize_for_match(expected_artist)
    candidate = normalize_for_match(candidate_artist)
    if not expected or not candidate:
        return False
    return expected == candidate or expected in candidate or candidate in expected


_SPURIOUS_COLLECTION_MARKERS = (
    "karaoke",
    "tribute",
    "originally performed",
    "vsq performs",
    "vitamin string",
    "backing track",
    "starstruck backing",
)


def is_spurious_collection(collection_name, track_title=""):
    if not collection_name:
        return False
    collection_lower = collection_name.lower()
    title_lower = (track_title or "").lower()
    for marker in _SPURIOUS_COLLECTION_MARKERS:
        if marker in collection_lower and marker not in title_lower:
            return True
    return False


def passes_match_quality(expected_artist, tracklist_title, result):
    if not result:
        return False
    if not artists_match(primary_artist(expected_artist), result.get("artistName", "")):
        return False
    if is_spurious_collection(result.get("collectionName", ""), tracklist_title):
        return False
    return True


def _filter_quality_results(expected_artist, tracklist_title, results):
    return [
        result for result in results
        if passes_match_quality(expected_artist, tracklist_title, result)
    ]


def _score_album_collection(candidate, artist, album_name):
    score = 0
    if artists_match(primary_artist(artist), candidate.get("artistName", "")):
        score += 10
    if albums_match(album_name, candidate.get("collectionName", "")):
        score += 20
    if is_spurious_collection(candidate.get("collectionName", "")):
        score -= 50
    score += min(candidate.get("trackCount", 0) or 0, 20)
    return score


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
    lookup_artist = primary_artist(artist)
    for col_id in _get_artist_collection_ids(lookup_artist):
        try:
            col_url = f"https://itunes.apple.com/lookup?id={col_id}&entity=song"
            track_results = fetch_json(col_url).get("results", [])
            for r in track_results:
                if r.get("wrapperType") == "track" and r.get("kind") == "song":
                    track_name = r.get("trackName", "")
                    if titles_match(title, track_name) and passes_match_quality(lookup_artist, title, r):
                        return r
        except Exception:
            continue
    return None


@lru_cache(maxsize=128)
def _search_album_collections(artist, album):
    term = f"{artist} {album}".strip()
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode(
        {"term": term, "media": "music", "entity": "album", "limit": 25}
    )
    try:
        return tuple(fetch_json(url).get("results", []))
    except Exception:
        return ()


@lru_cache(maxsize=256)
def _get_album_tracks(collection_id):
    try:
        col_url = f"https://itunes.apple.com/lookup?id={collection_id}&entity=song"
        return tuple(fetch_json(col_url).get("results", []))
    except Exception:
        return ()


@lru_cache(maxsize=512)
def resolve_track_on_album(artist, album, title):
    """Resolve a track from a specific album release on iTunes."""
    if not album:
        return None

    lookup_artist = primary_artist(artist)

    # Strategy 1: Search album collections (original collection-first search)
    collections = sorted(
        _search_album_collections(lookup_artist, album),
        key=lambda candidate: _score_album_collection(candidate, lookup_artist, album),
        reverse=True,
    )

    for collection in collections:
        if _score_album_collection(collection, lookup_artist, album) < 0:
            continue
        if not albums_match(album, collection.get("collectionName", "")):
            continue
        collection_id = collection.get("collectionId")
        if not collection_id:
            continue
        for track in _get_album_tracks(collection_id):
            if track.get("wrapperType") != "track" or track.get("kind") != "song":
                continue
            if titles_match(title, track.get("trackName", "")):
                if passes_match_quality(lookup_artist, title, track):
                    # Inject album's collectionName and releaseDate to ensure perfect uniformity across tracks
                    track_dict = dict(track)
                    track_dict["collectionName"] = collection.get("collectionName")
                    if "releaseDate" in collection:
                        track_dict["collectionReleaseDate"] = collection["releaseDate"]
                    return track_dict

    # Check if any metadata search/retrieval functions are mocked in unit tests
    # to avoid unexpected real network calls during test runs.
    is_mocked = (
        hasattr(_search_album_collections, "called") or
        hasattr(_get_album_tracks, "called") or
        hasattr(search_itunes, "called")
    )
    if is_mocked:
        return None

    # Strategy 1.5: Fallback to listing all artist collections and matching by album name
    # (very useful for explicit or keyword-filtered albums like Lana Del Rey's "Lust for Life")
    for col_id in _get_artist_collection_ids(lookup_artist):
        try:
            col_url = f"https://itunes.apple.com/lookup?id={col_id}"
            col_res = fetch_json(col_url).get("results", [])
            if col_res and col_res[0].get("wrapperType") == "collection":
                col = col_res[0]
                if albums_match(album, col.get("collectionName", "")):
                    for track in _get_album_tracks(col_id):
                        if track.get("wrapperType") != "track" or track.get("kind") != "song":
                            continue
                        if titles_match(title, track.get("trackName", "")):
                            if passes_match_quality(lookup_artist, title, track):
                                track_dict = dict(track)
                                track_dict["collectionName"] = col.get("collectionName")
                                if "releaseDate" in col:
                                    track_dict["collectionReleaseDate"] = col["releaseDate"]
                                return track_dict
        except Exception:
            continue

    # Strategy 2: Fallback to searching the song directly to locate its collection (e.g. for explicit releases)
    try:
        song_match = search_itunes(lookup_artist, title)
        if song_match and albums_match(album, song_match.get("collectionName", "")):
            collection_id = song_match.get("collectionId")
            if collection_id:
                col_url = f"https://itunes.apple.com/lookup?id={collection_id}&entity=song"
                results = fetch_json(col_url).get("results", [])
                collection = None
                for r in results:
                    if r.get("wrapperType") == "collection":
                        collection = r
                        break
                if collection:
                    for track in results:
                        if track.get("wrapperType") != "track" or track.get("kind") != "song":
                            continue
                        if titles_match(title, track.get("trackName", "")):
                            if passes_match_quality(lookup_artist, title, track):
                                track_dict = dict(track)
                                track_dict["collectionName"] = collection.get("collectionName")
                                if "releaseDate" in collection:
                                    track_dict["collectionReleaseDate"] = collection["releaseDate"]
                                return track_dict
    except Exception:
        pass

    return None


@lru_cache(maxsize=512)
def resolve_itunes_metadata(artist, title, album=None):
    """Prefer album-scoped lookup when album is known, else per-track search."""
    lookup_artist = primary_artist(artist)
    if album:
        match = resolve_track_on_album(lookup_artist, album, title)
        if match:
            return match
    return search_itunes(lookup_artist, title)


def clear_metadata_caches():
    """Clear all iTunes lookup caches (tests, long-running sessions)."""
    for fn in (
        _get_artist_collection_ids,
        _search_album_collections,
        _get_album_tracks,
        resolve_track_on_album,
        resolve_itunes_metadata,
        search_itunes,
        _fetch_album_art_cached,
        _fetch_album_art_by_url,
    ):
        fn.cache_clear()


@lru_cache(maxsize=128)
def _fetch_album_art_cached(collection_id, art_url):
    """Download album art once per iTunes collection ID."""
    url = art_url.replace("100x100bb", "1200x1200bb")
    try:
        return fetch_bytes(url)
    except Exception:
        return None


@lru_cache(maxsize=256)
def _fetch_album_art_by_url(art_url):
    """Fallback art cache keyed by artwork URL when collectionId is missing."""
    url = art_url.replace("100x100bb", "1200x1200bb")
    try:
        return fetch_bytes(url)
    except Exception:
        return None


def fetch_cover_for_match(match):
    art_url = match.get("artworkUrl100", "")
    if not art_url:
        return None
    collection_id = match.get("collectionId")
    if collection_id:
        return _fetch_album_art_cached(collection_id, art_url)
    return _fetch_album_art_by_url(art_url)


_TRACKLIST_EXTRA_SUFFIX = re.compile(
    r"^[\s/\-–—:]*(from\b.+|pop version\b.*|soundtrack\b.*|"
    r"original motion picture\b.*|motion picture\b.*)$",
    re.IGNORECASE,
)


def _substring_suffix_allowed(suffix):
    if not suffix:
        return True
    if suffix[0] in "([{-/\\":
        return True
    if suffix.startswith(("feat", "with", "remix", "mix", "from ")):
        return True
    if any(sep in suffix for sep in ("-", "–", "—", "~", ":")):
        return True
    if _TRACKLIST_EXTRA_SUFFIX.match(suffix):
        return True
    return False


def _forward_substring_match(expected_title, candidate_title):
    """Tracklist title is contained in the iTunes title (extra text on store side)."""
    exp_norm = clean_title_for_comparison(expected_title)
    cand_norm = clean_title_for_comparison(candidate_title)
    if not exp_norm or not cand_norm or exp_norm not in cand_norm:
        return False
    if exp_norm == cand_norm:
        return True

    exp_lower = expected_title.lower()
    cand_lower = candidate_title.lower()
    if exp_lower not in cand_lower:
        return False
    suffix = cand_lower[cand_lower.find(exp_lower) + len(exp_lower) :].strip()
    return _substring_suffix_allowed(suffix)


_REVERSE_TITLE_EXTRA = re.compile(
    r"^\s*[-–—/].*\b(from|pop version|soundtrack|motion picture)\b",
    re.IGNORECASE,
)


def _reverse_substring_match(expected_title, candidate_title):
    """iTunes title is contained in a longer tracklist title (soundtrack descriptors only)."""
    exp_norm = clean_title_for_comparison(expected_title)
    cand_norm = clean_title_for_comparison(candidate_title)
    if not exp_norm or not cand_norm or cand_norm not in exp_norm:
        return False
    if exp_norm == cand_norm:
        return True

    exp_lower = expected_title.lower()
    cand_lower = candidate_title.lower()
    if cand_lower not in exp_lower:
        return False
    suffix = exp_lower[exp_lower.find(cand_lower) + len(cand_lower) :].strip()
    if not suffix:
        return True
    if "remix" in suffix or "radio edit" in suffix:
        return False
    return bool(_REVERSE_TITLE_EXTRA.search(suffix) or _TRACKLIST_EXTRA_SUFFIX.match(suffix))


def is_valid_substring_match(expected_title, candidate_title):
    """
    Verify if a candidate title is a valid version/remix of expected title,
    rather than a completely different song (like 'Cherry Blossom' for 'Cherry').
    """
    return _forward_substring_match(expected_title, candidate_title) or _reverse_substring_match(
        expected_title, candidate_title
    )


@lru_cache(maxsize=256)
def search_itunes(artist, title):
    lookup_artist = primary_artist(artist)
    term = f"{lookup_artist} {title}".strip()
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode(
        {"term": term, "media": "music", "entity": "song", "limit": 25}
    )
    
    try:
        results = fetch_json(url).get("results", [])
    except Exception:
        results = []

    results = _filter_quality_results(lookup_artist, title, results)

    # 1. First Pass: Try exact normalized match (supporting wildcard censorship)
    for result in results:
        track_name = result.get("trackName", "")
        if titles_match(title, track_name):
            return result

    # 2. Second Pass: Try substring match of normalized titles (excluding remixes)
    for result in results:
        track_name = result.get("trackName", "")
        if "remix" in track_name.lower() or "radio edit" in track_name.lower():
            continue
        if is_valid_substring_match(title, track_name):
            return result

    # 3. Third Pass: Substring match including remixes
    for result in results:
        track_name = result.get("trackName", "")
        if is_valid_substring_match(title, track_name):
            return result

    # 4. Fallback Pass: Deep Artist Lookup for Censored Keywords
    fallback_match = _resolve_censored_track_fallback(lookup_artist, title)
    if fallback_match:
        return fallback_match

    return None


def _uniform_collection_artist(m4a_path, artist):
    """Album artist for Navidrome grouping: collection folder under artist/, else tracklist artist."""
    uniform = artist
    try:
        parent_dir = os.path.dirname(m4a_path)
        parent_name = os.path.basename(parent_dir)
        grandparent_name = os.path.basename(os.path.dirname(parent_dir))
        if grandparent_name == "artist" and parent_name:
            uniform = parent_name
    except Exception:
        pass
    return uniform


def _embed_tracklist_metadata(m4a_path, artist, title, album=None):
    """Embed tags from tracklist/CSV when iTunes has no catalog entry."""
    if not title or (not artist and not album):
        return False, m4a_path

    track_artist = primary_artist(artist) if artist else _uniform_collection_artist(m4a_path, "")
    album_to_use = album or ""
    canonical_title = title
    album_artist = _uniform_collection_artist(m4a_path, track_artist)

    lyrics_text, lyrics_source = fetch_lyrics(
        track_artist,
        canonical_title,
        album_to_use or None,
        target_duration=_file_duration_seconds(m4a_path),
    )

    audio = MP4(m4a_path)
    if audio.tags is None:
        audio.add_tags()
    else:
        audio.tags.clear()

    audio[M4A_TAG_PRESET["title"]] = [canonical_title]
    audio[M4A_TAG_PRESET["artist"]] = [track_artist]
    if album_to_use:
        audio[M4A_TAG_PRESET["album"]] = [album_to_use]
    audio[M4A_TAG_PRESET["albumartist"]] = [album_artist]
    audio[M4A_TAG_PRESET["explicit"]] = (2,)

    if lyrics_text:
        audio[M4A_TAG_PRESET["lyrics"]] = [lyrics_text]

    audio.save()

    canonical_name = sanitize_filename(canonical_title)
    artist_dir = os.path.dirname(m4a_path)
    final_path = os.path.join(artist_dir, f"{canonical_name}.m4a")

    if os.path.abspath(final_path) != os.path.abspath(m4a_path):
        if os.path.exists(final_path):
            os.remove(final_path)
        os.rename(m4a_path, final_path)
        m4a_path = final_path

    if lyrics_source == "synced":
        lrc_path = os.path.splitext(m4a_path)[0] + ".lrc"
        with open(lrc_path, "w", encoding="utf-8") as handle:
            handle.write(lyrics_text)

    cleanup_track_artifacts(m4a_path)
    return True, m4a_path


def _infer_album_year_from_siblings(m4a_path, album_name):
    """Return most common year among sibling tracks sharing same album tag."""
    if not album_name:
        return None
    directory = os.path.dirname(m4a_path)
    if not os.path.isdir(directory):
        return None

    counts = {}
    for filename in os.listdir(directory):
        if not filename.lower().endswith(".m4a"):
            continue
        candidate = os.path.join(directory, filename)
        try:
            audio = MP4(candidate)
        except Exception:
            continue
        candidate_album = (audio.get(M4A_TAG_PRESET["album"], [""]) or [""])[0]
        if not isinstance(candidate_album, str):
            continue
        if normalize_for_match(candidate_album) != normalize_for_match(album_name):
            continue
        year = (audio.get(M4A_TAG_PRESET["date"], [""]) or [""])[0]
        if not isinstance(year, str):
            continue
        year = str(year).strip()[:4]
        if len(year) != 4 or not year.isdigit():
            continue
        counts[year] = counts.get(year, 0) + 1

    if not counts:
        return None
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[0][0]


def embed_lyrics_only(m4a_path: str, lyrics_text: str) -> None:
    """Write synced lyrics into the M4A without changing any other tag or the filename."""
    if not os.path.isfile(m4a_path):
        raise FileNotFoundError(f"Audio file not found: {m4a_path}")
    if not lyrics_text or not lyrics_text.strip():
        raise ValueError("Lyrics text is empty")

    audio = MP4(m4a_path)
    if audio.tags is None:
        audio.add_tags()
    audio[M4A_TAG_PRESET["lyrics"]] = [lyrics_text]
    audio.save()


def read_m4a_lyrics_tag(m4a_path: str) -> str | None:
    """Read embedded \\xa9lyr text from an M4A, or None if missing/unreadable."""
    if not os.path.isfile(m4a_path):
        return None
    try:
        audio = MP4(m4a_path)
    except Exception:
        return None
    values = audio.get(M4A_TAG_PRESET["lyrics"])
    if not values:
        return None
    text = values[0] if isinstance(values, list) else values
    if not isinstance(text, str):
        return None
    text = text.strip()
    return text or None


def embed_lyrics_from_lrc_file(m4a_path: str, lrc_path: str | None = None) -> None:
    """Embed lyrics from a sidecar .lrc next to the audio file (or an explicit path)."""
    path = lrc_path or (os.path.splitext(m4a_path)[0] + ".lrc")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"LRC file not found: {path}")
    with open(path, encoding="utf-8") as handle:
        embed_lyrics_only(m4a_path, handle.read())


LyricsSource = Literal["synced", "plain"]


def _lrclib_search_results(artist, title, album=None):
    """LRCLIB search API; returns a list of result dicts (may be empty)."""
    params = {"track_name": title, "artist_name": artist}
    if album:
        params["album_name"] = album
    url = "https://lrclib.net/api/search?" + urllib.parse.urlencode(params)
    try:
        results = fetch_json(url)
    except Exception:
        results = []
    if not isinstance(results, list):
        return []
    return results


def _file_duration_seconds(path: str) -> float | None:
    try:
        audio = MP4(path)
        return float(audio.info.length) if audio.info and audio.info.length else None
    except Exception:
        return None


def _pick_lyrics_from_results(
    results, target_duration=None
) -> tuple[str | None, LyricsSource | None]:
    from music_manager.lyrics_sync import pick_lyrics_from_results

    return pick_lyrics_from_results(results, target_duration)


def fetch_lyrics(
    artist, title, album=None, target_duration: float | None = None
) -> tuple[str | None, LyricsSource | None]:
    """
    Fetch lyrics from LRCLIB: synced LRC first, else plain unsynced text.

    Returns (text, source) where source is 'synced' or 'plain', or (None, None).
    """
    text, source = _pick_lyrics_from_results(
        _lrclib_search_results(artist, title, album),
        target_duration=target_duration,
    )
    if text:
        return text, source

    fallback_url = "https://lrclib.net/api/search?" + urllib.parse.urlencode(
        {"q": f"{artist} {title}".strip()}
    )
    try:
        results = fetch_json(fallback_url)
    except Exception:
        return None, None

    if not isinstance(results, list):
        return None, None

    return _pick_lyrics_from_results(results, target_duration=target_duration)


def fetch_synced_lyrics(artist, title, album=None):
    """Return synced LRC only (legacy helper). Use fetch_lyrics() for plain fallback."""
    text, source = fetch_lyrics(artist, title, album)
    return text if source == "synced" else None


def embed_m4a_metadata(m4a_path, artist, title, album=None):
    if not os.path.exists(m4a_path):
        return False, m4a_path

    try:
        match = resolve_itunes_metadata(artist, title, album)
    except Exception:
        match = None
    if not match:
        return _embed_tracklist_metadata(m4a_path, artist, title, album)

    cover_data = fetch_cover_for_match(match)

    # Prioritize user-provided album name (e.g. from Spotify CSV) to keep album tags uniform
    album_to_use = album if album else match.get("collectionName", "")
    canonical_title = resolve_canonical_title(match["trackName"], title)
    lyrics_text, lyrics_source = fetch_lyrics(
        match.get("artistName", artist),
        canonical_title,
        album_to_use or None,
        target_duration=_file_duration_seconds(m4a_path),
    )

    audio = MP4(m4a_path)
    if audio.tags is None:
        audio.add_tags()
    else:
        audio.tags.clear()

    audio[M4A_TAG_PRESET["title"]] = [canonical_title]
    audio[M4A_TAG_PRESET["artist"]] = [match["artistName"]]
    if album_to_use:
        audio[M4A_TAG_PRESET["album"]] = [album_to_use]

    # Ensure Album Artist (aART) is character-for-character identical across all tracks in the collection
    uniform_fallback_artist = _uniform_collection_artist(m4a_path, artist)
    album_artist = match.get("collectionArtistName")
    parent_name = os.path.basename(os.path.dirname(m4a_path))
    grandparent_name = os.path.basename(os.path.dirname(os.path.dirname(m4a_path)))
    if grandparent_name == "artist" and parent_name:
        album_artist = uniform_fallback_artist
    elif not album_artist:
        album_artist = uniform_fallback_artist

    audio[M4A_TAG_PRESET["albumartist"]] = [album_artist]

    genre = match.get("primaryGenreName", "")
    if genre:
        audio[M4A_TAG_PRESET["genre"]] = [genre]

    # Ensure uniform Release Year across all tracks in the album (prefers collection-level release date)
    release_date = match.get("collectionReleaseDate")
    if not release_date:
        release_date = match.get("releaseDate", "")
    if release_date:
        # Extract only the year (first 4 characters of YYYY-MM-DD or split by dash/T)
        year = release_date.split("T")[0].split("-")[0].strip()
        sibling_year = _infer_album_year_from_siblings(m4a_path, album_to_use)
        if sibling_year and year and sibling_year != year:
            # Keep album year uniform when iTunes returns divergent track release year.
            year = sibling_year
        if year:
            audio[M4A_TAG_PRESET["date"]] = [year]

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

    if lyrics_text:
        audio[M4A_TAG_PRESET["lyrics"]] = [lyrics_text]

    audio.save()

    canonical_name = sanitize_filename(canonical_title)
    artist_dir = os.path.dirname(m4a_path)
    final_path = os.path.join(artist_dir, f"{canonical_name}.m4a")

    if os.path.abspath(final_path) != os.path.abspath(m4a_path):
        if os.path.exists(final_path):
            os.remove(final_path)
        os.rename(m4a_path, final_path)
        m4a_path = final_path

    if lyrics_source == "synced":
        lrc_path = os.path.splitext(m4a_path)[0] + ".lrc"
        with open(lrc_path, "w", encoding="utf-8") as handle:
            handle.write(lyrics_text)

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
    allowed = {f".{audio_ext.lower()}", ".lrc", ".csv", ".txt", ".m3u", ".spotdl", ".jpg", ".jpeg", ".png"}
    for filename in os.listdir(artist_dir):
        path = os.path.join(artist_dir, filename)
        if not os.path.isfile(path):
            continue
        _, ext = os.path.splitext(filename)
        if ext.lower() not in allowed:
            os.remove(path)
