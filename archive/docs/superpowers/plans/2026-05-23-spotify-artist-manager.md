# Spotify Artist Discography Manager Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create a robust and flexible CLI/TUI utility (`artist_manager.py`) using Python, `uv`, and `spotdl` that allows sourcing songs from a Spotify Playlist URL while using the Artist Name to organize directories and tracklists.

**Architecture:** A Python script offering two execution pathways: an interactive menu (using `rich`) and a command-line arguments interface (using `argparse`). It manages Spotify API client ID and secret credentials in `.env`, parses inputs, builds tailored `spotdl` process commands, and handles downloading/syncing.

**Tech Stack:** Python 3.13 (local environment `env/`), `uv` package installer, `spotdl 4.4.0`, `rich`, `pytest` (for unit testing), and `python-dotenv`.

---

## File Structure Map
* **Modify**: [requirements.txt](file:///mnt/hdd/songs/spotify-dl/requirements.txt) — Add `python-dotenv` and `pytest`.
* **New**: [artist_manager.py](file:///mnt/hdd/songs/spotify-dl/artist_manager.py) — The main application logic.
* **New**: [test_artist_manager.py](file:///mnt/hdd/songs/spotify-dl/test_artist_manager.py) — Unit tests for the parser, command builder, and configuration loaders.

---

### Task 1: Environment Setup
Verify the `uv` toolchain, update requirements, and install necessary development libraries.

**Files:**
- Modify: [requirements.txt](file:///mnt/hdd/songs/spotify-dl/requirements.txt)

- [ ] **Step 1: Add python-dotenv and pytest to requirements.txt**
  Modify `/mnt/hdd/songs/spotify-dl/requirements.txt` to append these two packages to the end of the file:
  ```text
  python-dotenv==1.0.1
  pytest==8.1.1
  ```

- [ ] **Step 2: Sync python environment using uv**
  Run: `/home/loki/.local/bin/uv pip install -r requirements.txt --python env/bin/python`
  Expected Output: Success message showing installation of `python-dotenv` and `pytest`.

- [ ] **Step 3: Verify pytest runs successfully**
  Run: `./env/bin/pytest --version`
  Expected Output: Pytest version info printed without errors.

- [ ] **Step 4: Commit dependencies**
  ```bash
  git add requirements.txt
  git commit -m "deps: add python-dotenv and pytest for artist manager"
  ```

---

### Task 2: Credentials and Environment Loading
Implement secure `.env` loading and verification of Spotify API credentials.

**Files:**
- Create: [artist_manager.py](file:///mnt/hdd/songs/spotify-dl/artist_manager.py)
- Create: [test_artist_manager.py](file:///mnt/hdd/songs/spotify-dl/test_artist_manager.py)

- [ ] **Step 1: Write test for credentials loading**
  Create `test_artist_manager.py` with a test that checks if the credentials loader reads `.env` variables correctly and validates their formats.
  ```python
  import os
  from artist_manager import load_spotify_credentials

  def test_load_spotify_credentials(tmp_path):
      env_file = tmp_path / ".env"
      env_file.write_text("SPOTIFY_CLIENT_ID=test_id\nSPOTIFY_CLIENT_SECRET=test_secret\n")
      
      credentials = load_spotify_credentials(str(env_file))
      assert credentials["client_id"] == "test_id"
      assert credentials["client_secret"] == "test_secret"
  ```

- [ ] **Step 2: Run test to verify failure**
  Run: `./env/bin/pytest test_artist_manager.py::test_load_spotify_credentials`
  Expected: FAIL with `ModuleNotFoundError: No module named 'artist_manager'`

- [ ] **Step 3: Implement credentials loader in artist_manager.py**
  Create `artist_manager.py` with the minimal implementation:
  ```python
  import os
  from dotenv import load_dotenv

  def load_spotify_credentials(env_path=".env"):
      if os.path.exists(env_path):
          load_dotenv(env_path)
      return {
          "client_id": os.getenv("SPOTIFY_CLIENT_ID"),
          "client_secret": os.getenv("SPOTIFY_CLIENT_SECRET"),
      }
  ```

- [ ] **Step 4: Run test to verify success**
  Run: `./env/bin/pytest test_artist_manager.py::test_load_spotify_credentials`
  Expected: PASS

- [ ] **Step 5: Commit progress**
  ```bash
  git add artist_manager.py test_artist_manager.py
  git commit -m "feat: add credentials loader and its unit test"
  ```

---

### Task 3: Input Normalization & Validation
Create utilities to clean artist names for directory/file naming and validate Spotify Playlist URLs.

**Files:**
- Modify: [artist_manager.py](file:///mnt/hdd/songs/spotify-dl/artist_manager.py)
- Modify: [test_artist_manager.py](file:///mnt/hdd/songs/spotify-dl/test_artist_manager.py)

- [ ] **Step 1: Add input normalization tests**
  Add the following tests to `test_artist_manager.py`:
  ```python
  from artist_manager import sanitize_artist_name, validate_playlist_query

  def test_sanitize_artist_name():
      assert sanitize_artist_name("Taylor Swift") == "Taylor Swift"
      assert sanitize_artist_name("AC/DC") == "AC_DC"
      assert sanitize_artist_name("Artist: A-B? C*") == "Artist_ A-B_ C_"

  def test_validate_playlist_query():
      assert validate_playlist_query("https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O?si=123") == "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O"
      assert validate_playlist_query("spotify:playlist:37i9dQZF1DX5KpP2hz4w6O") == "spotify:playlist:37i9dQZF1DX5KpP2hz4w6O"
      assert validate_playlist_query("invalid-query") is None
  ```

- [ ] **Step 2: Run tests to verify they fail**
  Run: `./env/bin/pytest test_artist_manager.py -k "sanitize or playlist"`
  Expected: FAIL (functions not defined)

- [ ] **Step 3: Implement normalization functions in artist_manager.py**
  Add implementation to `artist_manager.py`:
  ```python
  import re

  def sanitize_artist_name(name):
      # Keep alphanumeric, spaces, hyphens, and underscores; replace others with underscore
      sanitized = re.sub(r'[^\w\s\-]', '_', name)
      return sanitized.strip()

  def validate_playlist_query(query):
      # Strip query parameters from URL
      if "spotify.com/playlist/" in query:
          clean_url = query.split('?')[0]
          return clean_url
      elif query.startswith("spotify:playlist:"):
          return query
      return None
  ```

- [ ] **Step 4: Run tests to verify they pass**
  Run: `./env/bin/pytest test_artist_manager.py -k "sanitize or playlist"`
  Expected: PASS

- [ ] **Step 5: Commit progress**
  ```bash
  git add artist_manager.py test_artist_manager.py
  git commit -m "feat: implement input validation and sanitization for artists and playlists"
  ```

---

### Task 4: spotdl Command Builder
Build a command construction unit that outputs exact subprocess arguments for executing different spotdl actions.

**Files:**
- Modify: [artist_manager.py](file:///mnt/hdd/songs/spotify-dl/artist_manager.py)
- Modify: [test_artist_manager.py](file:///mnt/hdd/songs/spotify-dl/test_artist_manager.py)

- [ ] **Step 1: Write command builder tests**
  Add command builder test inside `test_artist_manager.py`:
  ```python
  from artist_manager import build_spotdl_command

  def test_build_spotdl_command():
      credentials = {"client_id": "my_id", "client_secret": "my_secret"}
      
      # Test search/save command
      cmd_search = build_spotdl_command(
          action="search",
          artist_name="Taylor Swift",
          query="https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O",
          credentials=credentials,
          cookies_path="songs/ytcookies.txt"
      )
      assert cmd_search[0] == "./env/bin/spotdl"
      assert cmd_search[1] == "save"
      assert "--save-file" in cmd_search
      assert "songs/Taylor Swift/Taylor Swift.spotdl" in cmd_search
      assert "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O" in cmd_search
      assert "--client-id" in cmd_search
      assert "my_id" in cmd_search
      
      # Test download command
      cmd_download = build_spotdl_command(
          action="download",
          artist_name="Taylor Swift",
          query=None,
          credentials=credentials,
          cookies_path="songs/ytcookies.txt"
      )
      assert cmd_download[1] == "download"
      assert "songs/Taylor Swift/Taylor Swift.spotdl" in cmd_download
      assert "--yt-dlp-args" in cmd_download
      assert "--cookies songs/ytcookies.txt" in cmd_download
  ```

- [ ] **Step 2: Run test to verify it fails**
  Run: `./env/bin/pytest test_artist_manager.py::test_build_spotdl_command`
  Expected: FAIL

- [ ] **Step 3: Implement build_spotdl_command in artist_manager.py**
  Add function to `artist_manager.py`:
  ```python
  def build_spotdl_command(action, artist_name, query, credentials, cookies_path=None):
      # Path to spotdl binary in venv
      spotdl_bin = "./env/bin/spotdl"
      
      # Build output filepath
      artist_dir = f"songs/{artist_name}"
      sync_file = f"{artist_dir}/{artist_name}.spotdl"
      
      cmd = [spotdl_bin]
      
      if action == "search":
          cmd.extend(["save", "--save-file", sync_file, query])
      elif action == "download":
          cmd.extend(["download", sync_file])
      elif action == "sync":
          cmd.extend(["sync", sync_file])
      
      # Inject custom Spotify API Client Credentials
      if credentials.get("client_id") and credentials.get("client_secret"):
          cmd.extend(["--client-id", credentials["client_id"], "--client-secret", credentials["client_secret"]])
      
      # Inject output template if downloading or syncing
      if action in ["download", "sync"]:
          # Keep files directly inside the artist's custom directory
          output_template = f"{artist_dir}/{{title}} - {{artists}} ({{album}}).{{output-ext}}"
          cmd.extend(["--output", output_template])
      
      # Inject ytcookies if path exists
      if cookies_path and os.path.exists(cookies_path):
          cmd.extend(["--yt-dlp-args", f"--cookies {cookies_path}"])
          
      return cmd
  ```

- [ ] **Step 4: Run test to verify it passes**
  Run: `./env/bin/pytest test_artist_manager.py::test_build_spotdl_command`
  Expected: PASS

- [ ] **Step 5: Commit progress**
  ```bash
  git add artist_manager.py test_artist_manager.py
  git commit -m "feat: add command builder logic supporting credentials, custom directories, and cookies"
  ```

---

### Task 5: CLI Arguments and Execution Runner
Implement subprocess invocation to run `spotdl` tasks and print process logs/output properly. Also implement the standard `argparse` CLI entrypoint.

**Files:**
- Modify: [artist_manager.py](file:///mnt/hdd/songs/spotify-dl/artist_manager.py)

- [ ] **Step 1: Add run_command function using subprocess**
  Add subprocess runner to `artist_manager.py` that handles process streaming and captures errors nicely:
  ```python
  import subprocess
  import sys

  def run_spotdl_process(cmd):
      print(f"\n[Executing Command]: {' '.join(cmd)}\n")
      try:
          # Stream stdout and stderr to console in real-time
          process = subprocess.Popen(
              cmd,
              stdout=subprocess.PIPE,
              stderr=subprocess.STDOUT,
              text=True,
              bufsize=1
          )
          for line in process.stdout:
              print(line, end="")
          
          process.wait()
          return process.returncode == 0
      except Exception as e:
          print(f"Error running spotdl process: {e}")
          return False
  ```

- [ ] **Step 2: Add argparse CLI runner**
  Add CLI logic inside `artist_manager.py` to support arguments execution:
  ```python
  import argparse

  def run_cli_mode(args):
      artist_name = sanitize_artist_name(args.name)
      credentials = load_spotify_credentials()
      
      # Setup directories
      os.makedirs(f"songs/{artist_name}", exist_ok=True)
      
      # Normalize actions
      actions_queue = []
      if args.action == "search":
          actions_queue = ["search"]
      elif args.action == "download":
          actions_queue = ["download"]
      elif args.action == "sync":
          actions_queue = ["sync"]
      elif args.action == "search-download":
          actions_queue = ["search", "download"]
      elif args.action == "search-sync":
          actions_queue = ["search", "sync"]
      
      # Validate playlist query if search is in lifecycle
      query = None
      if "search" in actions_queue:
          if not args.query:
              print("Error: --query/spotify playlist URL is required for search operations.")
              sys.exit(1)
          query = validate_playlist_query(args.query)
          if not query:
              print(f"Error: Invalid Spotify playlist query: {args.query}")
              sys.exit(1)
              
      for action in actions_queue:
          cmd = build_spotdl_command(
              action=action,
              artist_name=artist_name,
              query=query,
              credentials=credentials,
              cookies_path=args.cookies
          )
          success = run_spotdl_process(cmd)
          if not success:
              print(f"\nAction '{action}' failed! Stopping execution.")
              sys.exit(1)
      print("\nAll actions completed successfully!")
  ```

- [ ] **Step 3: Commit CLI implementation**
  ```bash
  git add artist_manager.py
  git commit -m "feat: add CLI execution runner and argparse entrypoint"
  ```

---

### Task 6: TUI / Interactive Menu Mode
Implement the fallback interactive terminal user interface using the `rich` library when no arguments are supplied.

**Files:**
- Modify: [artist_manager.py](file:///mnt/hdd/songs/spotify-dl/artist_manager.py)

- [ ] **Step 1: Write interactive entrypoint with rich panels and menus**
  Import `rich` modules and design the interactive experience inside `artist_manager.py`:
  ```python
  from rich.console import Console
  from rich.panel import Panel
  from rich.prompt import Prompt, Confirm

  console = Console()

  def run_interactive_mode():
      console.print(Panel.fit(
          "[bold green]Spotify Artist Discography Manager[/bold green]\n"
          "Powered by spotdl 4.4.0 and uv",
          border_style="green"
      ))
      
      # 1. Credentials Prompt if missing
      credentials = load_spotify_credentials()
      if not credentials.get("client_id") or not credentials.get("client_secret"):
          console.print("[yellow]Warning: Spotify API Client credentials not configured in `.env`![/yellow]")
          if Confirm.ask("Would you like to configure your Spotify credentials now to avoid rate limits?"):
              client_id = Prompt.ask("Enter your Spotify Client ID")
              client_secret = Prompt.ask("Enter your Spotify Client Secret")
              # Save to .env
              with open(".env", "a") as f:
                  f.write(f"\nSPOTIFY_CLIENT_ID={client_id}\nSPOTIFY_CLIENT_SECRET={client_secret}\n")
              credentials = {"client_id": client_id, "client_secret": client_secret}
              console.print("[green]Saved credentials to .env file.[/green]\n")
      
      # 2. Prompts
      artist_raw = Prompt.ask("Enter the Artist Name")
      artist_name = sanitize_artist_name(artist_raw)
      
      # Ensure artist directory exists
      os.makedirs(f"songs/{artist_name}", exist_ok=True)
      
      console.print("\n[bold cyan]Select Action Lifecycle:[/bold cyan]")
      console.print("1. [bold]Search & Download[/bold] (Fetch tracklist, then download all songs)")
      console.print("2. [bold]Search & Sync[/bold] (Fetch tracklist, then sync folder - deletes old, downloads new)")
      console.print("3. [bold]Search Only[/bold] (Fetch tracklist & save list file; do not download)")
      console.print("4. [bold]Download Only[/bold] (Download tracks from existing saved list file)")
      console.print("5. [bold]Sync Only[/bold] (Sync folder from existing saved list file)")
      
      choice = Prompt.ask("Select option", choices=["1", "2", "3", "4", "5"], default="1")
      
      # Determine action chain
      actions_queue = []
      if choice == "1":
          actions_queue = ["search", "download"]
      elif choice == "2":
          actions_queue = ["search", "sync"]
      elif choice == "3":
          actions_queue = ["search"]
      elif choice == "4":
          actions_queue = ["download"]
      elif choice == "5":
          actions_queue = ["sync"]
          
      query = None
      if "search" in actions_queue:
          playlist_raw = Prompt.ask("Enter Spotify Playlist URL/URI")
          query = validate_playlist_query(playlist_raw)
          while not query:
              console.print("[red]Invalid Spotify Playlist URL/URI format. Try again.[/red]")
              playlist_raw = Prompt.ask("Enter Spotify Playlist URL/URI")
              query = validate_playlist_query(playlist_raw)
              
      # Path to cookies
      cookies_path = "songs/ytcookies.txt" if os.path.exists("songs/ytcookies.txt") else None
      
      # Execute Action Queue
      for action in actions_queue:
          console.print(Panel(f"Starting Lifecycle Action: [bold cyan]{action}[/bold cyan]...", border_style="cyan"))
          cmd = build_spotdl_command(
              action=action,
              artist_name=artist_name,
              query=query,
              credentials=credentials,
              cookies_path=cookies_path
          )
          success = run_spotdl_process(cmd)
          if not success:
              console.print(Panel(f"[red]Error: Action '{action}' failed! Stopping pipeline.[/red]", border_style="red"))
              sys.exit(1)
              
      console.print(Panel("[bold green]Success: All tasks completed successfully![/bold green]", border_style="green"))
  ```

- [ ] **Step 2: Add main block to run Interactive/CLI entries**
  At the bottom of `artist_manager.py`, add the `__main__` entrypoint:
  ```python
  if __name__ == "__main__":
      parser = argparse.ArgumentParser(description="Spotify Artist Discography Manager (Playlist-Sourced)")
      parser.add_argument("-n", "--name", help="Artist Name (for folder and file naming)")
      parser.add_argument("-q", "--query", help="Spotify Playlist URL or URI")
      parser.add_argument("-a", "--action", choices=["search", "download", "sync", "search-download", "search-sync"], help="Target action lifecycle")
      parser.add_argument("-o", "--output-dir", help="Override output directory path")
      parser.add_argument("-c", "--cookies", default="songs/ytcookies.txt", help="Path to cookies file")
      
      args = parser.parse_args()
      
      # If no arguments are passed, fallback to TUI
      if len(sys.argv) == 1:
          run_interactive_mode()
      else:
          if not args.name:
              parser.error("Artist Name (-n/--name) is required in CLI mode.")
          run_cli_mode(args)
  ```

- [ ] **Step 3: Run full tests to verify suite passes**
  Run: `./env/bin/pytest test_artist_manager.py`
  Expected: All tests pass.

- [ ] **Step 4: Commit entire manager implementation**
  ```bash
  git add artist_manager.py
  git commit -m "feat: complete artist_manager script with CLI and TUI modes"
  ```
