# Mobile Download Side-System Design Document

A lightweight, zero-dependency mobile-accessible web interface and reactive REST API for triggering downloads and syncing playlists/artists in the main `music-manager` system.

---

## 1. Objectives & Boundary

The primary objective is to allow adding new songs to playlists or artist tracklists directly from a mobile device connected to the local network. 

### Boundary Principles
* **Complete Isolation:** The side-system does not alter any core execution logic of the `music-manager`.
* **Standard Interface:** It interacts with the main system solely by modifying local tracklist CSV files and spawning the standard CLI `sync` commands via synchronous subprocesses.
* **Zero Dependencies:** The web server runs on Python's built-in standard library (`http.server` with multithreading) to ensure no external package management overhead.

---

## 2. Server Configuration

* **Server Port:** `16969` (Always binds to `0.0.0.0` so it is accessible from the mobile device on the local network).
* **Serving Directory:** Serves a single inline static HTML/CSS/JS file for the mobile client.
* **Threading:** Uses `socketserver.ThreadingTCPServer` / `http.server.ThreadingHTTPServer` to prevent concurrent mobile tabs or sync requests from blocking each other.

---

## 3. The Handshake & Handoff Contract (API Specification)

### `POST /api/download`
Accepts a JSON payload from the mobile frontend.

#### Request Schema
```json
{
  "title": "Born to Die",
  "artist": "Lana Del Rey",
  "album": "Born to Die",
  "playlist": "Chill Hits",
  "create_playlist": false
}
```

* `title` (string, required): Song title.
* `artist` (string, required): Primary artist.
* `album` (string, optional): Album name.
* `playlist` (string, optional): If provided, target this playlist instead of the artist.
* `create_playlist` (boolean, optional): If `true`, creates a new playlist folder and CSV if not found.

#### Processing Steps (Synchronous Pipeline)
1. **Directory Resolution:**
   * If a `playlist` name is passed:
     * Check if `MUSIC_DIR/playlist/<Playlist Name>/` directory exists.
     * If not found and `create_playlist` is `false`, return `400 Bad Request` with error: `"Playlist does not exist. Please check the 'Create new playlist' box first."`
     * If not found and `create_playlist` is `true`, create `MUSIC_DIR/playlist/<Playlist Name>/` and seed it with a new `playlist.csv` (using standard headers: `"Track Name","Artist Name(s)","Album Name"`).
     * Set target CSV path to `MUSIC_DIR/playlist/<Playlist Name>/playlist.csv`.
   * If no `playlist` is passed:
     * Set target CSV path to `MUSIC_DIR/artist/<Artist Name>/tracks.csv` (creating directory if needed).
2. **Safe CSV Appending:**
   * If the target CSV file does not exist, initialize it with headers: `"Track Name","Artist Name(s)","Album Name"`.
   * If it already exists, read the header row to dynamically discover column indexes for the key fields (`Track Name`, `Artist Name(s)`, `Album Name`).
   * Write an aligned row to the CSV containing the new track details, leaving other columns blank to preserve existing file structure without overwriting or corrupting any columns.
3. **Trigger CLI Sync Subprocess:**
   * Spawn the standard sync process:
     * For Artists: `python main.py sync "<Artist Name>"`
     * For Playlists: `python main.py sync "<Playlist Name>" -p`
   * Wait for process termination.
4. **Outcome Mapping:**
   * Exit Code `0`: Return HTTP `200 OK` with JSON `{"ok": true, "message": "Downloaded successfully"}`.
   * Exit Code Non-zero: Parse stdout/stderr log output to extract the specific error reason and return HTTP `500 Internal Server Error` with JSON `{"ok": false, "reason": "<Reason>"}`.

---

## 4. Mobile User Interface (Visual Details)

The page served at `GET /` is a mobile-responsive single-page app styled with a premium, sleek dark-mode aesthetic (using standard CSS variables).

* **Header:** Sleek header branded "Music Manager Mobile".
* **Form Inputs:** Large, touch-friendly fields for Song Title, Artist Name, Album, Playlist, and the `[ ] Create new playlist` toggle.
* **Button:** Accent-colored, touch-friendly submit button ("Sync & Download").
* **Result Panel:** Animates a dynamic CSS spinner during execution, turning into a clean result badge:
  * **Success:** Green banner with checkmark.
  * **Error:** Red banner with warning sign and direct, clean error details.
