import os
from unittest.mock import patch, MagicMock
from music_manager.metadata import (
    search_itunes,
    embed_m4a_metadata,
    cleanup_track_artifacts,
    cleanup_artist_dir,
    _get_artist_collection_ids,
    _pick_lyrics_from_results,
    fetch_lyrics,
    fetch_synced_lyrics,
    resolve_canonical_title,
    resolve_itunes_metadata,
    resolve_track_on_album,
    is_censorship_masked,
    passes_match_quality,
    artists_match,
    primary_artist,
    clean_title_for_comparison,
    is_valid_substring_match,
    clear_metadata_caches,
)


def test_resolve_canonical_title_prefers_uncensored_tracklist():
    itunes_name = "F****d My Way Up to the Top"
    tracklist_title = "Fucked My Way Up To The Top"

    assert is_censorship_masked(itunes_name)
    assert not is_censorship_masked(tracklist_title)
    assert resolve_canonical_title(itunes_name, tracklist_title) == tracklist_title


def test_resolve_canonical_title_keeps_itunes_when_unmasked():
    assert resolve_canonical_title("Heroin", "Heroin") == "Heroin"
    assert resolve_canonical_title("Born To Die", "Born To Die") == "Born To Die"


def test_resolve_canonical_title_keeps_itunes_when_tracklist_also_masked():
    masked = "F**k"
    assert resolve_canonical_title(masked, "S**t") == masked


def test_embed_m4a_metadata_uses_uncensored_tracklist_title(tmp_path):
    audio_path = tmp_path / "download.m4a"
    audio_path.write_bytes(b"\x00" * 64)

    itunes_result = {
        "trackName": "F****d My Way Up to the Top",
        "artistName": "Lana Del Rey",
        "collectionName": "Ultraviolence",
        "primaryGenreName": "Alternative",
        "releaseDate": "2014-06-13T07:00:00Z",
        "trackNumber": 7,
        "trackCount": 11,
        "discNumber": 1,
        "discCount": 1,
        "copyright": "Test",
        "collectionArtistName": "Lana Del Rey",
        "trackExplicitness": "explicit",
        "trackViewUrl": "https://music.apple.com/track/1",
        "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/100x100bb.jpg",
    }

    with patch("music_manager.metadata.resolve_itunes_metadata", return_value=itunes_result), \
         patch("music_manager.metadata.fetch_bytes", return_value=b"jpeg"), \
         patch("music_manager.metadata.fetch_lyrics", return_value=(None, None)), \
         patch("music_manager.metadata.MP4") as mock_mp4:
        mock_audio = MagicMock()
        mock_mp4.return_value = mock_audio

        success, final_path = embed_m4a_metadata(
            str(audio_path),
            "Lana Del Rey",
            "Fucked My Way Up To The Top",
        )

    assert success is True
    assert final_path == str(tmp_path / "Fucked My Way Up To The Top.m4a")
    assert mock_audio.__setitem__.call_args_list[0][0][1] == ["Fucked My Way Up To The Top"]


def test_search_itunes_rejects_wrong_artist():
    search_itunes.cache_clear()
    with patch("music_manager.metadata.fetch_json") as mock_fetch:
        mock_fetch.return_value = {
            "results": [{
                "trackName": "Born To Die",
                "artistName": "Shaboozey",
                "collectionName": "The Outlaw Cherie Lee & Other Western Tales",
            }]
        }
        with patch("music_manager.metadata._get_artist_collection_ids", return_value=()):
            result = search_itunes("Lana Del Rey", "Born To Die")

    assert result is None


def test_resolve_track_on_album_uses_album_tracklist():
    resolve_track_on_album.cache_clear()
    _search_album_collections = __import__(
        "music_manager.metadata", fromlist=["_search_album_collections"]
    )._search_album_collections
    _get_album_tracks = __import__(
        "music_manager.metadata", fromlist=["_get_album_tracks"]
    )._get_album_tracks
    _search_album_collections.cache_clear()
    _get_album_tracks.cache_clear()

    album_hit = {
        "wrapperType": "collection",
        "collectionId": 123,
        "collectionName": "Born to Die",
        "artistName": "Lana Del Rey",
        "trackCount": 13,
    }
    track_hit = {
        "wrapperType": "track",
        "kind": "song",
        "trackName": "Summertime Sadness",
        "artistName": "Lana Del Rey",
        "collectionName": "Born to Die",
        "trackNumber": 11,
        "trackCount": 13,
    }

    with patch("music_manager.metadata._search_album_collections", return_value=(album_hit,)), \
         patch("music_manager.metadata._get_album_tracks", return_value=(album_hit, track_hit)):
        result = resolve_track_on_album("Lana Del Rey", "Born to Die", "Summertime Sadness")

    assert result == track_hit


def test_resolve_itunes_metadata_prefers_album_lookup():
    resolve_itunes_metadata.cache_clear()
    album_track = {
        "trackName": "Summertime Sadness",
        "artistName": "Lana Del Rey",
        "collectionName": "Born to Die",
    }

    with patch("music_manager.metadata.resolve_track_on_album", return_value=album_track) as mock_album, \
         patch("music_manager.metadata.search_itunes") as mock_search:
        result = resolve_itunes_metadata("Lana Del Rey", "Summertime Sadness", "Born to Die")

    assert result == album_track
    mock_album.assert_called_once()
    mock_search.assert_not_called()


def test_passes_match_quality_rejects_karaoke_album():
    result = {
        "trackName": "Gods & Monsters",
        "artistName": "Lana Del Rey",
        "collectionName": "Gods & Monsters (Karaoke Version) - Single",
    }
    assert passes_match_quality("Lana Del Rey", "Gods & Monsters", result) is False


def test_artists_match_rejects_empty_candidate():
    assert artists_match("Lana Del Rey", "") is False
    assert artists_match("", "Lana Del Rey") is False


def test_clear_metadata_caches():
    clear_metadata_caches()
    with patch("music_manager.metadata.fetch_json", return_value={"results": []}):
        search_itunes("Test Artist", "Test Song")
    assert search_itunes.cache_info().currsize >= 1
    clear_metadata_caches()
    assert search_itunes.cache_info().currsize == 0


def test_resolve_track_on_album_skips_non_matching_collection():
    resolve_track_on_album.cache_clear()
    from music_manager.metadata import _search_album_collections, _get_album_tracks

    _search_album_collections.cache_clear()
    _get_album_tracks.cache_clear()

    wrong_album = {
        "wrapperType": "collection",
        "collectionId": 999,
        "collectionName": "Ultraviolence",
        "artistName": "Lana Del Rey",
        "trackCount": 14,
    }
    track_on_wrong_album = {
        "wrapperType": "track",
        "kind": "song",
        "trackName": "Summertime Sadness",
        "artistName": "Lana Del Rey",
        "collectionName": "Ultraviolence",
    }

    with patch(
        "music_manager.metadata._search_album_collections",
        return_value=(wrong_album,),
    ), patch(
        "music_manager.metadata._get_album_tracks",
        return_value=(wrong_album, track_on_wrong_album),
    ):
        result = resolve_track_on_album("Lana Del Rey", "Born to Die", "Summertime Sadness")

    assert result is None


def test_resolve_track_on_album_rejects_wrong_artist():
    resolve_track_on_album.cache_clear()
    from music_manager.metadata import _search_album_collections, _get_album_tracks

    _search_album_collections.cache_clear()
    _get_album_tracks.cache_clear()

    album_hit = {
        "wrapperType": "collection",
        "collectionId": 123,
        "collectionName": "Born to Die",
        "artistName": "Shaboozey",
        "trackCount": 13,
    }
    track_hit = {
        "wrapperType": "track",
        "kind": "song",
        "trackName": "Born To Die",
        "artistName": "Shaboozey",
        "collectionName": "Born to Die",
    }

    with patch(
        "music_manager.metadata._search_album_collections",
        return_value=(album_hit,),
    ), patch(
        "music_manager.metadata._get_album_tracks",
        return_value=(album_hit, track_hit),
    ):
        result = resolve_track_on_album("Lana Del Rey", "Born to Die", "Born To Die")

    assert result is None


def test_resolve_track_on_album_rejects_karaoke_collection():
    resolve_track_on_album.cache_clear()
    from music_manager.metadata import _search_album_collections, _get_album_tracks

    _search_album_collections.cache_clear()
    _get_album_tracks.cache_clear()

    album_hit = {
        "wrapperType": "collection",
        "collectionId": 456,
        "collectionName": "Gods & Monsters (Karaoke Version) - Single",
        "artistName": "Lana Del Rey",
        "trackCount": 1,
    }
    track_hit = {
        "wrapperType": "track",
        "kind": "song",
        "trackName": "Gods & Monsters",
        "artistName": "Lana Del Rey",
        "collectionName": "Gods & Monsters (Karaoke Version) - Single",
    }

    with patch(
        "music_manager.metadata._search_album_collections",
        return_value=(album_hit,),
    ), patch(
        "music_manager.metadata._get_album_tracks",
        return_value=(album_hit, track_hit),
    ):
        result = resolve_track_on_album("Lana Del Rey", "Gods & Monsters", "Gods & Monsters")

    assert result is None


def test_resolve_itunes_metadata_falls_back_when_album_misses():
    resolve_itunes_metadata.cache_clear()
    fallback = {
        "trackName": "Heroin",
        "artistName": "Lana Del Rey",
        "collectionName": "Lust for Life",
    }

    with patch("music_manager.metadata.resolve_track_on_album", return_value=None), \
         patch("music_manager.metadata.search_itunes", return_value=fallback) as mock_search:
        result = resolve_itunes_metadata("Lana Del Rey", "Heroin", "Lust for Life")

    assert result == fallback
    mock_search.assert_called_once_with("Lana Del Rey", "Heroin")


def test_embed_m4a_metadata_passes_album_to_resolver(tmp_path):
    audio_path = tmp_path / "download.m4a"
    audio_path.write_bytes(b"\x00" * 64)

    itunes_result = {
        "trackName": "Summertime Sadness",
        "artistName": "Lana Del Rey",
        "collectionName": "Born to Die",
        "primaryGenreName": "Alternative",
        "releaseDate": "2012-06-11T07:00:00Z",
        "trackNumber": 11,
        "trackCount": 13,
        "discNumber": 1,
        "discCount": 1,
        "copyright": "Test",
        "collectionArtistName": "Lana Del Rey",
        "trackExplicitness": "notExplicit",
        "trackViewUrl": "https://music.apple.com/track/1",
        "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/100x100bb.jpg",
    }

    with patch("music_manager.metadata.resolve_itunes_metadata", return_value=itunes_result) as mock_resolve, \
         patch("music_manager.metadata.fetch_bytes", return_value=b"jpeg"), \
         patch("music_manager.metadata.fetch_lyrics", return_value=(None, None)), \
         patch("music_manager.metadata.MP4") as mock_mp4:
        mock_mp4.return_value = MagicMock()
        embed_m4a_metadata(
            str(audio_path),
            "Lana Del Rey",
            "Summertime Sadness",
            album="Born to Die",
        )

    mock_resolve.assert_called_once_with(
        "Lana Del Rey",
        "Summertime Sadness",
        "Born to Die",
    )


def test_fetch_cover_for_match_caches_by_collection_id():
    from music_manager.metadata import (
        clear_metadata_caches,
        fetch_cover_for_match,
        _fetch_album_art_cached,
    )

    clear_metadata_caches()
    match = {
        "collectionId": 12345,
        "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/100x100bb.jpg",
    }

    with patch("music_manager.metadata.fetch_bytes", return_value=b"jpeg-bytes") as mock_fetch:
        first = fetch_cover_for_match(match)
        second = fetch_cover_for_match(match)

    assert first == second == b"jpeg-bytes"
    mock_fetch.assert_called_once()
    assert _fetch_album_art_cached.cache_info().currsize == 1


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

    with patch("music_manager.metadata.resolve_itunes_metadata", return_value=itunes_result), \
         patch("music_manager.metadata.fetch_bytes", return_value=b"jpeg"), \
         patch("music_manager.metadata.fetch_lyrics", return_value=("[00:10.00] lyric", "synced")), \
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


def test_search_itunes_no_match_returns_none():
    search_itunes.cache_clear()
    with patch("music_manager.metadata.fetch_json") as mock_fetch, \
         patch("music_manager.metadata._get_artist_collection_ids", return_value=()):
        mock_fetch.return_value = {
            "results": [{"trackName": "Unrelated Song", "artistName": "Other Artist"}]
        }
        result = search_itunes("Lana Del Rey", "Heroin")

    assert result is None


def test_search_itunes_censored_keyword_fallback():
    search_itunes.cache_clear()
    _get_artist_collection_ids.cache_clear()
    
    def mock_fetch_json_by_url(url):
        import urllib.parse
        parsed = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(parsed.query)
        
        if "search" in url:
            term = params.get("term", [""])[0]
            entity = params.get("entity", [""])[0]
            if "Heroin" in term:
                return {"results": []}
            elif entity == "musicArtist":
                return {"results": [{"wrapperType": "artist", "artistName": "Lana Del Rey", "artistId": 464296584}]}
        elif "lookup" in url:
            lookup_id = params.get("id", [""])[0]
            entity = params.get("entity", [""])[0]
            if lookup_id == "464296584" and entity == "album":
                return {"results": [
                    {"wrapperType": "artist", "artistName": "Lana Del Rey", "artistId": 464296584},
                    {"wrapperType": "collection", "collectionName": "Lust for Life", "collectionId": 1440899893}
                ]}
            elif lookup_id == "1440899893" and entity == "song":
                return {"results": [
                    {"wrapperType": "collection", "collectionName": "Lust for Life", "collectionId": 1440899893},
                    {
                        "wrapperType": "track",
                        "kind": "song",
                        "trackName": "Heroin",
                        "trackNumber": 14,
                        "artistName": "Lana Del Rey",
                        "collectionName": "Lust for Life",
                        "primaryGenreName": "Alternative",
                        "releaseDate": "2017-07-21T07:00:00Z",
                        "trackCount": 16,
                        "discNumber": 1,
                        "discCount": 1,
                        "copyright": "Interscope",
                        "collectionArtistName": "Lana Del Rey",
                        "trackExplicitness": "notExplicit",
                        "trackViewUrl": "https://music.apple.com/track/heroin",
                        "artworkUrl100": "https://is-artwork.jpg"
                    }
                ]}
        return {"results": []}

    with patch("music_manager.metadata.fetch_json", side_effect=mock_fetch_json_by_url):
        result = search_itunes("Lana Del Rey", "Heroin")
        
    assert result is not None
    assert result["trackName"] == "Heroin"
    assert result["collectionName"] == "Lust for Life"
    assert result["trackNumber"] == 14


def test_get_artist_collection_ids_cached():
    search_itunes.cache_clear()
    _get_artist_collection_ids.cache_clear()

    def mock_fetch_json_by_url(url):
        import urllib.parse
        parsed = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(parsed.query)

        if "search" in url and params.get("entity", [""])[0] == "musicArtist":
            return {"results": [{"artistId": 464296584}]}
        if "lookup" in url and params.get("entity", [""])[0] == "album":
            return {"results": [
                {"wrapperType": "collection", "collectionId": 1440899893},
                {"wrapperType": "collection", "collectionId": 1440899900},
            ]}
        return {"results": []}

    with patch("music_manager.metadata.fetch_json", side_effect=mock_fetch_json_by_url):
        ids1 = _get_artist_collection_ids("Lana Del Rey")
        ids2 = _get_artist_collection_ids("Lana Del Rey")

    assert ids1 == (1440899893, 1440899900)
    assert ids2 == ids1
    assert _get_artist_collection_ids.cache_info().hits == 1


def test_embed_m4a_metadata_writes_uniform_album_artist_and_album(tmp_path):
    audio_path = tmp_path / "song.m4a"
    audio_path.write_bytes(b"\x00" * 64)

    itunes_result = {
        "trackName": "Lust for Life (feat. The Weeknd)",
        "artistName": "Lana Del Rey & The Weeknd",
        "collectionName": "Lust for Life (Deluxe)",
        "primaryGenreName": "Alternative",
        "releaseDate": "2017-07-21T07:00:00Z",
        "trackNumber": 2,
        "trackCount": 16,
        "discNumber": 1,
        "discCount": 1,
        "copyright": "Interscope",
        "trackExplicitness": "notExplicit",
        "trackViewUrl": "https://music.apple.com/track/2",
        "artworkUrl100": "",
    }

    with patch("music_manager.metadata.resolve_itunes_metadata", return_value=itunes_result), \
         patch("music_manager.metadata.fetch_lyrics", return_value=(None, None)), \
         patch("music_manager.metadata.MP4") as mock_mp4:
        mock_audio = MagicMock()
        mock_mp4.return_value = mock_audio

        success, final_path = embed_m4a_metadata(
            str(audio_path),
            "Lana Del Rey",
            "Lust for Life",
            album="Lust for Life",
        )

    assert success is True
    # Verify that the album is set to the uniform parameter "Lust for Life" instead of the iTunes deluxe name
    mock_audio.__setitem__.assert_any_call("\xa9alb", ["Lust for Life"])
    # Verify that Album Artist (aART) is set to uniform "Lana Del Rey" instead of track featured artists
    mock_audio.__setitem__.assert_any_call("aART", ["Lana Del Rey"])


def test_resolve_track_on_album_injects_collection_details():
    resolve_track_on_album.cache_clear()
    from music_manager.metadata import _search_album_collections, _get_album_tracks

    _search_album_collections.cache_clear()
    _get_album_tracks.cache_clear()

    album_collection = {
        "wrapperType": "collection",
        "collectionId": 777,
        "collectionName": "Lust for Life",
        "artistName": "Lana Del Rey",
        "releaseDate": "2017-07-21T07:00:00Z",
        "trackCount": 16,
    }
    track_item = {
        "wrapperType": "track",
        "kind": "song",
        "trackName": "Heroin",
        "artistName": "Lana Del Rey",
        "collectionName": "Lust For Life (Censored)",
        "releaseDate": "2017-07-21T12:00:00Z",
    }

    with patch(
        "music_manager.metadata._search_album_collections",
        return_value=(album_collection,),
    ), patch(
        "music_manager.metadata._get_album_tracks",
        return_value=(album_collection, track_item),
    ):
        result = resolve_track_on_album("Lana Del Rey", "Lust for Life", "Heroin")

    assert result is not None
    # Assert album name has been unified to collection's capitalization
    assert result["collectionName"] == "Lust for Life"
    # Assert collection release date has been injected successfully
    assert result["collectionReleaseDate"] == "2017-07-21T07:00:00Z"


def test_embed_m4a_metadata_uses_collection_release_date(tmp_path):
    audio_path = tmp_path / "song.m4a"
    audio_path.write_bytes(b"\x00" * 64)

    itunes_result = {
        "trackName": "Love",
        "artistName": "Lana Del Rey",
        "collectionName": "Lust for Life",
        "releaseDate": "2017-02-18T12:00:00Z",  # Track-level date (single release)
        "collectionReleaseDate": "2017-07-21T07:00:00Z",  # Album-level date
        "trackNumber": 1,
        "trackCount": 16,
        "discNumber": 1,
        "discCount": 1,
        "copyright": "Interscope",
        "trackExplicitness": "notExplicit",
        "trackViewUrl": "https://music.apple.com/track/1",
        "artworkUrl100": "",
    }

    with patch("music_manager.metadata.resolve_itunes_metadata", return_value=itunes_result), \
         patch("music_manager.metadata.fetch_lyrics", return_value=(None, None)), \
         patch("music_manager.metadata.MP4") as mock_mp4:
        mock_audio = MagicMock()
        mock_mp4.return_value = mock_audio

        success, final_path = embed_m4a_metadata(
            str(audio_path),
            "Lana Del Rey",
            "Love",
        )

    assert success is True
    # Verify that the release date written is the unified album-level year (2017) instead of the full date
    mock_audio.__setitem__.assert_any_call("\xa9day", ["2017"])


def test_embed_m4a_metadata_prefers_sibling_album_year_when_outlier(tmp_path):
    album_peer = tmp_path / "peer.m4a"
    album_peer.write_bytes(b"\x00" * 64)
    target = tmp_path / "target.m4a"
    target.write_bytes(b"\x00" * 64)

    # Prepare a real MP4 peer tag snapshot through mocked MP4 object for deterministic unit behavior.
    peer_audio = MagicMock()
    peer_audio.get.side_effect = lambda key, default=None: {
        "\xa9alb": ["Norman Fucking Rockwell!"],
        "\xa9day": ["2019"],
    }.get(key, default if default is not None else [""])

    target_audio = MagicMock()

    def fake_mp4(path):
        if str(path).endswith("peer.m4a"):
            return peer_audio
        return target_audio

    itunes_result = {
        "trackName": "Norman fucking Rockwell",
        "artistName": "Lana Del Rey",
        "collectionName": "Norman Fucking Rockwell!",
        "releaseDate": "2020-01-01T00:00:00Z",
        "trackNumber": 1,
        "trackCount": 14,
        "discNumber": 1,
        "discCount": 1,
        "trackExplicitness": "notExplicit",
    }

    with patch("music_manager.metadata.resolve_itunes_metadata", return_value=itunes_result), \
         patch("music_manager.metadata.fetch_lyrics", return_value=(None, None)), \
         patch("music_manager.metadata.fetch_cover_for_match", return_value=None), \
         patch("music_manager.metadata.MP4", side_effect=fake_mp4):
        success, _ = embed_m4a_metadata(str(target), "Lana Del Rey", "Norman fucking Rockwell")

    assert success is True
    target_audio.__setitem__.assert_any_call("\xa9day", ["2019"])


def test_clean_title_for_comparison():
    from music_manager.metadata import clean_title_for_comparison
    # Strip remasters and years
    assert clean_title_for_comparison("Blue Jeans - Remastered 2011") == "blue jeans"
    assert clean_title_for_comparison("Blue Jeans (2012 Remaster)") == "blue jeans"
    # Keep remixes and sped up versions
    assert clean_title_for_comparison("Summertime Sadness - Sped Up") == "summertime sadness sped up"
    assert clean_title_for_comparison("Say Yes To Heaven - Dot Major Remix") == "say yes to heaven dot major remix"
    # Clean up standard characters
    assert clean_title_for_comparison("Love song") == "love song"
    assert clean_title_for_comparison("Love") == "love"


def test_search_itunes_substring_safety():
    search_itunes.cache_clear()
    with patch("music_manager.metadata.fetch_json") as mock_fetch:
        # Mock search results returning "Love" on iTunes when searching for "Love song"
        mock_fetch.return_value = {
            "results": [
                {
                    "trackName": "Love",
                    "artistName": "Lana Del Rey",
                    "collectionName": "Lust for Life",
                }
            ]
        }
        with patch("music_manager.metadata._get_artist_collection_ids", return_value=()):
            # "Love" should NOT match "Love song" because of strict substring safety
            res1 = search_itunes("Lana Del Rey", "Love song")
            assert res1 is None

            # "Love" should NOT match "Fuck it I love you"
            res2 = search_itunes("Lana Del Rey", "Fuck it I love you")
            assert res2 is None

        # Mock search results returning "Say Yes To Heaven" on iTunes when searching for remix
        mock_fetch.return_value = {
            "results": [
                {
                    "trackName": "Say Yes To Heaven",
                    "artistName": "Lana Del Rey",
                    "collectionName": "Say Yes To Heaven - Single",
                }
            ]
        }
        with patch("music_manager.metadata._get_artist_collection_ids", return_value=()):
            # "Say Yes To Heaven" (original) should NOT match "Say Yes To Heaven - Dot Major Remix"
            res3 = search_itunes("Lana Del Rey", "Say Yes To Heaven - Dot Major Remix")
            assert res3 is None


def test_primary_artist():
    assert primary_artist("Lana Del Rey, A$AP Rocky") == "Lana Del Rey"
    assert primary_artist("Lana Del Rey") == "Lana Del Rey"
    assert primary_artist("") == ""


def test_clean_title_strips_soundtrack_qualifiers():
    long_title = 'Once Upon a Dream - From "Maleficent" / Pop Version'
    short_title = "Once Upon a Dream"
    assert clean_title_for_comparison(long_title) == clean_title_for_comparison(short_title)


def test_is_valid_substring_match_reverse_soundtrack_title():
    long_title = 'Once Upon a Dream - From "Maleficent" / Pop Version'
    short_title = "Once Upon a Dream"
    assert is_valid_substring_match(long_title, short_title) is True
    assert is_valid_substring_match(short_title, long_title) is True


def test_search_itunes_joint_artist_uses_primary_for_quality_gate():
    search_itunes.cache_clear()
    with patch("music_manager.metadata.fetch_json") as mock_fetch:
        mock_fetch.return_value = {
            "results": [{
                "trackName": "Summer Bummer",
                "artistName": "Lana Del Rey",
                "collectionName": "Lust for Life",
            }]
        }
        with patch("music_manager.metadata._get_artist_collection_ids", return_value=()):
            result = search_itunes(
                "Lana Del Rey, A$AP Rocky, Playboi Carti",
                "Summer Bummer",
            )
    assert result is not None
    assert result["trackName"] == "Summer Bummer"


def test_censored_fallback_uses_primary_artist_for_album_walk():
    from music_manager.metadata import _resolve_censored_track_fallback

    with patch("music_manager.metadata._get_artist_collection_ids") as mock_collections:
        mock_collections.return_value = ()
        _resolve_censored_track_fallback("Lana Del Rey, A$AP Rocky", "Groupie Love")
    mock_collections.assert_called_once_with("Lana Del Rey")


def test_embed_m4a_metadata_tracklist_fallback(tmp_path):
    audio_path = tmp_path / "download.m4a"
    audio_path.write_bytes(b"\x00" * 64)

    with patch("music_manager.metadata.resolve_itunes_metadata", return_value=None), \
         patch("music_manager.metadata.fetch_lyrics", return_value=(None, None)), \
         patch("music_manager.metadata.MP4") as mock_mp4:
        mock_audio = MagicMock()
        mock_mp4.return_value = mock_audio

        success, final_path = embed_m4a_metadata(
            str(audio_path),
            "French Montana, Snoop Dogg, Wiz Khalifa, Lana Del Rey",
            "All For You",
            album="Coke Boys 4",
        )

    assert success is True
    assert final_path == str(tmp_path / "All For You.m4a")
    tag_calls = {call[0][0]: call[0][1] for call in mock_audio.__setitem__.call_args_list}
    assert tag_calls["\xa9nam"] == ["All For You"]
    assert tag_calls["\xa9ART"] == ["French Montana"]
    assert tag_calls["\xa9alb"] == ["Coke Boys 4"]


def test_embed_m4a_metadata_no_fallback_without_tracklist_hints(tmp_path):
    audio_path = tmp_path / "download.m4a"
    audio_path.write_bytes(b"\x00" * 64)

    with patch("music_manager.metadata.resolve_itunes_metadata", return_value=None):
        success, final_path = embed_m4a_metadata(str(audio_path), "", "All For You", album=None)

    assert success is False
    assert final_path == str(audio_path)


def test_search_itunes_matches_soundtrack_long_tracklist_title():
    search_itunes.cache_clear()
    with patch("music_manager.metadata.fetch_json") as mock_fetch:
        mock_fetch.return_value = {
            "results": [{
                "trackName": "Once Upon a Dream",
                "artistName": "Lana Del Rey",
                "collectionName": "Once Upon a Dream - Single",
            }]
        }
        with patch("music_manager.metadata._get_artist_collection_ids", return_value=()):
            result = search_itunes(
                "Lana Del Rey",
                'Once Upon a Dream - From "Maleficent" / Pop Version',
            )
    assert result is not None
    assert result["trackName"] == "Once Upon a Dream"


def test_pick_lyrics_prefers_synced_over_plain():
    results = [
        {"plainLyrics": "plain first", "syncedLyrics": None},
        {"plainLyrics": "ignored", "syncedLyrics": "[00:01.00] synced line"},
    ]
    text, source = _pick_lyrics_from_results(results)
    assert source == "synced"
    assert text == "[00:01.00] synced line"


def test_pick_lyrics_synced_in_later_row_beats_earlier_plain():
    results = [
        {"plainLyrics": "plain only row", "syncedLyrics": None},
        {"plainLyrics": "more plain", "syncedLyrics": "[00:05.00] late sync"},
    ]
    text, source = _pick_lyrics_from_results(results)
    assert source == "synced"
    assert "late sync" in text


def test_pick_lyrics_plain_when_no_synced():
    results = [
        {"plainLyrics": "line one\nline two"},
        {"plainLyrics": "other", "syncedLyrics": None},
    ]
    text, source = _pick_lyrics_from_results(results)
    assert source == "plain"
    assert "line one" in text


def test_pick_lyrics_empty():
    assert _pick_lyrics_from_results([]) == (None, None)
    assert _pick_lyrics_from_results([{"name": "x"}]) == (None, None)


@patch("music_manager.metadata._lrclib_search_results")
def test_fetch_lyrics_picks_closest_duration(mock_search):
    mock_search.return_value = [
        {"duration": 240, "syncedLyrics": "[00:01.00] long\n"},
        {"duration": 180, "syncedLyrics": "[00:01.00] short\n"},
    ]
    text, source = fetch_lyrics("Artist", "Song", target_duration=181)
    assert source == "synced"
    assert "short" in text


def test_fetch_lyrics_structured_then_q_fallback():
    with patch("music_manager.metadata._lrclib_search_results") as mock_search:
        mock_search.side_effect = [
            [{"plainLyrics": "plain"}],
            [{"syncedLyrics": "[00:00.50] from fallback"}],
        ]
        text, source = fetch_lyrics("Artist", "Title", album="Album")
    assert source == "plain"
    assert text == "plain"

    with patch("music_manager.metadata._lrclib_search_results", return_value=[]), \
         patch("music_manager.metadata.fetch_json", return_value=[
             {"syncedLyrics": "[00:00.50] from q"}
         ]):
        text, source = fetch_lyrics("Artist", "Title")
    assert source == "synced"
    assert "from q" in text


def test_fetch_synced_lyrics_returns_only_synced():
    with patch("music_manager.metadata.fetch_lyrics", return_value=("plain text", "plain")):
        assert fetch_synced_lyrics("A", "T") is None
    with patch(
        "music_manager.metadata.fetch_lyrics",
        return_value=("[00:01.00] hi", "synced"),
    ):
        assert fetch_synced_lyrics("A", "T") == "[00:01.00] hi"


def test_embed_writes_lrc_only_for_synced_lyrics(tmp_path):
    audio_path = tmp_path / "track.m4a"
    audio_path.write_bytes(b"\x00" * 64)

    itunes_result = {
        "trackName": "Song",
        "artistName": "Artist",
        "collectionName": "Album",
        "primaryGenreName": "Pop",
        "releaseDate": "2020-01-01",
        "trackNumber": 1,
        "trackCount": 1,
        "discNumber": 1,
        "discCount": 1,
        "collectionArtistName": "Artist",
        "trackExplicitness": "notExplicit",
    }

    with patch("music_manager.metadata.resolve_itunes_metadata", return_value=itunes_result), \
         patch("music_manager.metadata.fetch_bytes", return_value=None), \
         patch("music_manager.metadata.fetch_lyrics", return_value=("Hello\nWorld", "plain")), \
         patch("music_manager.metadata.MP4") as mock_mp4:
        mock_audio = MagicMock()
        mock_mp4.return_value = mock_audio
        success, final_path = embed_m4a_metadata(str(audio_path), "Artist", "Song")

    assert success is True
    assert final_path == str(tmp_path / "Song.m4a")
    assert not (tmp_path / "Song.lrc").exists()
    lyrics_calls = [
        c for c in mock_audio.__setitem__.call_args_list
        if c[0][0] == "\xa9lyr"
    ]
    assert lyrics_calls
    assert lyrics_calls[0][0][1] == ["Hello\nWorld"]


def test_embed_writes_lrc_for_synced_source(tmp_path):
    audio_path = tmp_path / "track.m4a"
    audio_path.write_bytes(b"\x00" * 64)

    itunes_result = {
        "trackName": "Song",
        "artistName": "Artist",
        "collectionName": "Album",
        "primaryGenreName": "Pop",
        "releaseDate": "2020-01-01",
        "trackNumber": 1,
        "trackCount": 1,
        "discNumber": 1,
        "discCount": 1,
        "collectionArtistName": "Artist",
        "trackExplicitness": "notExplicit",
    }
    lrc = "[00:12.00] synced lyric line\n"

    with patch("music_manager.metadata.resolve_itunes_metadata", return_value=itunes_result), \
         patch("music_manager.metadata.fetch_bytes", return_value=None), \
         patch("music_manager.metadata.fetch_lyrics", return_value=(lrc, "synced")), \
         patch("music_manager.metadata.MP4") as mock_mp4:
        mock_audio = MagicMock()
        mock_mp4.return_value = mock_audio
        embed_m4a_metadata(str(audio_path), "Artist", "Song")

    assert (tmp_path / "Song.lrc").read_text(encoding="utf-8") == lrc

