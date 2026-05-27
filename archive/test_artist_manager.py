import os
from artist_manager import load_spotify_credentials, sanitize_artist_name, validate_playlist_query, build_spotdl_command

def test_load_spotify_credentials(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("SPOTIFY_CLIENT_ID=test_id\nSPOTIFY_CLIENT_SECRET=test_secret\n")
    
    credentials = load_spotify_credentials(str(env_file))
    assert credentials["client_id"] == "test_id"
    assert credentials["client_secret"] == "test_secret"

def test_sanitize_artist_name():
    assert sanitize_artist_name("Taylor Swift") == "Taylor Swift"
    assert sanitize_artist_name("AC/DC") == "AC_DC"
    assert sanitize_artist_name("Artist: A-B? C*") == "Artist_ A-B_ C_"

def test_validate_playlist_query():
    assert validate_playlist_query("https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O?si=123") == "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O"
    assert validate_playlist_query("spotify:playlist:37i9dQZF1DX5KpP2hz4w6O") == "spotify:playlist:37i9dQZF1DX5KpP2hz4w6O"
    assert validate_playlist_query("invalid-query") is None

def test_build_spotdl_command(tmp_path):
    credentials = {"client_id": "my_id", "client_secret": "my_secret"}
    cookies_file = tmp_path / "ytcookies.txt"
    cookies_file.write_text("# Netscape HTTP Cookie File")
    
    # Test search/save command
    cmd_search = build_spotdl_command(
        action="search",
        artist_name="Taylor Swift",
        query="https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O",
        credentials=credentials,
        cookies_path=str(cookies_file)
    )
    assert cmd_search[0] == "./env/bin/spotdl"
    assert "--save-file" in cmd_search
    assert "songs/Taylor Swift/Taylor Swift.spotdl" in cmd_search
    assert "--client-id" in cmd_search
    assert "my_id" in cmd_search
    assert cmd_search[-2] == "save"
    assert cmd_search[-1] == "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O"
    
    # Test download command
    cmd_download = build_spotdl_command(
        action="download",
        artist_name="Taylor Swift",
        query=None,
        credentials=credentials,
        cookies_path=str(cookies_file)
    )
    assert "--output" in cmd_download
    assert "songs/Taylor Swift/{title} - {artists} ({album}).{output-ext}" in cmd_download
    assert "--yt-dlp-args" in cmd_download
    assert f"--cookies {str(cookies_file)}" in cmd_download
    assert cmd_download[-2] == "download"
    assert cmd_download[-1] == "songs/Taylor Swift/Taylor Swift.spotdl"



from unittest.mock import MagicMock, patch, mock_open
from artist_manager import run_spotdl_process, run_cli_mode, run_interactive_mode

def test_run_spotdl_process_success():
    with patch("subprocess.Popen") as mock_popen:
        mock_proc = MagicMock()
        mock_proc.stdout = ["line 1\n", "line 2\n"]
        mock_proc.returncode = 0
        mock_popen.return_value = mock_proc
        
        success = run_spotdl_process(["some", "cmd"])
        assert success is True
        mock_popen.assert_called_once()

def test_run_spotdl_process_failure():
    with patch("subprocess.Popen") as mock_popen:
        mock_proc = MagicMock()
        mock_proc.stdout = ["error line\n"]
        mock_proc.returncode = 1
        mock_popen.return_value = mock_proc
        
        success = run_spotdl_process(["some", "cmd"])
        assert success is False

def test_run_cli_mode():
    args = MagicMock()
    args.name = "Test Artist"
    args.action = "search"
    args.query = "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O"
    args.cookies = "songs/ytcookies.txt"
    
    with patch("artist_manager.load_spotify_credentials") as mock_creds, \
         patch("artist_manager.build_spotdl_command") as mock_build, \
         patch("artist_manager.run_spotdl_process") as mock_run, \
         patch("os.makedirs") as mock_makedirs:
         
        mock_creds.return_value = {"client_id": "id", "client_secret": "secret"}
        mock_build.return_value = ["cmd"]
        mock_run.return_value = True
        
        run_cli_mode(args)
        
        mock_makedirs.assert_called_once_with("songs/Test Artist", exist_ok=True)
        mock_build.assert_called_once()
        mock_run.assert_called_once_with(["cmd"])


def test_run_interactive_mode():
    with patch("artist_manager.load_spotify_credentials") as mock_creds, \
         patch("artist_manager.Prompt.ask") as mock_prompt_ask, \
         patch("artist_manager.Confirm.ask") as mock_confirm_ask, \
         patch("artist_manager.build_spotdl_command") as mock_build, \
         patch("artist_manager.run_spotdl_process") as mock_run, \
         patch("os.makedirs") as mock_makedirs:
         
        mock_creds.return_value = {"client_id": "id", "client_secret": "secret"}
        
        # Side effect for Prompt.ask:
        # 1. Enter the Artist Name: "Taylor Swift"
        # 2. Select option: "1" (Search & Download)
        # 3. Enter Spotify Playlist URL/URI: "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O"
        # 4. Select audio format: "m4a"
        mock_prompt_ask.side_effect = ["Taylor Swift", "1", "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O", "m4a"]
        
        mock_build.return_value = ["cmd"]
        mock_run.return_value = True
        
        run_interactive_mode()
        
        mock_makedirs.assert_called_once_with("songs/Taylor Swift", exist_ok=True)
        assert mock_build.call_count == 2
        assert mock_run.call_count == 2


def test_run_interactive_mode_missing_credentials():
    with patch("artist_manager.load_spotify_credentials") as mock_creds, \
         patch("artist_manager.Prompt.ask") as mock_prompt_ask, \
         patch("artist_manager.Confirm.ask") as mock_confirm_ask, \
         patch("artist_manager.build_spotdl_command") as mock_build, \
         patch("artist_manager.run_spotdl_process") as mock_run, \
         patch("os.makedirs") as mock_makedirs, \
         patch("builtins.open", mock_open()) as mocked_file:
         
        mock_creds.return_value = {"client_id": None, "client_secret": None}
        mock_confirm_ask.return_value = True
        
        # Side effect for Prompt.ask:
        # 1. Enter Client ID: "new_id"
        # 2. Enter Client Secret: "new_secret"
        # 3. Enter the Artist Name: "Taylor Swift"
        # 4. Select option: "1" (Search & Download)
        # 5. Enter Spotify Playlist URL/URI: "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O"
        # 6. Select audio format: "m4a"
        mock_prompt_ask.side_effect = [
            "new_id",
            "new_secret",
            "Taylor Swift",
            "1",
            "https://open.spotify.com/playlist/37i9dQZF1DX5KpP2hz4w6O",
            "m4a"
        ]
        
        mock_build.return_value = ["cmd"]
        mock_run.return_value = True
        
        run_interactive_mode()
        
        # Verify it tries to save credentials to .env
        mocked_file.assert_called_once_with(".env", "a")
        mocked_file().write.assert_any_call("\nSPOTIFY_CLIENT_ID=new_id\nSPOTIFY_CLIENT_SECRET=new_secret\n")


def test_extract_tracks_from_csv(tmp_path):
    from artist_manager import extract_tracks_from_csv
    
    # 1. Create a dummy Exportify CSV
    csv_file = tmp_path / "playlist.csv"
    csv_file.write_text(
        '"Track URI","Track Name","Artist URI(s)","Artist Name(s)","Album URI","Album Name"\n'
        '"spotify:track:4k9H","Born To Die","spotify:art:00F","Lana Del Rey","spotify:alb:0D","Born To Die"\n'
        '"spotify:track:3PvL","Video Games","spotify:art:00F","Lana Del Rey","spotify:alb:0D","Born To Die"\n'
    )
    
    tracks = extract_tracks_from_csv(str(csv_file))
    assert len(tracks) == 2
    assert tracks[0] == "Lana Del Rey - Born To Die"
    assert tracks[1] == "Lana Del Rey - Video Games"


def test_download_single_track(tmp_path):
    from artist_manager import download_single_track
    artist_dir = tmp_path / "songs" / "Lana Del Rey"
    artist_dir.mkdir(parents=True)
    expected = artist_dir / "Born To Die.m4a"

    def create_file(*args, **kwargs):
        expected.write_text("audio")
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        return mock_proc

    with patch("subprocess.run", side_effect=create_file) as mock_run:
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
        mock_run.assert_called_once()
        args = mock_run.call_args[0][0]
        assert "./env/bin/yt-dlp" in args
        assert "ytsearch1:Lana Del Rey - Born To Die" in args
        assert "--no-embed-thumbnail" in args
        assert "--no-write-thumbnail" in args


def test_run_yt_download(tmp_path):
    from artist_manager import run_yt_download
    artist_dir = tmp_path / "songs" / "Lana Del Rey"
    artist_dir.mkdir(parents=True)
    csv_file = artist_dir / "playlist.csv"
    csv_file.write_text(
        '"Track URI","Track Name","Artist URI(s)","Artist Name(s)","Album URI","Album Name"\n'
        '"spotify:track:4k9H","Born To Die","spotify:art:00F","Lana Del Rey","spotify:alb:0D","Born To Die"\n'
    )

    with patch("artist_manager.download_single_track") as mock_download, \
         patch("artist_manager.embed_downloaded_track") as mock_embed, \
         patch("artist_manager.cleanup_artist_dir") as mock_cleanup, \
         patch("artist_manager.glob.glob") as mock_glob, \
         patch("artist_manager.extract_tracks_from_csv") as mock_extract:
        mock_glob.return_value = [str(csv_file)]
        mock_extract.return_value = ["Lana Del Rey - Born To Die"]
        mock_download.return_value = (True, str(artist_dir / "Born To Die.m4a"))
        mock_embed.return_value = True

        success = run_yt_download("Lana Del Rey", threads=2)
        assert success is True
        mock_download.assert_called_once()
        mock_embed.assert_called_once()
        mock_cleanup.assert_called_once_with("songs/Lana Del Rey", "m4a")


def test_run_interactive_mode_yt_download():
    with patch("artist_manager.load_spotify_credentials") as mock_creds, \
         patch("artist_manager.Prompt.ask") as mock_prompt_ask, \
         patch("artist_manager.Confirm.ask") as mock_confirm_ask, \
         patch("artist_manager.run_yt_download") as mock_run_yt, \
         patch("os.makedirs") as mock_makedirs:
         
        mock_creds.return_value = {"client_id": "id", "client_secret": "secret"}
        mock_confirm_ask.return_value = False
        
        # Side effect for Prompt.ask:
        # 1. Enter the Artist Name: "Lana Del Rey"
        # 2. Select option: "6" (Download from Text File)
        # 3. Select audio format: "m4a"
        # 4. Enter number of concurrent download threads: "5"
        mock_prompt_ask.side_effect = ["Lana Del Rey", "6", "m4a", "5"]
        mock_run_yt.return_value = True
        
        run_interactive_mode()
        
        mock_makedirs.assert_called_once_with("songs/Lana Del Rey", exist_ok=True)
        mock_run_yt.assert_called_once_with("Lana Del Rey", "songs/ytcookies.txt" if os.path.exists("songs/ytcookies.txt") else None, None, "m4a", 5)


def test_download_lyrics_for_all_m4a(tmp_path):
    from artist_manager import download_lyrics_for_all_m4a
    
    # Setup directories
    artist_dir = tmp_path / "songs" / "Lana Del Rey"
    artist_dir.mkdir(parents=True)
    
    # Create a dummy m4a file
    m4a_file = artist_dir / "Born To Die.m4a"
    m4a_file.write_text("dummy audio")
    
    # Mock urllib.request
    mock_response = MagicMock()
    mock_response.__enter__.return_value.read.return_value = b'[{"syncedLyrics": "[00:10.00] Test Synced Lyric"}]'
    
    with patch("artist_manager.glob.glob") as mock_glob, \
         patch("urllib.request.urlopen") as mock_urlopen, \
         patch("os.path.exists") as mock_exists:
         
        # Mock glob to return our dummy file
        mock_glob.return_value = [str(m4a_file)]
        mock_urlopen.return_value = mock_response
        mock_exists.side_effect = lambda path: True if path == "songs/Lana Del Rey" else False
        
        with patch("builtins.open", mock_open()) as mocked_file:
            download_lyrics_for_all_m4a("Lana Del Rey")
            mock_urlopen.assert_called_once()
            mocked_file().write.assert_called_with("[00:10.00] Test Synced Lyric")


def test_parse_track_query():
    from metadata_embedder import parse_track_query, sanitize_filename

    assert parse_track_query("Lana Del Rey - Born To Die") == ("Lana Del Rey", "Born To Die")
    assert sanitize_filename('Track: Name?') == "Track_ Name_"


def test_cleanup_artist_dir(tmp_path):
    from metadata_embedder import cleanup_artist_dir

    artist_dir = tmp_path / "Lana Del Rey"
    artist_dir.mkdir()
    (artist_dir / "Song.m4a").write_text("audio")
    (artist_dir / "Song.lrc").write_text("[00:00.00] lyric")
    (artist_dir / "playlist.csv").write_text("csv")
    (artist_dir / "thumb.webp").write_text("thumb")
    (artist_dir / "tracks.txt").write_text("list")

    cleanup_artist_dir(str(artist_dir), "m4a")

    remaining = {path.name for path in artist_dir.iterdir()}
    assert remaining == {"Song.m4a", "Song.lrc", "playlist.csv", "tracks.txt"}


def test_cleanup_track_artifacts_does_not_delete_remixes(tmp_path):
    from metadata_embedder import cleanup_track_artifacts

    # Create dummy directory structure
    (tmp_path / "Song.m4a").write_text("audio")
    (tmp_path / "Song.webp").write_text("cover")
    (tmp_path / "Song (Remix).m4a").write_text("remix audio")

    cleanup_track_artifacts(str(tmp_path / "Song.m4a"))

    # Verify Song (Remix).m4a is preserved, while Song.webp is deleted
    assert (tmp_path / "Song.m4a").exists()
    assert (tmp_path / "Song (Remix).m4a").exists()
    assert not (tmp_path / "Song.webp").exists()


def test_embed_m4a_metadata(tmp_path):
    from metadata_embedder import embed_m4a_metadata

    audio_path = tmp_path / "download.m4a"
    audio_path.write_bytes(b"\x00" * 64)

    itunes_result = {
        "trackName": "Born To Die",
        "artistName": "Lana Del Rey",
        "collectionName": "Born To Die",
        "primaryGenreName": "Alternative",
        "releaseDate": "2012-06-11T07:00:00Z",
        "trackNumber": 1,
        "trackCount": 12,
        "discNumber": 1,
        "discCount": 1,
        "copyright": "Test",
        "collectionArtistName": "Lana Del Rey",
        "trackExplicitness": "notExplicit",
        "trackViewUrl": "https://music.apple.com/track/1",
        "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/100x100bb.jpg",
    }

    with patch("metadata_embedder.search_itunes", return_value=itunes_result), \
         patch("metadata_embedder.fetch_bytes", return_value=b"jpeg"), \
         patch("metadata_embedder.fetch_synced_lyrics", return_value="[00:10.00] lyric"), \
         patch("metadata_embedder.MP4") as mock_mp4:
        mock_audio = MagicMock()
        mock_mp4.return_value = mock_audio

        success, final_path = embed_m4a_metadata(str(audio_path), "Lana Del Rey", "Born To Die")

    assert success is True
    assert final_path == str(tmp_path / "Born To Die.m4a")
    assert (tmp_path / "Born To Die.lrc").exists()
    mock_audio.save.assert_called_once()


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
