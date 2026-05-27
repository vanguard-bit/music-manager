# Duplicate Downloads Issue Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Resolve the duplicate downloads issue in the custom `yt-download` action by deduplicating input tracks, skipping already downloaded songs, and bypassing redundant metadata embedding for already-completed canonical tracks.

**Architecture:** 
1. Deduplicate the parsed track list in `run_yt_download` while preserving the insertion order.
2. Update `download_single_track` to support a 3-tuple return value `(success, path, skipped)` (fully backward-compatible with 2-tuple unpacking).
3. Check if the song has already been downloaded:
   - Check if the canonical iTunes path `songs/Artist/Canonical_Title.m4a` already exists. If yes, skip both download and embedding.
   - Check if the expected non-canonical path `songs/Artist/Sanitized_Title.m4a` already exists. If yes, skip download but proceed with embedding.
4. Update `test_artist_manager.py` to assert correct behavior when tracks exist on disk or when duplicate tracks are supplied.

**Tech Stack:** Python 3.13, pytest, yt-dlp, mutagen, rich

---

## File Structure Map
* **Modify**: [artist_manager.py](file:///mnt/hdd/songs/spotify-dl/artist_manager.py) — Deduplicate tracks, check for existing files, and handle the 3-tuple return values.
* **Modify**: [test_artist_manager.py](file:///mnt/hdd/songs/spotify-dl/test_artist_manager.py) — Add unit tests for deduplication and skipping downloads.

---

### Task 1: Deduplicate Tracks List

**Files:**
- Modify: [artist_manager.py](file:///mnt/hdd/songs/spotify-dl/artist_manager.py)
- Test: [test_artist_manager.py](file:///mnt/hdd/songs/spotify-dl/test_artist_manager.py)

- [ ] **Step 1: Implement track list deduplication**
  Update `run_yt_download` in `artist_manager.py` to filter out duplicate tracks from the parsed list, keeping only the first occurrence of each track.
  ```python
  # Deduplicate tracks preserving order
  seen = set()
  deduped_tracks = []
  for track in tracks:
      if track not in seen:
          seen.add(track)
          deduped_tracks.append(track)
  tracks = deduped_tracks
  ```

- [ ] **Step 2: Add test for deduplication**
  Add a new test inside `test_artist_manager.py` to ensure duplicate entries in CSV/TXT are correctly handled and filtered to unique items only.
  ```python
  def test_run_yt_download_deduplicates_tracks(tmp_path):
      from artist_manager import run_yt_download
      artist_dir = tmp_path / "songs" / "Lana Del Rey"
      artist_dir.mkdir(parents=True)
      csv_file = artist_dir / "playlist.csv"
      # Two identical track entries
      csv_file.write_text(
          '"Track URI","Track Name","Artist URI(s)","Artist Name(s)","Album URI","Album Name"\n'
          '"spotify:track:4k9H","Born To Die","spotify:art:00F","Lana Del Rey","spotify:alb:0D","Born To Die"\n'
          '"spotify:track:4k9H","Born To Die","spotify:art:00F","Lana Del Rey","spotify:alb:0D","Born To Die"\n'
      )

      with patch("artist_manager.download_single_track") as mock_download, \
           patch("artist_manager.embed_downloaded_track") as mock_embed, \
           patch("artist_manager.cleanup_artist_dir") as mock_cleanup, \
           patch("artist_manager.glob.glob") as mock_glob, \
           patch("artist_manager.extract_tracks_from_csv") as mock_extract:
          mock_glob.return_value = [str(csv_file)]
          mock_extract.return_value = ["Lana Del Rey - Born To Die", "Lana Del Rey - Born To Die"]
          mock_download.return_value = (True, str(artist_dir / "Born To Die.m4a"), False)
          mock_embed.return_value = True

          success = run_yt_download("Lana Del Rey", threads=2)
          assert success is True
          # download_single_track should only be called once because of deduplication!
          mock_download.assert_called_once()
  ```

- [ ] **Step 3: Run test to verify failure**
  Run: `pytest test_artist_manager.py::test_run_yt_download_deduplicates_tracks`
  Expected: FAIL (either because deduplication logic is missing or the mock/test isn't integrated yet)

- [ ] **Step 4: Verify test passes after implementation**
  Run: `pytest test_artist_manager.py::test_run_yt_download_deduplicates_tracks`
  Expected: PASS

- [ ] **Step 5: Commit deduplication changes**
  ```bash
  git add artist_manager.py test_artist_manager.py
  git commit -m "feat: deduplicate tracks list in yt-download"
  ```

---

### Task 2: Skip Pre-Existing Downloads

**Files:**
- Modify: [artist_manager.py](file:///mnt/hdd/songs/spotify-dl/artist_manager.py)
- Test: [test_artist_manager.py](file:///mnt/hdd/songs/spotify-dl/test_artist_manager.py)

- [ ] **Step 1: Update metadata imports**
  Ensure `search_itunes` is imported from `metadata_embedder` at the top of `artist_manager.py`:
  ```python
  from metadata_embedder import (
      cleanup_artist_dir,
      embed_m4a_metadata,
      parse_track_query,
      sanitize_filename,
      search_itunes,
  )
  ```

- [ ] **Step 2: Update download_single_track logic**
  Implement checking for `canonical_path` and `expected_path` inside `download_single_track` before launching `yt-dlp`.
  ```python
  def download_single_track(track, artist_dir, cookies_path, cookies_from_browser, audio_format, index, total):
      safe_print(f"[{index}/{total}] Starting search & download: {track}")
      artist, title = parse_track_query(track)
      output_stem = sanitize_filename(title or track)
      expected_path = os.path.join(artist_dir, f"{output_stem}.{audio_format}")

      # 1. Check if the canonical embedded file already exists
      if audio_format == "m4a":
          try:
              match = search_itunes(artist, title)
              if match:
                  canonical_name = sanitize_filename(match["trackName"])
                  canonical_path = os.path.join(artist_dir, f"{canonical_name}.{audio_format}")
                  if os.path.exists(canonical_path) and os.path.getsize(canonical_path) > 0:
                      safe_print(f"[{index}/{total}] [bold yellow]Skipping download (already fully embedded):[/bold yellow] {track}")
                      return True, canonical_path, True
          except Exception:
              pass

      # 2. Check if the original expected file already exists on disk
      if os.path.exists(expected_path) and os.path.getsize(expected_path) > 0:
          safe_print(f"[{index}/{total}] [bold yellow]Skipping download (file already exists):[/bold yellow] {track}")
          return True, expected_path, False
  ```

- [ ] **Step 3: Update run_yt_download to handle 3-tuple return values**
  Modify `run_yt_download`'s executor loop to unpack `future.result()` safely and skip embedding when `skipped_embedding` is `True`.
  ```python
          for future in as_completed(download_futures):
              track = download_futures[future]
              index = track_indexes[track]
              try:
                  res = future.result()
                  success = res[0]
                  audio_path = res[1]
                  skipped_embedding = res[2] if len(res) > 2 else False

                  if success and audio_path:
                      success_count += 1
                      if not skipped_embedding:
                          embed_futures.append(
                              embed_executor.submit(
                                  embed_downloaded_track,
                                  track,
                                  audio_path,
                                  index,
                                  len(tracks),
                                  audio_format,
                              )
                          )
                      else:
                          embed_success_count += 1
                  else:
                      failure_count += 1
  ```

- [ ] **Step 4: Add unit tests for skipping logic**
  Add unit tests in `test_artist_manager.py` checking both canonical skip and simple expected file skip.
  ```python
  def test_download_single_track_skips_if_canonical_exists(tmp_path):
      from artist_manager import download_single_track
      artist_dir = tmp_path / "songs" / "Lana Del Rey"
      artist_dir.mkdir(parents=True)
      canonical = artist_dir / "Born To Die.m4a"
      canonical.write_text("already embedded audio")

      with patch("artist_manager.search_itunes") as mock_search, \
           patch("subprocess.run") as mock_run:
          
          mock_search.return_value = {"trackName": "Born To Die"}

          success, path, skipped = download_single_track(
              "Lana Del Rey - Born To Die",
              str(artist_dir),
              None,
              None,
              "m4a",
              1,
              1,
          )
          assert success is True
          assert path == str(canonical)
          assert skipped is True
          mock_run.assert_not_called()


  def test_download_single_track_skips_if_expected_exists(tmp_path):
      from artist_manager import download_single_track
      artist_dir = tmp_path / "songs" / "Lana Del Rey"
      artist_dir.mkdir(parents=True)
      expected = artist_dir / "Born To Die.m4a"
      expected.write_text("raw downloaded audio")

      with patch("artist_manager.search_itunes", return_value=None), \
           patch("subprocess.run") as mock_run:

          success, path, skipped = download_single_track(
              "Lana Del Rey - Born To Die",
              str(artist_dir),
              None,
              None,
              "m4a",
              1,
              1,
          )
          assert success is True
          assert path == str(expected)
          assert skipped is False
          mock_run.assert_not_called()
  ```

- [ ] **Step 5: Run tests and verify success**
  Run: `pytest test_artist_manager.py`
  Expected: All 20 tests pass.

- [ ] **Step 6: Commit skipping changes**
  ```bash
  git add artist_manager.py test_artist_manager.py
  git commit -m "feat: skip duplicate downloads and redundant embeds if files exist"
  ```

---

## Verification Plan

### Automated Tests
- Run all tests: `pytest test_artist_manager.py`
- Verify 100% test pass rate for artist manager logic.

### Manual Verification
- Test interactive or CLI mode with a dummy playlist/text file containing duplicate rows.
- Run it twice to ensure the second run finishes instantly by skipping all downloads and metadata embedding.
