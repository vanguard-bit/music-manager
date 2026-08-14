# Homelab Music Stack

Self-hosted music library built around three pieces: **music-manager** builds and maintains the files, **Navidrome** indexes and streams them, and **Symfonium** (Android) is the playback client.

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         /mnt/hdd/music/                                 │
│   artist/<Artist>/*.m4a + *.lrc     playlist/<Name>/*.m3u               │
└───────────────▲───────────────────────────────────────▲─────────────────┘
                │ writes / maintains                      │ indexes / streams
                │                                         │
┌───────────────┴──────────────┐              ┌───────────┴─────────────────┐
│  music-manager               │              │  Navidrome                  │
│  /mnt/hdd/music-manager      │              │  :4533 (systemd)              │
│                              │              │  /var/lib/navidrome           │
│  CLI: bootstrap, sync,       │              │                             │
│       re-embed, repair-*     │              │  Subsonic / OpenSubsonic    │
│                              │              │  Web UI + API               │
│  Mobile server :16969        │              │  Auto-imports playlist/*    │
│  (music-manager-mobile)      │              └──────────────▲──────────────┘
└───────────────▲──────────────┘                             │
                │                                            │ OpenSubsonic
         Phone browser                                       │
         POST /api/download                          ┌───────┴────────┐
                                                     │  Symfonium     │
                                                     │  (Android)     │
                                                     └────────────────┘
```

---

## Components

### music-manager

Local pipeline that turns tracklists into tagged audio files.

| | |
|---|---|
| **Repo** | [github.com/vanguard-bit/music-manager](https://github.com/vanguard-bit/music-manager) (public) |
| **Install path** | `/mnt/hdd/music-manager` |
| **Library root** | `/mnt/hdd/music` (`MUSIC_DIR`) |
| **State** | SQLite at `/mnt/hdd/music/music_manager.db` |

**What it does:**

- Downloads audio from YouTube via `yt-dlp` (prefers official audio / Topic-style results; duration-matched when possible)
- Embeds tags and 1200×1200 artwork from the iTunes Search API
- Fetches synced lyrics from LRCLIB → sidecar `.lrc` + embedded lyrics tag
- Keeps one canonical `.m4a` per track under `artist/<Artist>/`
- Playlists are reference-only: no duplicate audio, exported as `.m3u` under `playlist/<Name>/`
- Tags are normalized for Navidrome/Symfonium album grouping (`Album`, `AlbumArtist`, release year)

**Typical commands:**

```bash
cd /mnt/hdd/music-manager
source .venv/bin/activate
export MUSIC_DIR=/mnt/hdd/music
export DB_PATH=/mnt/hdd/music/music_manager.db

music-manager bootstrap "Lana Del Rey"
music-manager sync "Lana Del Rey" --threads 5 --cookies-from-browser firefox
music-manager status "Lana Del Rey"
music-manager re-embed "Lana Del Rey" --all --threads 5   # fix tags, no re-download
music-manager repair-lyrics "Lana Del Rey" --dry-run      # fix LRC drift
```

**Mobile server** (`music-manager-mobile.service`, port **16969**):

- Lightweight web UI for requesting tracks from a phone
- Appends to tracklist CSVs and spawns `music-manager sync` in the background
- Runs after Navidrome and Tailscale; grouped under `audiomuse.target`

See [workflow.md](workflow.md) and [cli-reference.md](cli-reference.md) for full usage.

---

### Navidrome

Subsonic-compatible media server that indexes the same library tree music-manager writes to.

| | |
|---|---|
| **Binary** | `/usr/bin/navidrome` (native `.deb`, not Docker) |
| **Config** | `/etc/navidrome/navidrome.toml` |
| **Data** | `/var/lib/navidrome` (SQLite DB, cache, plugins) |
| **Music folder** | `/mnt/hdd/music/` |
| **Port** | `4533` (bound to `0.0.0.0`) |
| **Service** | `navidrome.service` (user `navidrome`) |

**Key settings:**

```toml
MusicFolder = "/mnt/hdd/music/"
PlaylistsPath = "playlist/*"
AutoImportPlaylists = true
ScanSchedule = "@every 1h"
SessionTimeout = "720h"
EnableSharing = true
```

Navidrome rescans the library hourly. New downloads from music-manager appear after the next scan (or trigger a manual scan from the web UI). Playlists under `playlist/*` are auto-imported as M3U references.

**Web UI:** log in with a Navidrome account (admin or regular user). Credentials are stored hashed in `/var/lib/navidrome/navidrome.db` — not in config files.

**Plugins enabled:** AudioMuse-AI (`audiomuseai.ndp`) for similar-artist / instant-mix features via a local API on port `18080`.

---

### Symfonium

Android music player that talks to Navidrome over the **OpenSubsonic** API. There is no Symfonium server component — configuration lives entirely on the phone.

**Server setup in Symfonium:**

| Field | Value |
|-------|-------|
| Server type | Subsonic / OpenSubsonic |
| Server URL | `http://loki.collie-rudd.ts.net:4533` (Tailscale) or `http://192.168.1.169:4533` (LAN) |
| Username | Navidrome user (e.g. `vanguard`) |
| Password | Navidrome password |

Symfonium receives synced lyrics embedded in the M4A tags and sidecar `.lrc` files that Navidrome exposes. Album artwork comes from embedded tags (Navidrome priority: `embedded, cover.*, folder.*, front.*`).

> **Spelling:** the Android app is **Symfonium** (one *n*). Older docs in this repo sometimes say "Symphonium".

---

## How they connect

| Step | What happens |
|------|--------------|
| 1. **Curate** | Export a Spotify playlist CSV or maintain `tracks.txt` / `playlist.csv` under `/mnt/hdd/music/` |
| 2. **Build** | `music-manager sync` downloads, tags, embeds lyrics, writes to `artist/<Artist>/` |
| 3. **Index** | Navidrome scans `/mnt/hdd/music/` (hourly or manual) |
| 4. **Play** | Symfonium streams from Navidrome; lyrics and album art come from embedded metadata |
| 5. **Request remotely** | Phone opens `http://<host>:16969`, submits a track → mobile server appends CSV → sync runs |

There is no direct API between music-manager and Navidrome. The **filesystem is the contract**: tagged `.m4a` files, `.lrc` sidecars, and `.m3u` playlists in a layout both tools understand.

---

## Directory layout

```
/mnt/hdd/music/
├── artist/
│   └── Lana Del Rey/
│       ├── playlist.csv          ← tracklist source (Spotify export or manual)
│       ├── Born To Die.m4a       ← canonical audio (one copy per track)
│       └── Born To Die.lrc       ← synced lyrics sidecar
├── playlist/
│   └── Chill Hits/
│       ├── playlist.csv
│       ├── Chill Hits.m3u        ← reference paths, no duplicate audio
│       └── Chill Hits.missing.csv
└── music_manager.db              ← music-manager SQLite state
```

**Design choices for this stack:**

- **Reference-only playlists** — playlist rows point at files in `artist/`, so Navidrome never indexes the same audio twice under different paths
- **Flat artist folders** — all tracks for an artist live in one directory; album grouping relies on embedded tags, not folder nesting
- **Uniform tags** — `Album`, `AlbumArtist`, and release year must match exactly across siblings or Navidrome/Symfonium will split albums

See [workflow.md § Navidrome & Symphonium](workflow.md#navidrome--symphonium-naming-compliance) for tag compliance details.

---

## Network access

| Service | Port | LAN | Tailscale |
|---------|------|-----|-----------|
| Navidrome | 4533 | `http://192.168.1.169:4533` | `http://loki.collie-rudd.ts.net:4533` |
| music-manager mobile | 16969 | `http://192.168.1.169:16969` | `http://loki.collie-rudd.ts.net:16969` |
| AudioMuse-AI | 18080 | `http://192.168.1.169:18080` | — |

Navidrome and the mobile server are reached **directly by port** over LAN or Tailscale. They are not proxied through Caddy.

**Host:** `loki` — Tailscale `100.108.199.98`, LAN `192.168.1.169`

---

## systemd services

| Unit | Role | Depends on |
|------|------|------------|
| `navidrome.service` | Index and stream library | — |
| `music-manager-mobile.service` | Phone-friendly download UI | `navidrome.service`, `tailscaled.service` |
| `audiomuse.target` | Groups AudioMuse + mobile server | — |

```bash
# Status
systemctl status navidrome music-manager-mobile

# Restart after config changes
sudo systemctl restart navidrome
systemctl restart music-manager-mobile

# Navidrome logs
journalctl -u navidrome -f
```

---

## Common workflows

### Add a new artist

```bash
mkdir -p "/mnt/hdd/music/artist/New Artist"
# Drop playlist.csv (Spotify export) into the folder
music-manager bootstrap "New Artist"
music-manager sync "New Artist" --cookies-from-browser firefox
# Wait for Navidrome scan, or trigger manual scan in web UI
```

### Update a playlist from Spotify

```bash
music-manager pull-playlist "Chill Hits" \
  --url "https://open.spotify.com/playlist/…" \
  --browser firefox --sync --cookies-from-browser firefox
```

### Fix tags without re-downloading

```bash
music-manager re-embed "Lana Del Rey" --all --threads 5
# Navidrome picks up tag changes on next scan
```

### Fix lyrics that drifted (YT intro, wrong cut)

```bash
music-manager repair-lyrics "Lana Del Rey" --dry-run    # inspect
music-manager repair-lyrics "Lana Del Rey"              # apply offset fix
music-manager repair-lyrics "Lana Del Rey" --redownload # wrong audio cut
```

### Request a song from your phone

1. Open `http://loki.collie-rudd.ts.net:16969` (Tailscale) or LAN equivalent
2. Submit artist + title (+ optional album / playlist)
3. Mobile server appends the tracklist CSV and runs sync
4. Track appears in Navidrome after the next library scan

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| Album split into many entries in Symfonium | Mismatched `Album`, `AlbumArtist`, or year tags | `music-manager re-embed --all`; check [tag compliance](workflow.md#navidrome--symphonium-naming-compliance) |
| Lyrics out of sync | YT download longer than studio cut; wrong LRCLIB match | `music-manager repair-lyrics`; see [metadata-and-lyrics.md](metadata-and-lyrics.md) |
| Track missing in Navidrome | Scan not run yet, or file outside music folder | Trigger manual scan; verify path under `/mnt/hdd/music/artist/` |
| Duplicate tracks in Navidrome | Old duplicate audio files on disk | Use reference-only playlists; run `music-manager delete` / `cleanup-playlist-links` |
| YouTube rate limits | Missing or stale cookies | `--cookies-from-browser firefox` or export to `songs/ytcookies.txt` |
| Symfonium can't connect | Wrong URL or credentials | Use Tailscale hostname + port 4533; verify Navidrome user in web UI |

**Useful scripts:**

```bash
# Classify tracks Navidrome reports as missing
python scripts/check_navidrome_missing.py

# DB inspection / cleanup
python scripts/db_admin.py inspect
```

---

## Related docs

| Document | Contents |
|----------|----------|
| [workflow.md](workflow.md) | Step-by-step music-manager tasks |
| [cli-reference.md](cli-reference.md) | All commands and flags |
| [architecture.md](architecture.md) | Module design, dedup, playlist model |
| [metadata-and-lyrics.md](metadata-and-lyrics.md) | iTunes / LRCLIB / YouTube sources |
| [../README.md](../README.md) | music-manager install and quick start |
