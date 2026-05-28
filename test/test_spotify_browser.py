from unittest.mock import MagicMock, patch

import pytest

from music_manager.sources.spotify_browser import SOURCE_EMBED, SOURCE_PATHFINDER


def test_fetch_prefers_pathfinder():
    from music_manager.sources import spotify_browser

    gql_entries = [
        __import__("music_manager.playlist_contract", fromlist=["make_track_entry"]).make_track_entry(
            "A", "B", "Album"
        )
    ]

    with patch.object(spotify_browser, "_extract_sp_dc_from_browser", return_value="sp_dc"), patch.object(
        spotify_browser, "_get_web_player_access_token",
        return_value={"access_token": "tok"},
    ), patch.object(spotify_browser, "_load_secret_cipher_dict", return_value={"61": [44] * 26}), patch.object(
        spotify_browser, "_fetch_via_pathfinder", return_value=gql_entries
    ), patch.object(spotify_browser, "_fetch_via_embed") as mock_embed:
        result = spotify_browser.fetch(
            "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
            "firefox",
        )

    assert result.source == SOURCE_PATHFINDER
    assert len(result.entries) == 1
    mock_embed.assert_not_called()


def test_pull_require_album_rejects_embed(tmp_path):
    from music_manager.playlist_pull import AlbumsRequiredError, pull_spotify_browser

    embed_only = [
        __import__("music_manager.playlist_contract", fromlist=["make_track_entry"]).make_track_entry(
            "A", "B", None
        )
    ]
    fake_result = MagicMock(entries=embed_only, source=SOURCE_EMBED)

    with patch("music_manager.sources.spotify_browser.fetch", return_value=fake_result), patch(
        "music_manager.playlist_pull._playlist_csv_path",
        return_value=str(tmp_path / "playlist.csv"),
    ):
        with pytest.raises(AlbumsRequiredError):
            pull_spotify_browser("test", "https://open.spotify.com/playlist/x", "firefox", require_album=True)
