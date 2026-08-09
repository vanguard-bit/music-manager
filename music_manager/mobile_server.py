import os
import csv
import json
import socket
import subprocess
import logging
from logging.handlers import RotatingFileHandler
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from music_manager.config import MUSIC_DIR
from music_manager.sources.csv_appender import append_track_to_csv

# Setup logger
log_file = os.path.join(MUSIC_DIR, "mobile_server.log")
os.makedirs(MUSIC_DIR, exist_ok=True)

logger = logging.getLogger("mobile_server")
logger.setLevel(logging.INFO)

# Create standard format
formatter = logging.Formatter(
    "[%(asctime)s] %(levelname)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
)

# Stream handler to print to terminal
console_handler = logging.StreamHandler()
console_handler.setFormatter(formatter)
logger.addHandler(console_handler)

# Rolling file handler to write to mobile_server.log
try:
    file_handler = RotatingFileHandler(
        log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
except Exception as e:
    print(f"Warning: Could not configure log file at {log_file}: {e}")

INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Music Manager Mobile</title>
    <style>
        :root {
            --bg: #121214;
            --card: #1a1a1e;
            --text: #e1e1e6;
            --dim: #8d8d99;
            --primary: #00b37e;
            --primary-hover: #00875f;
            --error: #f75a68;
            --border: #29292e;
        }
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body {
            background-color: var(--bg);
            color: var(--text);
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            display: flex;
            flex-direction: column;
            align-items: center;
            min-height: 100vh;
            padding: 20px;
        }
        .container {
            width: 100%;
            max-width: 480px;
            background-color: var(--card);
            border: 1px solid var(--border);
            border-radius: 8px;
            padding: 24px;
            box-shadow: 0 4px 12px rgba(0,0,0,0.5);
            margin-top: 20px;
        }
        h1 { font-size: 1.5rem; margin-bottom: 20px; text-align: center; color: var(--text); }
        .field { margin-bottom: 16px; }
        label { display: block; margin-bottom: 6px; font-size: 0.875rem; color: var(--dim); }
        input[type="text"] {
            width: 100%;
            padding: 12px;
            background-color: var(--bg);
            border: 1px solid var(--border);
            border-radius: 6px;
            color: var(--text);
            font-size: 1rem;
            outline: none;
        }
        input[type="text"]:focus { border-color: var(--primary); }
        .checkbox-field {
            display: flex;
            align-items: center;
            gap: 8px;
            margin-bottom: 20px;
            cursor: pointer;
            font-size: 0.9rem;
            user-select: none;
        }
        input[type="checkbox"] {
            width: 18px;
            height: 18px;
            accent-color: var(--primary);
            cursor: pointer;
        }
        button {
            width: 100%;
            padding: 14px;
            background-color: var(--primary);
            border: none;
            border-radius: 6px;
            color: #fff;
            font-size: 1rem;
            font-weight: bold;
            cursor: pointer;
            transition: background 0.2s;
        }
        button:hover { background-color: var(--primary-hover); }
        button:disabled { background-color: var(--border); color: var(--dim); cursor: not-allowed; }
        .status {
            margin-top: 20px;
            padding: 12px;
            border-radius: 6px;
            display: none;
            font-size: 0.95rem;
            line-height: 1.4;
        }
        .status.loading {
            background-color: var(--border);
            color: var(--text);
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 10px;
        }
        .status.success { background-color: rgba(0, 179, 126, 0.15); color: #04d361; border: 1px solid #00b37e; }
        .status.error { background-color: rgba(247, 90, 104, 0.15); color: #f75a68; border: 1px solid var(--error); }
        .spinner {
            width: 16px;
            height: 16px;
            border: 2px solid var(--dim);
            border-top-color: var(--text);
            border-radius: 50%;
            animation: spin 0.8s linear infinite;
        }
        @keyframes spin { to { transform: rotate(360deg); } }
    </style>
</head>
<body>
    <div class="container">
        <h1>Music Manager Mobile</h1>
        <form id="downloadForm">
            <div class="field">
                <label for="title">Song Title *</label>
                <input type="text" id="title" required placeholder="" autocomplete="on">
            </div>
            <div class="field">
                <label for="artist">Artist Name *</label>
                <input type="text" id="artist" required placeholder="" list="artist-list" autocomplete="on">
                <datalist id="artist-list"></datalist>
            </div>
            <div class="field">
                <label for="album">Album Name (Optional)</label>
                <input type="text" id="album" placeholder="" list="album-list" autocomplete="on">
                <datalist id="album-list"></datalist>
            </div>
            <div class="field">
                <label for="playlist">Playlist Name (Optional)</label>
                <input type="text" id="playlist" placeholder="" list="playlist-list" autocomplete="on">
                <datalist id="playlist-list"></datalist>
            </div>
            <div class="checkbox-field" id="checkboxWrapper" style="display: none;">
                <input type="checkbox" id="create_playlist">
                <label for="create_playlist" style="display: inline; margin: 0;">Create playlist if it does not exist</label>
            </div>
            <button type="submit" id="submitBtn">Sync & Download</button>
        </form>
        <div id="statusBox" class="status"></div>
    </div>
    <script>
        const form = document.getElementById('downloadForm');
        const playlistInput = document.getElementById('playlist');
        const checkboxWrapper = document.getElementById('checkboxWrapper');
        const statusBox = document.getElementById('statusBox');
        const submitBtn = document.getElementById('submitBtn');

        playlistInput.addEventListener('input', () => {
            checkboxWrapper.style.display = playlistInput.value.trim() ? 'flex' : 'none';
        });

        async function loadCompletions() {
            try {
                const res = await fetch('/api/completions');
                if (!res.ok) return;
                const data = await res.json();
                if (data.ok) {
                    populateDatalist('artist-list', data.artists);
                    populateDatalist('playlist-list', data.playlists);
                    populateDatalist('album-list', data.albums);
                }
            } catch (err) {
                console.error('Failed to load completions', err);
            }
        }

        function populateDatalist(id, items) {
            const list = document.getElementById(id);
            if (!list) return;
            list.innerHTML = '';
            items.forEach(item => {
                const opt = document.createElement('option');
                opt.value = item;
                list.appendChild(opt);
            });
        }

        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            statusBox.className = 'status loading';
            statusBox.style.display = 'flex';
            statusBox.innerHTML = '<div class="spinner"></div> Syncing & Downloading track...';
            submitBtn.disabled = true;

            const payload = {
                title: document.getElementById('title').value.trim(),
                artist: document.getElementById('artist').value.trim(),
                album: document.getElementById('album').value.trim(),
                playlist: playlistInput.value.trim(),
                create_playlist: document.getElementById('create_playlist').checked
            };

            try {
                const res = await fetch('/api/download', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                const data = await res.json();
                if (res.ok && data.ok) {
                    statusBox.className = 'status success';
                    statusBox.textContent = `✓ "${payload.title}" successfully synced: ${data.message || 'Downloaded successfully'}!`;
                    form.reset();
                    checkboxWrapper.style.display = 'none';
                    loadCompletions(); // Refresh autocomplete choices
                } else {
                    statusBox.className = 'status error';
                    statusBox.textContent = `✗ Failed: ${data.reason || 'Unknown error'}`;
                }
            } catch (err) {
                statusBox.className = 'status error';
                statusBox.textContent = '✗ Network error connecting to the server.';
            } finally {
                submitBtn.disabled = false;
            }
        });

        document.addEventListener('DOMContentLoaded', loadCompletions);
    </script>
</body>
</html>
"""


class MobileHTTPHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        logger.info(
            f"{self.client_address[0]} - {self.command} {self.path} - {format % args}"
        )

    def do_GET(self):
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(INDEX_HTML.encode("utf-8"))
        elif self.path == "/api/completions":
            try:
                from music_manager.database import get_db_connection

                with get_db_connection() as conn:
                    cursor = conn.cursor()
                    cursor.execute(
                        "SELECT name FROM artists WHERE is_playlist = 0 ORDER BY name COLLATE NOCASE"
                    )
                    artists = [row["name"] for row in cursor.fetchall()]

                    cursor.execute(
                        "SELECT name FROM artists WHERE is_playlist = 1 ORDER BY name COLLATE NOCASE"
                    )
                    playlists = [row["name"] for row in cursor.fetchall()]

                    cursor.execute(
                        "SELECT DISTINCT album FROM tracks WHERE album IS NOT NULL AND album != '' ORDER BY album COLLATE NOCASE"
                    )
                    albums = [row["album"] for row in cursor.fetchall()]

                data = {
                    "ok": True,
                    "artists": artists,
                    "playlists": playlists,
                    "albums": albums,
                }

                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps(data).encode("utf-8"))
            except Exception as exc:
                logger.exception("Failed to fetch completions from database")
                self.send_response(500)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(
                    json.dumps({"ok": False, "reason": str(exc)}).encode("utf-8")
                )
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path == "/api/download":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                logger.error(
                    f"{self.client_address[0]} - Failed to parse POST JSON payload"
                )
                self.send_response(400)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(
                    json.dumps({"ok": False, "reason": "Invalid JSON payload"}).encode(
                        "utf-8"
                    )
                )
                return

            title = data.get("title", "").strip()
            artist = data.get("artist", "").strip()
            album = data.get("album", "").strip() or None
            playlist = data.get("playlist", "").strip() or None
            create_playlist = bool(data.get("create_playlist", False))

            if not title or not artist:
                logger.warning(
                    f"{self.client_address[0]} - Submission rejected: Title and Artist are required."
                )
                self.send_response(400)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {"ok": False, "reason": "Title and Artist Name are required."}
                    ).encode("utf-8")
                )
                return

            logger.info(
                f"{self.client_address[0]} - Received download request: Title='{title}', Artist='{artist}', Album='{album}', Playlist='{playlist}', CreateNew='{create_playlist}'"
            )
            ok, reason = execute_sync_pipeline(
                title, artist, album, playlist, create_playlist
            )
            if ok:
                logger.info(
                    f"{self.client_address[0]} - Download successful: '{title}' by '{artist}'"
                )
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {"ok": True, "message": "Downloaded successfully"}
                    ).encode("utf-8")
                )
            else:
                logger.error(
                    f"{self.client_address[0]} - Download failed: '{title}' by '{artist}'. Reason: {reason}"
                )
                self.send_response(400)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(
                    json.dumps({"ok": False, "reason": reason}).encode("utf-8")
                )
        else:
            self.send_response(404)
            self.end_headers()


def execute_sync_pipeline(
    title: str,
    artist: str,
    album: str | None,
    playlist: str | None,
    create_playlist: bool,
) -> tuple[bool, str]:
    import glob

    if playlist:
        collection_dir = os.path.join(MUSIC_DIR, "playlist", playlist)
        if not os.path.isdir(collection_dir):
            if not create_playlist:
                return (
                    False,
                    f"Playlist '{playlist}' does not exist. Please check the 'Create new playlist' box first.",
                )
            logger.info(f"Creating new playlist directory: {collection_dir}")
            os.makedirs(collection_dir, exist_ok=True)
        default_csv_name = "playlist.csv"
    else:
        collection_dir = os.path.join(MUSIC_DIR, "artist", artist)
        os.makedirs(collection_dir, exist_ok=True)
        default_csv_name = "tracks.csv"

    # Discover existing CSV file in the directory (excluding report files)
    csv_files = [
        f
        for f in glob.glob(os.path.join(collection_dir, "*.csv"))
        if not (
            f.endswith(".missing.csv")
            or "discard" in os.path.basename(f).lower()
            or "conflict" in os.path.basename(f).lower()
        )
    ]
    if csv_files:
        # Prefer the default CSV name if it exists, otherwise use the first CSV file found
        prefer_path = os.path.join(collection_dir, default_csv_name)
        if prefer_path in csv_files:
            csv_path = prefer_path
        else:
            csv_path = csv_files[0]
    else:
        csv_path = os.path.join(collection_dir, default_csv_name)

        # If no CSV exists, but tracks.txt exists, migrate it to CSV first!
        txt_path = os.path.join(collection_dir, "tracks.txt")
        if os.path.exists(txt_path):
            logger.info(f"Migrating legacy tracklist {txt_path} to CSV at {csv_path}")
            try:
                txt_entries = []
                with open(txt_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line:
                            txt_entries.append(line)

                from music_manager.sources.csv_appender import STANDARD_HEADERS

                with open(csv_path, "w", encoding="utf-8", newline="") as f:
                    writer = csv.writer(f)
                    writer.writerow(STANDARD_HEADERS)
                    for entry in txt_entries:
                        if " - " in entry:
                            ent_artist, ent_title = entry.split(" - ", 1)
                        else:
                            ent_artist, ent_title = "", entry
                        writer.writerow([ent_title.strip(), ent_artist.strip(), ""])
                logger.info(
                    f"Successfully migrated {len(txt_entries)} entries to {csv_path}"
                )
            except Exception as e:
                logger.exception(f"Failed to migrate legacy txt to CSV: {e}")

    try:
        append_track_to_csv(csv_path, title, artist, album)
        logger.info(f"Appended track to CSV: {csv_path}")
    except Exception as exc:
        logger.exception(f"Failed to modify CSV at {csv_path}")
        return False, f"Failed to modify tracklist CSV: {str(exc)}"

    try:
        python_bin = os.path.join(os.getcwd(), ".venv", "bin", "python")
        if not os.path.exists(python_bin):
            python_bin = "python"

        cmd = [python_bin, "main.py", "sync"]
        if playlist:
            cmd.extend([playlist, "-p"])
        else:
            cmd.append(artist)
        cmd.extend(["--threads", "3"])

        logger.info(f"Executing CLI sync subprocess: {' '.join(cmd)}")
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)

        if proc.returncode == 0:
            stdout_clean = proc.stdout or ""
            outcome = "Downloaded successfully"
            title_lower = title.lower()
            
            if "No pending tracks to download" in stdout_clean:
                outcome = "Skipped (Already exists)"
            else:
                for line in stdout_clean.splitlines():
                    if title_lower in line.lower():
                        if "skipping download" in line.lower() or "no download needed" in line.lower():
                            outcome = "Skipped (Already exists)"
                            break
                        elif "reused cached" in line.lower() or "linked from cache" in line.lower():
                            outcome = "Reused from cache"
                            break
                        elif "finished download" in line.lower() or "download completed" in line.lower():
                            outcome = "Downloaded successfully"
                            break
            return True, outcome

        err_out = proc.stderr.strip() or proc.stdout.strip()
        last_line = err_out.split("\n")[-1] if err_out else "Unknown sync failure"
        return False, last_line
    except subprocess.TimeoutExpired:
        logger.error(
            f"CLI sync subprocess timed out for '{title}' by '{artist}' after 180 seconds."
        )
        return False, "Download timed out after 3 minutes."
    except Exception as exc:
        logger.exception(
            f"CLI sync subprocess raised exception for '{title}' by '{artist}'"
        )
        return False, f"Sync subprocess error: {str(exc)}"


def _is_tailscale_cgnat(ip: str) -> bool:
    if not ip.startswith("100."):
        return False
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    try:
        return 64 <= int(parts[1]) <= 127
    except ValueError:
        return False


def _is_docker_bridge_interface(ifname: str) -> bool:
    return ifname.startswith(("docker", "br-", "veth"))


def get_network_ips() -> list[str]:
    """Return user-facing URLs; server binds 0.0.0.0 so all interfaces are reachable."""
    ips = ["127.0.0.1"]

    # 1. Get primary local interface IP
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        primary_ip = s.getsockname()[0]
        s.close()
        if primary_ip and primary_ip not in ips:
            ips.append(primary_ip)
    except Exception:
        pass

    # 2. Query active network interfaces via Linux `ip` command (highly reliable)
    try:
        proc = subprocess.run(["ip", "-o", "-4", "addr", "show"], capture_output=True, text=True, timeout=5)
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 4 and parts[2] == "inet":
                    ifname = parts[1]
                    if _is_docker_bridge_interface(ifname):
                        continue
                    ip = parts[3].split("/")[0]
                    if ip not in ips:
                        ips.append(ip)
    except Exception:
        pass

    # 3. Explicit Tailscale lookup (works even if interface naming differs)
    try:
        proc = subprocess.run(
            ["tailscale", "ip", "-4"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                ip = line.strip()
                if ip and ip not in ips:
                    ips.append(ip)
    except Exception:
        pass

    # 4. Fallback hostname lookup for Tailscale CGNAT IPs
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            ip = info[4][0]
            if _is_tailscale_cgnat(ip) and ip not in ips:
                ips.append(ip)
    except Exception:
        pass

    return ips


def start_listeners(port=16969):
    ips = get_network_ips()
    print(f"Starting mobile server on port {port}...")
    for ip in ips:
        print(f" -> Available at http://{ip}:{port}/")

    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), MobileHTTPHandler)
        print(f" -> Listening on all interfaces (0.0.0.0:{port})")
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server listener.")
    except Exception as exc:
        print(f"Failed to bind listener on 0.0.0.0:{port}: {exc}")
        raise
