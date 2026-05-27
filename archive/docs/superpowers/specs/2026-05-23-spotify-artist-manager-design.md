# Spotify Artist Discography Manager Spec (Playlist-Sourced)

An advanced, flexible, and interactive CLI/TUI utility to search, download, and sync the complete discographies of Spotify artists using `spotdl 4.4.0` and `uv` using curated playlist URLs.

## 1. Context & Motivation
Due to Spotify's recent API restrictions (effective February 2026), calling `spotdl artist:<name>` or artist URLs triggers severe rate-limiting and structural bugs in data retrieval.
To bypass this limitation and maintain maximum reliability, the tool will download/sync songs via a **Spotify Playlist URL** (e.g., a "This Is <Artist>" playlist or a curated complete discography playlist) while using the **Artist Name** as a required input to organize the output folders and sync files.

This tool:
1. Manages Spotify credentials in a `.env` file securely.
2. Accepts both:
   * **Artist Name** (Required): Used to create the directory `songs/<Artist Name>/` and name the sync file `songs/<Artist Name>/<Artist Name>.spotdl`.
   * **Spotify Playlist URL/URI** (Required for fetching): Used as the track source to compile/sync the song lists.
3. Provides granular control over the lifecycle (Search/Save lists, Download, Sync, or any combination).
4. Maintains clean folder organization per artist: `songs/<Artist Name>/`.

---

## 2. Technical Stack
* **Python 3.13 / 3.12** (Virtual environment at `env/`)
* **uv** for fast package/environment management
* **spotdl 4.4.0** (installed in `env/`)
* **rich** for premium terminal rendering, tables, and colors
* **python-dotenv** for managing the `.env` credentials file

---

## 3. Directory Layout
All outputs are structured under the artist's specific directory:
```
/mnt/hdd/songs/spotify-dl/
├── .env                  # Stores Client ID, Secret, Genius Token
├── requirements.txt      # Current packages
├── env/                  # Virtual environment
├── artist_manager.py     # Main tool script
└── songs/
    ├── ytcookies.txt     # Cookies passed automatically to yt-dlp if present
    └── <Artist Name>/
        ├── <Artist Name>.spotdl  # The spotdl sync list sourced from the playlist
        └── [Downloaded audio files] (*.mp3, etc.)
```

---

## 4. Input Parsing & Normalization
The tool requires two main inputs:
1. **Artist Name**: e.g., `Taylor Swift`
   * Normalized to a clean directory name: `songs/Taylor Swift/`
   * Sync file created as: `songs/Taylor Swift/Taylor Swift.spotdl`
2. **Spotify Playlist URL/URI**: `https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O?si=...`
   * Accepted directly and passed to `spotdl save` as the track source.

---

## 5. Granular Action Lifecycle
Users can perform one or a combination of the following actions:

| Action | flag (`-a`) | spotdl Command executed | Description |
|---|---|---|---|
| **Search/Save Only** | `search` | `spotdl save --save-file "songs/<Artist Name>/<Artist Name>.spotdl" "<Playlist URL>"` | Fetches playlist tracks and creates/updates the `.spotdl` list. No downloading. |
| **Download Only** | `download` | `spotdl download "songs/<Artist Name>/<Artist Name>.spotdl"` | Downloads songs specified in the existing `.spotdl` file. |
| **Sync** | `sync` | `spotdl sync "songs/<Artist Name>/<Artist Name>.spotdl"` | Syncs directory (deletes missing, downloads new). |
| **Search & Download** | `search-download` | Runs `search` then `download` | Fetches playlist first to compile/update the `.spotdl` file, then downloads. |
| **Search & Sync** | `search-sync` | Runs `search` then `sync` | Fetches/updates the `.spotdl` file, then syncs/downloads. |

### spotdl Parameters Passed Automatically:
* `--client-id` and `--client-secret` (from `.env` if configured)
* `--yt-dlp-args "--cookies songs/ytcookies.txt"` (if `songs/ytcookies.txt` exists)
* `--output "songs/<Artist Name>/{title} - {artists} ({album}).{output-ext}"`

---

## 6. Execution Modes

### Mode A: Interactive TUI (No arguments)
When run as `python artist_manager.py`:
1. Loads `.env`. If `SPOTIFY_CLIENT_ID` or `SPOTIFY_CLIENT_SECRET` are missing, prompts the user to input them and saves them to `.env` automatically.
2. Prompts for **Artist Name**.
3. Prompts for **Playlist URL** (optional if only running `download` or `sync` on an existing list, otherwise required).
4. Asks for the action lifecycle (e.g. 1. Search & Download, 2. Search Only, 3. Download Only, 4. Sync).
5. Executes the selected actions, showing a beautiful progress panel.

### Mode B: CLI Arguments Mode (Automation)
Run with command-line arguments to bypass menus:
```bash
# General CLI Command
python artist_manager.py -n <artist_name> -q <playlist_url> -a <action>

# Optional Flags
  -n, --name TEXT          Artist name (used for directory and file naming) [Required]
  -q, --query TEXT         Spotify Playlist URL or URI [Required for search actions]
  -a, --action TEXT        search, download, sync, search-download, search-sync [Default: search-download]
  -o, --output-dir PATH    Override default output directory (songs/<Artist Name>)
  --cookies PATH           Path to cookies file (defaults to songs/ytcookies.txt)
```

---

## 7. Verification Plan
1. **Credentials verification**: Verify that running the script validates the `.env` contents correctly.
2. **Search validation**: Perform a `search` action for a specific artist name and playlist URL, verifying the `.spotdl` sync file is successfully generated.
3. **Execution logs**: Confirm that `spotdl` is called with the personal `client-id` and `client-secret` correctly.
