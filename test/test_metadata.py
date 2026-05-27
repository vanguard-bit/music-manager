import os
from unittest.mock import patch, MagicMock
from music_manager.metadata import (
    search_itunes,
    embed_m4a_metadata,
    cleanup_track_artifacts,
    cleanup_artist_dir,
)


def test_cleanup_track_artifacts_preserves_remixes(tmp_path):
    # Create mock directory files
    (tmp_path / "Song.m4a").write_text("audio")
    (tmp_path / "Song.webp").write_text("artwork")
    (tmp_path / "Song (Remix).m4a").write_text("remix audio")

    cleanup_track_artifacts(str(tmp_path / "Song.m4a"))

    assert (tmp_path / "Song.m4a").exists()
    assert (tmp_path / "Song (Remix).m4a").exists()
    assert not (tmp_path / "Song.webp").exists()


def test_cleanup_track_artifacts_preserves_dot_prefixed_files(tmp_path):
    from music_manager.metadata import cleanup_track_artifacts

    (tmp_path / "Song.m4a").write_text("audio")
    (tmp_path / "Song.webp").write_text("artwork")
    (tmp_path / "Song.Remix.m4a").write_text("remix")
    (tmp_path / "Song.Part.1.m4a").write_text("part 1")

    cleanup_track_artifacts(str(tmp_path / "Song.m4a"))

    assert (tmp_path / "Song.m4a").exists()
    assert (tmp_path / "Song.Remix.m4a").exists()
    assert (tmp_path / "Song.Part.1.m4a").exists()
    assert not (tmp_path / "Song.webp").exists()


def test_embed_m4a_metadata_logic(tmp_path):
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

    with patch("music_manager.metadata.search_itunes", return_value=itunes_result), \
         patch("music_manager.metadata.fetch_bytes", return_value=b"jpeg"), \
         patch("music_manager.metadata.fetch_synced_lyrics", return_value="[00:10.00] lyric"), \
         patch("music_manager.metadata.MP4") as mock_mp4:
        mock_audio = MagicMock()
        mock_mp4.return_value = mock_audio

        success, final_path = embed_m4a_metadata(str(audio_path), "Lana Del Rey", "Born To Die")

    assert success is True
    assert final_path == str(tmp_path / "Born To Die.m4a")
    assert (tmp_path / "Born To Die.lrc").exists()
    mock_audio.save.assert_called_once()


def test_search_itunes_caching():
    search_itunes.cache_clear()
    with patch("music_manager.metadata.fetch_json") as mock_fetch:
        mock_fetch.return_value = {
            "results": [{"trackName": "Born To Die", "artistName": "Lana Del Rey"}]
        }

        # First call: should call mock_fetch
        res1 = search_itunes("Lana Del Rey", "Born To Die")
        assert res1 is not None
        assert res1["trackName"] == "Born To Die"
        mock_fetch.assert_called_once()

        # Second call: should hit cache, not call mock_fetch again
        res2 = search_itunes("Lana Del Rey", "Born To Die")
        assert res2 == res1
        assert mock_fetch.call_count == 1

        # Verify cache_info shows a hit
        info = search_itunes.cache_info()
        assert info.hits == 1
        assert info.misses == 1


def test_cleanup_artist_dir(tmp_path):
    # Allowed: .m4a, .lrc, .csv, .txt, .spotdl
    (tmp_path / "song.m4a").write_text("audio")
    (tmp_path / "song.lrc").write_text("lyrics")
    (tmp_path / "sync.spotdl").write_text("config")
    (tmp_path / "notes.txt").write_text("notes")
    (tmp_path / "data.csv").write_text("csv")
    (tmp_path / "song.webp").write_text("artwork")  # should be deleted
    (tmp_path / "other.temp").write_text("temp")    # should be deleted

    cleanup_artist_dir(str(tmp_path))

    assert (tmp_path / "song.m4a").exists()
    assert (tmp_path / "song.lrc").exists()
    assert (tmp_path / "sync.spotdl").exists()
    assert (tmp_path / "notes.txt").exists()
    assert (tmp_path / "data.csv").exists()
    assert not (tmp_path / "song.webp").exists()
    assert not (tmp_path / "other.temp").exists()
