"""
Spotify playlist source — browser session (sp_dc + Pathfinder GraphQL).

NOT imported by core modules. Only called from music_manager.playlist_pull.
Depends on: playlist_contract, pyotp, requests, yt-dlp (cookies).
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse, unquote

import pyotp
import requests

from music_manager.playlist_contract import TrackEntry, make_track_entry

SOURCE_PATHFINDER = "spotify:pathfinder"
SOURCE_EMBED = "spotify:embed"
SOURCE_REST_V1 = "spotify:rest_v1"

TOKEN_URL = "https://open.spotify.com/api/token"
SERVER_TIME_URL = "https://open.spotify.com/"
PLAYLIST_EMBED_URL = "https://open.spotify.com/embed/playlist/{playlist_id}"
PLAYLIST_TRACKS_URL = "https://api.spotify.com/v1/playlists/{playlist_id}/tracks"
PATHFINDER_URL = "https://api-partner.spotify.com/pathfinder/v2/query"
GRAPHQL_PLAYLIST_HASH = "346811f856fb0b7e4f6c59f8ebea78dd081c6e2fb01b77c954b26259d5fc6763"
DEFAULT_SECRET_DICT_URL = (
    "https://raw.githubusercontent.com/xyloflake/spot-secrets-go/main/secrets/secretDict.json"
)
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"
)
_BUILTIN_SECRET_CIPHER_DICT = {
    "61": [44, 55, 47, 42, 70, 40, 34, 114, 76, 74, 50, 111, 120, 97, 75, 76, 94, 102, 43, 69, 49, 120, 118, 80, 64, 78],
}
_SPOTIFY_PLAYLIST_ID_RE = re.compile(
    r"(?:open\.spotify\.com/playlist/|spotify:playlist:)([A-Za-z0-9]{22})"
)


@dataclass(frozen=True)
class SpotifyFetchResult:
    entries: list[TrackEntry]
    source: str


def parse_playlist_id(url_or_id: str) -> str:
    value = (url_or_id or "").strip()
    if not value:
        raise ValueError("Spotify playlist URL or ID is required")
    if re.fullmatch(r"[A-Za-z0-9]{22}", value):
        return value
    match = _SPOTIFY_PLAYLIST_ID_RE.search(value)
    if match:
        return match.group(1)
    raise ValueError(f"Could not parse Spotify playlist ID from: {url_or_id}")


def fetch(playlist_url_or_id: str, cookies_from_browser: str) -> SpotifyFetchResult:
    """
    Fetch playlist tracks from Spotify.

    Returns entries plus a source tag (pathfinder / embed / rest_v1) for logging.
    """
    playlist_id = parse_playlist_id(playlist_url_or_id)
    last_error: Exception | None = None
    sp_dc = _extract_sp_dc_from_browser(cookies_from_browser)

    cipher_attempts: list[dict] = []
    try:
        cipher_attempts.append(_load_secret_cipher_dict())
    except Exception as exc:
        last_error = exc
        cipher_attempts.append(_BUILTIN_SECRET_CIPHER_DICT)

    token_data = None
    for cipher in cipher_attempts:
        try:
            token_data = _get_web_player_access_token(sp_dc, cipher_dict=cipher)
            break
        except Exception as exc:
            last_error = exc

    if token_data:
        try:
            entries = _fetch_via_pathfinder(token_data, playlist_id)
            if entries:
                return SpotifyFetchResult(entries=entries, source=SOURCE_PATHFINDER)
        except Exception as exc:
            last_error = exc

    try:
        entries = _fetch_via_embed(playlist_id)
        if entries:
            return SpotifyFetchResult(entries=entries, source=SOURCE_EMBED)
    except Exception as exc:
        last_error = exc

    if not token_data:
        raise RuntimeError(
            f"Could not obtain Spotify web-player token: {last_error}"
        ) from last_error

    entries = _fetch_via_rest_v1(token_data, playlist_id)
    if entries:
        return SpotifyFetchResult(entries=entries, source=SOURCE_REST_V1)

    raise RuntimeError(
        f"Playlist '{playlist_id}' returned no tracks ({last_error})"
    ) from last_error


def _secret_dict_url() -> str:
    return os.getenv("SPOTIFY_SECRET_DICT_URL", DEFAULT_SECRET_DICT_URL).strip()


def _load_secret_cipher_dict() -> dict:
    url = _secret_dict_url()
    if url.startswith("file:"):
        parsed = urlparse(url)
        path = unquote(parsed.path)
        if parsed.netloc:
            path = f"/{parsed.netloc}{path}"
        path = os.path.expanduser(os.path.expandvars(path))
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    else:
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    if not isinstance(data, dict) or not data:
        raise ValueError("Secret cipher dict is empty or invalid")
    return {str(k): list(v) for k, v in data.items()}


def _fetch_server_time(user_agent: str) -> int:
    resp = requests.head(
        SERVER_TIME_URL,
        headers={"User-Agent": user_agent, "Accept": "*/*"},
        timeout=10,
    )
    resp.raise_for_status()
    date_hdr = resp.headers.get("Date")
    if not date_hdr:
        raise RuntimeError("Spotify server time response missing Date header")
    return int(parsedate_to_datetime(date_hdr).timestamp())


def _generate_totp(cipher_dict: dict, totp_ver=None):
    ver = totp_ver or max(int(v) for v in cipher_dict)
    ver_key = str(ver)
    if ver_key not in cipher_dict:
        raise ValueError(f"TOTP version {ver} not in secret cipher dict")
    secret_cipher_bytes = cipher_dict[ver_key]
    transformed = [e ^ ((t % 33) + 9) for t, e in enumerate(secret_cipher_bytes)]
    joined = "".join(str(num) for num in transformed)
    secret = base64.b32encode(bytes.fromhex(joined.encode().hex())).decode().rstrip("=")
    return pyotp.TOTP(secret, digits=6, interval=30), ver


def _extract_sp_dc_from_browser(browser_name: str) -> str:
    from yt_dlp.cookies import extract_cookies_from_browser

    jar = extract_cookies_from_browser(browser_name)
    for cookie in jar:
        if cookie.name == "sp_dc" and "spotify.com" in (cookie.domain or ""):
            return cookie.value
    raise RuntimeError(
        f"No sp_dc cookie for spotify.com in browser '{browser_name}'. "
        "Log into https://open.spotify.com in that browser first."
    )


def _get_web_player_access_token(sp_dc: str, cipher_dict=None, user_agent=None) -> dict:
    ua = user_agent or DEFAULT_USER_AGENT
    secrets_map = cipher_dict or _load_secret_cipher_dict() or _BUILTIN_SECRET_CIPHER_DICT
    server_time = _fetch_server_time(ua)
    totp_obj, ver = _generate_totp(secrets_map)
    otp_value = totp_obj.at(server_time)
    params = {
        "reason": "transport",
        "productType": "web-player",
        "totp": otp_value,
        "totpServer": otp_value,
        "totpVer": ver,
    }
    headers = {
        "User-Agent": ua,
        "Accept": "application/json",
        "Referer": "https://open.spotify.com/",
        "App-Platform": "WebPlayer",
        "Cookie": f"sp_dc={sp_dc}",
    }
    session = requests.Session()
    resp = session.get(TOKEN_URL, params=params, headers=headers, timeout=15)
    if not resp.ok:
        params["reason"] = "init"
        resp = session.get(TOKEN_URL, params=params, headers=headers, timeout=15)
    resp.raise_for_status()
    token = resp.json().get("accessToken")
    if not token:
        raise RuntimeError("Spotify token response did not include accessToken")
    return {"access_token": token}


def _fetch_via_embed(playlist_id: str, user_agent=None) -> list[TrackEntry]:
    ua = user_agent or DEFAULT_USER_AGENT
    resp = requests.get(
        PLAYLIST_EMBED_URL.format(playlist_id=playlist_id),
        headers={"User-Agent": ua, "Accept": "text/html"},
        timeout=30,
    )
    resp.raise_for_status()
    match = re.search(
        r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>',
        resp.text,
        re.DOTALL,
    )
    if not match:
        raise RuntimeError("Spotify embed page did not include playlist JSON")
    payload = json.loads(match.group(1))
    entity = payload["props"]["pageProps"]["state"]["data"]["entity"]
    entries = []
    for item in entity.get("trackList") or []:
        title = item.get("title")
        artist = (item.get("subtitle") or "").replace("\xa0", " ").strip()
        if title and artist:
            entries.append(make_track_entry(artist, title, album=None))
    return entries


def _fetch_via_pathfinder(token_data: dict, playlist_id: str, user_agent=None) -> list[TrackEntry]:
    ua = user_agent or DEFAULT_USER_AGENT
    headers = {
        "Authorization": f"Bearer {token_data['access_token']}",
        "Content-Type": "application/json",
        "User-Agent": ua,
        "Referer": "https://open.spotify.com/",
        "Origin": "https://open.spotify.com",
        "App-Platform": "WebPlayer",
    }
    entries: list[TrackEntry] = []
    offset = 0
    limit = 100
    while True:
        body = {
            "variables": {
                "uri": f"spotify:playlist:{playlist_id}",
                "offset": offset,
                "limit": limit,
                "enableWatchFeedEntrypoint": True,
            },
            "operationName": "fetchPlaylist",
            "extensions": {
                "persistedQuery": {"version": 1, "sha256Hash": GRAPHQL_PLAYLIST_HASH},
            },
        }
        resp = requests.post(PATHFINDER_URL, headers=headers, json=body, timeout=30)
        if resp.status_code == 429:
            time.sleep(min(int(resp.headers.get("Retry-After", "3")), 10))
            resp = requests.post(PATHFINDER_URL, headers=headers, json=body, timeout=30)
        resp.raise_for_status()
        content = resp.json()["data"]["playlistV2"]["content"]
        items = content.get("items") or []
        for item in items:
            track = (item.get("itemV2") or {}).get("data") or {}
            if track.get("__typename") in (None, "NotFound"):
                continue
            title = track.get("name")
            artists = ", ".join(
                a.get("profile", {}).get("name", "")
                for a in (track.get("artists") or {}).get("items", [])
                if a.get("profile", {}).get("name")
            )
            album = (track.get("albumOfTrack") or {}).get("name")
            if title and artists:
                entries.append(make_track_entry(artists, title, album=album))
        total = content.get("totalCount")
        offset += len(items)
        if not items or len(items) < limit or (total is not None and offset >= total):
            break
        time.sleep(0.15)
    return entries


def _fetch_via_rest_v1(token_data: dict, playlist_id: str) -> list[TrackEntry]:
    headers = {"Authorization": f"Bearer {token_data['access_token']}"}
    url = PLAYLIST_TRACKS_URL.format(playlist_id=playlist_id)
    entries: list[TrackEntry] = []
    offset = 0
    while True:
        last_resp = None
        for attempt in range(4):
            resp = requests.get(
                url,
                headers=headers,
                params={"offset": offset, "limit": 100},
                timeout=30,
            )
            last_resp = resp
            if resp.status_code == 429 and attempt < 3:
                time.sleep(min(int(resp.headers.get("Retry-After", "2")), 10))
                continue
            resp.raise_for_status()
            page = resp.json()
            break
        else:
            last_resp.raise_for_status()
        items = page.get("items") or []
        for item in items:
            track = item.get("track")
            if not track or track.get("is_local"):
                continue
            title = track.get("name")
            artists = ", ".join(
                a["name"] for a in track.get("artists", []) if a.get("name")
            )
            album = (track.get("album") or {}).get("name")
            if title and artists:
                entries.append(make_track_entry(artists, title, album=album))
        if not page.get("next"):
            break
        offset += len(items)
    return entries
