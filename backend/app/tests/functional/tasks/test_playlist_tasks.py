import threading

from tests import env_patch # noqa: F401

from flask import Flask
from spotipy import Spotify
from database import database

from tests.functional.helpers.mock_requests import *
from tests.functional.helpers.mock_responses import *
from tasks.playlist_tasks import (
    shuffle_playlist,
    create_playlist_from_liked_tracks,
    update_track_statistics,
    renew_shuffle_lock_until_stopped,
)
from utils.constants import SHUFFLE_LOCK_RENEW_INTERVAL_SECONDS, SHUFFLE_LOCK_TTL_SECONDS

SHUFFLED_PLAYLIST_PREFIX = "[Shuffled] "
LIKED_TRACKS_PLAYLIST_ID = "likedTracks"
SPOTIFY_PLAYLIST_URL = "open.spotify.com/playlist/spotifyPlaylistUrl"

shuffle_request = {
    "playlist_id": "playlist_id0",
    "playlist_name": "playlist_name0"
}

all_user_playlists_response_sample = {
    "items": [
        {
            "name": "playlist0",
            "id": "playlist0",
            "external_urls": {
                "spotify": SPOTIFY_PLAYLIST_URL
            }
        },
        {
            "name": "playlist1",
            "id": "playlist1",
            "external_urls": {
                "spotify": SPOTIFY_PLAYLIST_URL
            }
        },
        {
            "name": SHUFFLED_PLAYLIST_PREFIX + "playlist1",
            "id": "playlist1",
            "external_urls": {
                "spotify": SPOTIFY_PLAYLIST_URL
            }
        }
    ]
}

create_user_playlist_response = {
    "id": "new_playlist_id",
    "external_urls": {
        "spotify": SPOTIFY_PLAYLIST_URL
    }
}

playlist_add_items_response = {
    "snapshot_id": "snapshot_id_0"
}


############ shuffle_playlist ################


def test_shuffle_playlist_success(mocker, env_patch):
    # Prepare mocks
    mocker.patch("utils.util.update_task_progress", return_value=None)
    mocker.patch("utils.tracker_utils.update_user_trackers", return_value=None)
    mocker.patch("utils.tracker_utils.update_overall_trackers", return_value=None)
    mocker.patch("tasks.playlist_tasks.update_track_statistics.delay", return_value=None)
    mocker.patch.object(Spotify, "current_user_saved_tracks", return_value=mock_tracks_response)
    mocker.patch.object(Spotify, "playlist_items", side_effect=[mock_tracks_response, empty_all_user_playlists_response_sample])
    mocker.patch.object(Spotify, "current_user_playlists", return_value=all_user_playlists_response_sample)
    mocker.patch.object(Spotify, "me", return_value=mock_user_details_response)
    mocker.patch.object(Spotify, "user_playlist_create", return_value=create_user_playlist_response)
    mocker.patch.object(Spotify, "playlist_add_items", return_value=playlist_add_items_response)
    mocker.patch.object(database, "find_user",
        return_value={
            "user_id": "user_id",
            "user_attributes": {
                "trackers_enabled": True
            }
        }
    )
    mocker.patch.object(database, "insert_shuffle_event", return_value=None)

    response = shuffle_playlist(spotify_auth_sample, "playlist_id", "playlist_name")

    assert response["status"] == "success"
    assert response["playlist_uri"] == SPOTIFY_PLAYLIST_URL
    assert response["num_of_tracks"] == 2
    assert response["creation_time"] is not None


def test_shuffle_playlist_shuffled_playlist_exists_success(mocker, env_patch):
    # Prepare mocks
    mocker.patch("utils.util.update_task_progress", return_value=None)
    mocker.patch("utils.tracker_utils.update_user_trackers", return_value=None)
    mocker.patch("utils.tracker_utils.update_overall_trackers", return_value=None)
    mocker.patch("tasks.playlist_tasks.update_track_statistics.delay", return_value=None)
    mocker.patch.object(Spotify, "current_user_saved_tracks", return_value=mock_tracks_response)
    # The task fetches tracks for the source playlist, then the reuse path fetches
    # the tracks of the existing shuffled playlist. Each fetch pages until it hits
    # an empty page, so provide a populated page followed by an empty one per fetch.
    # Finally the reuse path checks the length of the cleared playlist.
    mocker.patch.object(
        Spotify,
        "playlist_items",
        side_effect=[
            mock_tracks_response,
            empty_all_user_playlists_response_sample,
            mock_tracks_response,
            empty_all_user_playlists_response_sample,
            {"total": 0},
        ],
    )
    mocker.patch.object(Spotify, "current_user_playlists", return_value=all_user_playlists_response_sample)
    mocker.patch.object(Spotify, "current_user_unfollow_playlist", return_value=True)
    mocker.patch.object(Spotify, "playlist", return_value={"tracks": {"total": 0}, "images": []})
    mocker.patch.object(Spotify, "playlist_remove_all_occurrences_of_items", return_value=None)
    mocker.patch.object(Spotify, "me", return_value=mock_user_details_response)
    mocker.patch.object(Spotify, "user_playlist_create", return_value=create_user_playlist_response)
    mocker.patch.object(Spotify, "playlist_add_items", return_value=playlist_add_items_response)
    mocker.patch.object(database, "find_user",
        return_value={
            "user_id": "user_id",
            "user_attributes": {
                "trackers_enabled": True
            }
        }
    )
    mocker.patch.object(database, "insert_shuffle_event", return_value=None)

    response = shuffle_playlist(spotify_auth_sample, "playlist_id", "playlist1")

    assert response["status"] == "success"
    assert response["playlist_uri"] == SPOTIFY_PLAYLIST_URL
    assert response["num_of_tracks"] == 2
    assert response["creation_time"] is not None


def test_shuffle_playlist_user_not_found_success(mocker, env_patch):
    # Testcase where cannot update trackers however shuffle can still proceed
    # Prepare mocks
    mocker.patch("utils.util.update_task_progress", return_value=None)
    mocker.patch("utils.tracker_utils.update_user_trackers", return_value=None)
    mocker.patch("utils.tracker_utils.update_overall_trackers", return_value=None)
    mocker.patch("tasks.playlist_tasks.update_track_statistics.delay", return_value=None)
    mocker.patch.object(Spotify, "current_user_saved_tracks", return_value=mock_tracks_response)
    mocker.patch.object(Spotify, "playlist_items", side_effect=[mock_tracks_response, empty_all_user_playlists_response_sample])
    mocker.patch.object(Spotify, "current_user_playlists", return_value=all_user_playlists_response_sample)
    mocker.patch.object(Spotify, "me", return_value=mock_user_details_response)
    mocker.patch.object(Spotify, "user_playlist_create", return_value=create_user_playlist_response)
    mocker.patch.object(Spotify, "playlist_add_items", return_value=playlist_add_items_response)
    mocker.patch.object(database, "find_user",
      return_value={
          "user_id": "user_id",
          "user_attributes": {
              "trackers_enabled": True
          }
      }
    )
    mocker.patch.object(database, "insert_shuffle_event", return_value=None)

    response = shuffle_playlist(spotify_auth_sample, "playlist_id", "playlist_name")

    assert response["status"] == "success"
    assert response["playlist_uri"] == SPOTIFY_PLAYLIST_URL
    assert response["num_of_tracks"] == 2
    assert response["creation_time"] is not None


def test_shuffle_playlist_playlist_tracks_empty_failure(mocker, env_patch):
    # Prepare mocks
    mocker.patch("utils.util.get_tracks_from_playlist", return_value=None)
    mocker.patch.object(database, "insert_shuffle_event", return_value=None)

    response = shuffle_playlist(spotify_auth_sample, "playlist_id", "playlist_name")

    assert response["status"] == "error"
    assert response["error"] == "No tracks found for playlist playlist_id"
    assert response["error_code"] == "no_tracks"


def test_shuffle_playlist_records_success_event(mocker, env_patch):
    # Prepare mocks
    mocker.patch("utils.util.update_task_progress", return_value=None)
    mocker.patch("utils.tracker_utils.update_user_trackers", return_value=None)
    mocker.patch("utils.tracker_utils.update_overall_trackers", return_value=None)
    mocker.patch("tasks.playlist_tasks.update_track_statistics.delay", return_value=None)
    mocker.patch.object(Spotify, "current_user_saved_tracks", return_value=mock_tracks_response)
    mocker.patch.object(Spotify, "playlist_items", side_effect=[mock_tracks_response, empty_all_user_playlists_response_sample])
    mocker.patch.object(Spotify, "current_user_playlists", return_value=all_user_playlists_response_sample)
    mocker.patch.object(Spotify, "me", return_value=mock_user_details_response)
    mocker.patch.object(Spotify, "user_playlist_create", return_value=create_user_playlist_response)
    mocker.patch.object(Spotify, "playlist_add_items", return_value=playlist_add_items_response)
    mocker.patch.object(database, "find_user",
        return_value={
            "user_id": "user_id",
            "user_attributes": {
                "trackers_enabled": True
            }
        }
    )
    mock_insert = mocker.patch.object(database, "insert_shuffle_event", return_value=None)

    shuffle_playlist(spotify_auth_sample, "playlist_id", "playlist_name")

    mock_insert.assert_called_once()
    recorded = mock_insert.call_args[0][0]
    assert recorded["status"] == "success"
    assert recorded["tracks_shuffled"] == 2
    assert recorded["user_id"] == "user_id"


def test_shuffle_playlist_records_failure_event(mocker, env_patch):
    # Prepare mocks
    mocker.patch("utils.util.get_tracks_from_playlist", return_value=None)
    mock_insert = mocker.patch.object(database, "insert_shuffle_event", return_value=None)

    shuffle_playlist(spotify_auth_sample, "playlist_id", "playlist_name")

    mock_insert.assert_called_once()
    recorded = mock_insert.call_args[0][0]
    assert recorded["status"] == "failed"
    assert recorded["error_message"] == "No tracks found for playlist playlist_id"


def test_shuffle_playlist_releases_queue_lock_when_finished(mocker, env_patch):
    # Prepare mocks
    mocker.patch("utils.util.update_task_progress", return_value=None)
    mocker.patch("utils.tracker_utils.update_user_trackers", return_value=None)
    mocker.patch("utils.tracker_utils.update_overall_trackers", return_value=None)
    mocker.patch.object(Spotify, "current_user_saved_tracks", return_value=mock_tracks_response)
    mocker.patch.object(Spotify, "playlist_items", side_effect=[mock_tracks_response, empty_all_user_playlists_response_sample])
    mocker.patch.object(Spotify, "current_user_playlists", return_value=all_user_playlists_response_sample)
    mocker.patch.object(Spotify, "me", return_value=mock_user_details_response)
    mocker.patch.object(Spotify, "user_playlist_create", return_value=create_user_playlist_response)
    mocker.patch.object(Spotify, "playlist_add_items", return_value=playlist_add_items_response)
    mocker.patch.object(database, "find_user",
        return_value={
            "user_id": "user_id",
            "user_attributes": {
                "trackers_enabled": True
            }
        }
    )
    mocker.patch.object(database, "insert_shuffle_event", return_value=None)
    mock_release = mocker.patch.object(database, "release_shuffle_lock", return_value=None)

    spotify_auth_with_user = {**spotify_auth_sample, "user_id": "user_id"}
    result = shuffle_playlist.apply(args=(spotify_auth_with_user, "playlist_id", "playlist_name"))

    assert result.result["status"] == "success"
    mock_release.assert_called_once()
    release_args = mock_release.call_args[0]
    assert release_args[0] == "user_id"
    assert release_args[1] == "[Shuffled] playlist_name"
    assert release_args[2] == result.id



############ create_playlist_from_liked_tracks ################


def test_create_playlist_from_liked_tracks_success(mocker, env_patch):
    # Prepare mocks
    mocker.patch("utils.util.update_task_progress", return_value=None)
    mocker.patch("utils.tracker_utils.update_user_trackers", return_value=None)
    mocker.patch("utils.tracker_utils.update_overall_trackers", return_value=None)
    mocker.patch.object(Spotify, "current_user_saved_tracks", side_effect=[mock_tracks_response, empty_all_user_playlists_response_sample])
    mocker.patch.object(Spotify, "playlist_items", side_effect=[mock_tracks_response, empty_all_user_playlists_response_sample])
    mocker.patch.object(Spotify, "current_user_playlists", return_value=all_user_playlists_response_sample)
    mocker.patch.object(Spotify, "me", return_value=mock_user_details_response)
    mocker.patch.object(Spotify, "user_playlist_create", return_value=create_user_playlist_response)
    mocker.patch.object(Spotify, "playlist_add_items", return_value=playlist_add_items_response)

    response = create_playlist_from_liked_tracks(spotify_auth_sample, "playlist_name")

    assert response["status"] == "success"
    assert response["playlist_uri"] == SPOTIFY_PLAYLIST_URL
    assert response["num_of_tracks"] == 2
    assert response["creation_time"] is not None


def test_screate_playlist_from_liked_tracks_tracks_empty_failure(mocker, env_patch):
    # Prepare mocks
    mocker.patch("utils.util.get_tracks_from_playlist", return_value=None)

    response = create_playlist_from_liked_tracks(spotify_auth_sample, "playlist_name")

    assert response["status"] == "error"
    assert response["error"] == "No tracks found for user's liked songs"


############ update_track_statistics ################


def test_update_track_statistics_success(mocker, env_patch):
    # Prepare mocks
    mocker.patch.object(database, "update_track_statistics",
        return_value=None
    )

    test_tracks = [
        {
            "track_id": "track_001",
            "track_name": "Test Track 1",
            "artists": [
                {"artist_id": "artist_001", "artist_name": "Artist One"}
            ],
            "is_local": False
        },
        {
            "track_id": "track_002",
            "track_name": "Test Track 2",
            "artists": [
                {"artist_id": "artist_002", "artist_name": "Artist Two"},
                {"artist_id": "artist_003", "artist_name": "Artist Three"}
            ],
            "is_local": False
        },
        {
            "track_id": "track_003",
            "track_name": "Local Track (Ignored)",
            "artists": [
                {"artist_id": "artist_004", "artist_name": "Artist Four"}
            ],
            "is_local": True  # This track should be filtered out
        }
    ]

    response = update_track_statistics("test_user", test_tracks)
    assert response == 2


def test_update_track_statistics_all_tracks_are_is_local_true_success(mocker, env_patch):
    # Prepare mocks
    mocker.patch.object(database, "update_track_statistics",
        return_value=None
    )

    # Filter out all tracks as all are is_local
    test_tracks = [
        {
            "track_id": "track_001",
            "track_name": "Test Track 1",
            "artists": [
                {"artist_id": "artist_001", "artist_name": "Artist One"}
            ],
            "is_local": True
        },
        {
            "track_id": "track_002",
            "track_name": "Test Track 2",
            "artists": [
                {"artist_id": "artist_002", "artist_name": "Artist Two"},
                {"artist_id": "artist_003", "artist_name": "Artist Three"}
            ],
            "is_local": True
        },
        {
            "track_id": "track_003",
            "track_name": "Local Track (Ignored)",
            "artists": [
                {"artist_id": "artist_004", "artist_name": "Artist Four"}
            ],
            "is_local": True  # This track should be filtered out
        }
    ]

    response = update_track_statistics("test_user", test_tracks)
    assert response == 0


def test_update_track_statistics_empty_tracks_success(mocker, env_patch):
    # Prepare mocks
    mocker.patch.object(database, "update_track_statistics",
        return_value=None
    )

    # Filter out all tracks as all are is_local
    test_tracks = []

    response = update_track_statistics("test_user", test_tracks)
    assert response == 0


############ shuffle lock renewal ################


def test_lock_is_renewed_until_the_shuffle_stops(mocker):
    stop_event = mocker.Mock()
    stop_event.wait.side_effect = [False, False, True]
    # A failed renewal must not end the renewals
    mock_renew = mocker.patch.object(database, "renew_shuffle_lock", side_effect=[Exception("mongo down"), True])

    renew_shuffle_lock_until_stopped(stop_event, "user_id", "lock_key", "task_id")

    assert mock_renew.call_count == 2
    mock_renew.assert_called_with("user_id", "lock_key", "task_id", SHUFFLE_LOCK_TTL_SECONDS)
    assert SHUFFLE_LOCK_RENEW_INTERVAL_SECONDS < SHUFFLE_LOCK_TTL_SECONDS


def test_lock_renewal_stops_when_lock_is_lost(mocker):
    stop_event = mocker.Mock()
    stop_event.wait.return_value = False
    mock_renew = mocker.patch.object(database, "renew_shuffle_lock", return_value=False)

    renew_shuffle_lock_until_stopped(stop_event, "user_id", "lock_key", "task_id")

    assert mock_renew.call_count == 1


def test_shuffle_playlist_renews_its_lock_while_running(mocker, env_patch):
    renewed = threading.Event()
    mocker.patch("tasks.playlist_tasks.SHUFFLE_LOCK_RENEW_INTERVAL_SECONDS", 0.01)
    mock_renew = mocker.patch.object(
        database, "renew_shuffle_lock", side_effect=lambda *args: renewed.set() or True)
    mocker.patch.object(database, "release_shuffle_lock", return_value=None)
    mocker.patch.object(database, "insert_shuffle_event", return_value=None)
    was_renewed = []

    def slow_read(*args, **kwargs):
        was_renewed.append(renewed.wait(5))
        return []

    mocker.patch("tasks.playlist_tasks.create_spotify_client")
    mocker.patch("utils.util.get_tracks_from_playlist", side_effect=slow_read)

    shuffle_playlist.push_request(id="task_id")
    try:
        with Flask("test").app_context():
            shuffle_playlist.run(
                {**spotify_auth_sample, "user_id": "user_id"}, LIKED_TRACKS_PLAYLIST_ID, "Liked Tracks")
    finally:
        shuffle_playlist.pop_request()

    assert was_renewed == [True]
    assert mock_renew.call_args[0][:3] == ("user_id", "[Shuffled] Liked Tracks", "task_id")
