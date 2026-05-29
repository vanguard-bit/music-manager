# Mobile Download Server Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a zero-dependency, multithreaded Python web server on port `16969` serving a mobile-friendly frontend that appends track requests safely to artist/playlist CSVs and triggers sync downloads synchronously, returning final status results.

**Architecture:** Serves a single-page app and exposes a `POST /api/download` endpoint. The server dynamically fetches local IPs for `localhost`, `eth0`, and the Tailscale interface, spinning up independent listener threads on port `16969` for each. It interacts with the main system via standard CSV updates and CLI subprocess execution.

**Tech Stack:** Python 3.12+ standard library (`http.server`, `socketserver`, `subprocess`, `csv`, `socket`, `threading`, `json`).

---

## File Structure

* **Create:**
  * `music_manager/sources/csv_appender.py`: Core logic to safely read/write and append aligned rows to CSV tracklists.
  * `test/test_csv_appender.py`: Complete unit tests for CSV appending.
  * `music_manager/mobile_server.py`: Multithreaded server logic binding to specific network interfaces.
  * `test/test_mobile_server.py`: Mocked HTTP handler integration tests.
  * `scripts/start_mobile_server.py`: Executable launcher script.

---

## Tasks

### Task 1: Safe CSV Appender Module

**Files:**
* Create: `music_manager/sources/csv_appender.py`
* Test: `test/test_csv_appender.py`

- [ ] **Step 1: Write the failing test**

  Write `test/test_csv_appender.py` asserting that the appender correctly creates a new CSV file with standard headers, and correctly appends to an existing CSV file by aligning columns dynamically according to headers.

  ```python
  import os
  import csv
  from music_manager.sources.csv_appender import append_track_to_csv

  def test_append_track_creates_new_csv(tmp_path):
      csv_path = tmp_path / "tracks.csv"
      success = append_track_to_csv(
          str(csv_path),
          title="Video Games",
          artist="Lana Del Rey",
          album="Born to Die"
      )
      assert success is True
      assert csv_path.exists()
      
      with open(csv_path, encoding="utf-8") as f:
          reader = csv.DictReader(f)
          rows = list(reader)
          assert len(rows) == 1
          assert rows[0]["Track Name"] == "Video Games"
          assert rows[0]["Artist Name(s)"] == "Lana Del Rey"
          assert rows[0]["Album Name"] == "Born to Die"

  def test_append_track_aligns_to_existing_headers(tmp_path):
      csv_path = tmp_path / "playlist.csv"
      # Write a pre-existing CSV with customized column ordering and extra columns
      with open(csv_path, "w", encoding="utf-8", newline="") as f:
          writer = csv.writer(f)
          writer.writerow(["Track URI", "Artist Name(s)", "Track Name", "Popularity", "Album Name"])
          writer.writerow(["spotify:1", "Taylor Swift", "Cardigan", "90", "Folklore"])
          
      success = append_track_to_csv(
          str(csv_path),
          title="Willow",
          artist="Taylor Swift",
          album="Evermore"
      )
      assert success is True
      
      with open(csv_path, encoding="utf-8") as f:
          reader = csv.DictReader(f)
          rows = list(reader)
          assert len(rows) == 2
          assert rows[1]["Track Name"] == "Willow"
          assert rows[1]["Artist Name(s)"] == "Taylor Swift"
          assert rows[1]["Album Name"] == "Evermore"
          assert rows[1]["Track URI"] == ""
          assert rows[1]["Popularity"] == ""
  ```

- [ ] **Step 2: Run test to verify it fails**

  Run: `.venv/bin/pytest test/test_csv_appender.py`
  Expected: FAIL with `ModuleNotFoundError` or `ImportError`.

- [ ] **Step 3: Implement the CSV Appender**

  Create `music_manager/sources/csv_appender.py`:

  ```python
  import os
  import csv

  STANDARD_HEADERS = ["Track Name", "Artist Name(s)", "Album Name"]

  def append_track_to_csv(csv_path: str, title: str, artist: str, album: str | None = None) -> bool:
      os.makedirs(os.path.dirname(os.path.abspath(csv_path)), exist_ok=True)
      album_val = album or ""
      
      if not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0:
          # Case A: Create a brand new CSV file
          with open(csv_path, "w", encoding="utf-8", newline="") as f:
              writer = csv.writer(f)
              writer.writerow(STANDARD_HEADERS)
              writer.writerow([title, artist, album_val])
          return True

      # Case B: Read headers of existing CSV and align row columns
      try:
          with open(csv_path, "r", encoding="utf-8") as f:
              reader = csv.reader(f)
              headers = next(reader)
      except Exception:
          # Fallback if unreadable/corrupt
          headers = STANDARD_HEADERS

      # Map header names to lowercase/normalized variants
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

      # Assemble the row
      new_row = [""] * len(headers)
      if track_idx != -1:
          new_row[track_idx] = title
      if artist_idx != -1:
          new_row[artist_idx] = artist
      if album_idx != -1:
          new_row[album_idx] = album_val

      # Append the row cleanly
      with open(csv_path, "a", encoding="utf-8", newline="") as f:
          writer = csv.writer(f)
          writer.writerow(new_row)
      return True
  ```

- [ ] **Step 4: Run test to verify it passes**

  Run: `.venv/bin/pytest test/test_csv_appender.py`
  Expected: PASS

- [ ] **Step 5: Commit**

  Run:
  ```bash
  git add music_manager/sources/csv_appender.py test/test_csv_appender.py
  git commit -m "feat: implement dynamic CSV tracklist appender with full column alignment"
  ```

---

### Task 2: Serve Mobile UI & JSON Handlers

**Files:**
* Create: `music_manager/mobile_server.py`
* Test: `test/test_mobile_server.py`

- [ ] **Step 1: Write mock HTTP handler tests**

  Create `test/test_mobile_server.py` to assert that the HTML serves correctly on `GET /`, that validation blocks missing parameters on `/api/download`, and that correct CSV appends are triggered.

  ```python
  import json
  from unittest.mock import patch, MagicMock
  from http.server import BaseHTTPRequestHandler
  import pytest
  from music_manager.mobile_server import MobileHTTPHandler

  class MockSocket:
      def makefile(self, *args, **kwargs):
          return MagicMock()

  def test_get_home_page():
      # Simple stub test for the HTTP GET handler
      with patch("music_manager.mobile_server.INDEX_HTML", "<html>HTML</html>"):
          handler = MagicMock()
          handler.path = "/"
          handler.command = "GET"
          # Mock sending response headers and content
          MobileHTTPHandler.do_GET(handler)
          handler.send_response.assert_called_with(200)

  def test_api_download_validation():
      handler = MagicMock()
      handler.path = "/api/download"
      handler.command = "POST"
      
      # Mock unreadable or invalid JSON body
      handler.rfile.read.return_value = b"{}"
      handler.headers = {"Content-Length": "2"}
      
      MobileHTTPHandler.do_POST(handler)
      handler.send_response.assert_called_with(400)
  ```

- [ ] **Step 2: Run test to verify it fails**

  Run: `.venv/bin/pytest test/test_mobile_server.py`
  Expected: FAIL with imports missing.

- [ ] **Step 3: Implement Web Server and Handlers**

  Create `music_manager/mobile_server.py` containing the multithreaded server, network interfaces lookup, and HTML frontend:

  ```python
  import os
  import re
  import csv
  import json
  import socket
  import subprocess
  import threading
  from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
  from music_manager.config import MUSIC_DIR
  from music_manager.sources.csv_appender import append_track_to_csv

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
                  <input type="text" id="title" required placeholder="e.g. Video Games">
              </div>
              <div class="field">
                  <label for="artist">Artist Name *</label>
                  <input type="text" id="artist" required placeholder="e.g. Lana Del Rey">
              </div>
              <div class="field">
                  <label for="album">Album Name (Optional)</label>
                  <input type="text" id="album" placeholder="e.g. Born to Die">
              </div>
              <div class="field">
                  <label for="playlist">Playlist Name (Optional)</label>
                  <input type="text" id="playlist" placeholder="e.g. Chill Hits">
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
                      statusBox.textContent = `✓ "${payload.title}" successfully synced and downloaded!`;
                      form.reset();
                      checkboxWrapper.style.display = 'none';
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
      </script>
  </body>
  </html>
  """

  class MobileHTTPHandler(BaseHTTPRequestHandler):
      def log_message(self, format, *args):
          # Suppress standard logging logs from clogging stdout
          pass

      def do_GET(self):
          if self.path == "/":
              self.send_response(200)
              self.send_header("Content-Type", "text/html; charset=utf-8")
              self.end_headers()
              self.wfile.write(INDEX_HTML.encode("utf-8"))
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
                  self._send_json(400, {"ok": False, "reason": "Invalid JSON payload"})
                  return

              title = data.get("title", "").strip()
              artist = data.get("artist", "").strip()
              album = data.get("album", "").strip() or None
              playlist = data.get("playlist", "").strip() or None
              create_playlist = bool(data.get("create_playlist", False))

              if not title or not artist:
                  self._send_json(400, {"ok": False, "reason": "Title and Artist Name are required."})
                  return

              # Call the execution pipeline
              ok, reason = execute_sync_pipeline(title, artist, album, playlist, create_playlist)
              if ok:
                  self._send_json(200, {"ok": True, "message": "Downloaded successfully"})
              else:
                  self._send_json(400, {"ok": False, "reason": reason})
          else:
              self.send_response(404)
              self.end_headers()

      def _send_json(self, status, payload):
          self.send_response(status)
          self.send_header("Content-Type", "application/json; charset=utf-8")
          self.end_headers()
          self.wfile.write(json.dumps(payload).encode("utf-8"))

  def execute_sync_pipeline(title, artist, album, playlist, create_playlist) -> tuple[bool, str]:
      # Step 1: Directory Resolution
      if playlist:
          playlist_dir = os.path.join(MUSIC_DIR, "playlist", playlist)
          if not os.path.isdir(playlist_dir):
              if not create_playlist:
                  return False, f"Playlist '{playlist}' does not exist. Please check the 'Create new playlist' box first."
              os.makedirs(playlist_dir, exist_ok=True)
          csv_path = os.path.join(playlist_dir, "playlist.csv")
      else:
          artist_dir = os.path.join(MUSIC_DIR, "artist", artist)
          os.makedirs(artist_dir, exist_ok=True)
          csv_path = os.path.join(artist_dir, "tracks.csv")

      # Step 2: Append dynamically to CSV
      try:
          append_track_to_csv(csv_path, title, artist, album)
      except Exception as exc:
          return False, f"Failed to modify tracklist CSV: {str(exc)}"

      # Step 3: Trigger the CLI Sync subprocess synchronously
      try:
          cmd = [os.path.join(os.getcwd(), ".venv", "bin", "python"), "main.py", "sync"]
          if playlist:
              cmd.extend([playlist, "-p"])
          else:
              cmd.append(artist)
          cmd.extend(["--threads", "3"])

          proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
          if proc.returncode == 0:
              return True, ""
          
          # Extract specific error logs
          error_log = proc.stderr.strip() or proc.stdout.strip()
          last_line = error_log.split("\n")[-1] if error_log else "Unknown sync failure"
          return False, last_line
      except subprocess.TimeoutExpired:
          return False, "Download timed out after 3 minutes."
      except Exception as exc:
          return False, f"Sync subprocess error: {str(exc)}"

  def get_network_ips() -> list[str]:
      """Resolve active local IPs for localhost, eth0, and Tailscale."""
      ips = ["127.0.0.1"]
      
      # Resolve eth0 IP dynamically
      try:
          s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
          s.connect(("8.8.8.8", 80))
          primary_ip = s.getsockname()[0]
          s.close()
          if primary_ip and primary_ip not in ips:
              ips.append(primary_ip)
      except Exception:
          pass

      # Resolve Tailscale interface IP dynamically
      try:
          for info in socket.getaddrinfo(socket.gethostname(), None):
              ip = info[4][0]
              # Tailscale CGNAT IP block is 100.64.0.0/10 (100.64.0.0 to 100.127.255.255)
              if ip.startswith("100.") and ip not in ips:
                  parts = ip.split(".")
                  if len(parts) == 4 and 64 <= int(parts[1]) <= 127:
                      ips.append(ip)
      except Exception:
          pass

      return ips

  def start_listeners(port=16969):
      ips = get_network_ips()
      print(f"Starting mobile server on port {port}...")
      
      def run_server(ip):
          try:
              server = ThreadingHTTPServer((ip, port), MobileHTTPHandler)
              print(f" -> Listening on http://{ip}:{port}/")
              server.serve_forever()
          except Exception as exc:
              print(f"Failed to bind listener on {ip}:{port}: {exc}")

      threads = []
      for ip in ips:
          t = threading.Thread(target=run_server, args=(ip,), daemon=True)
          t.start()
          threads.append(t)

      # Block forever keeping threads alive
      try:
          while True:
              threading.Event().wait(3600)
      except KeyboardInterrupt:
          print("\nShutting down server listeners.")
  ```

- [ ] **Step 4: Run test to verify it passes**

  Run: `.venv/bin/pytest test/test_mobile_server.py`
  Expected: PASS

- [ ] **Step 5: Commit**

  Run:
  ```bash
  git add music_manager/mobile_server.py test/test_mobile_server.py
  git commit -m "feat: implement multithreaded mobile web server with eth0 and Tailscale auto-binding"
  ```

---

### Task 3: Executable Launcher Script

**Files:**
* Create: `scripts/start_mobile_server.py`

- [ ] **Step 1: Write launcher test**

  Write a quick subprocess execution test inside `test/test_mobile_server.py` to ensure the entrypoint loads successfully:

  ```python
  def test_start_script_importable():
      from scripts.start_mobile_server import main
      assert main is not None
  ```

- [ ] **Step 2: Run test to verify it fails**

  Run: `.venv/bin/pytest test/test_mobile_server.py`
  Expected: FAIL with `ModuleNotFoundError` for launcher script.

- [ ] **Step 3: Implement Launcher Script**

  Create `scripts/start_mobile_server.py`:

  ```python
  #!/usr/bin/env python3
  import os
  import sys

  # Adjust PYTHONPATH so imports work perfectly from root
  sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

  def main():
      from music_manager.mobile_server import start_listeners
      try:
          start_listeners(port=16969)
      except KeyboardInterrupt:
          sys.exit(0)

  if __name__ == "__main__":
      main()
  ```

  Set the executable permissions on the script so it can be run directly:
  Run: `chmod +x scripts/start_mobile_server.py`

- [ ] **Step 4: Run test to verify it passes**

  Run: `.venv/bin/pytest test/test_mobile_server.py`
  Expected: PASS

- [ ] **Step 5: Commit**

  Run:
  ```bash
  git add scripts/start_mobile_server.py test/test_mobile_server.py
  git commit -m "feat: add executable scripts/start_mobile_server.py launcher"
  ```
