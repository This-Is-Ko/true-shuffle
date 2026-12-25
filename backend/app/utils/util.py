import time
from datetime import datetime, timezone
from typing import Callable, List, Optional
from flask import current_app
import spotipy
from spotipy.exceptions import SpotifyException
from spotipy.oauth2 import SpotifyOauthError
from utils.logger_utils import logError, logInfo, logWarning, logOperationFailure

LIKED_TRACKS_PLAYLIST_ID = "likedTracks"
required_fields = ["uri", "name", "id"]
# Spotify's hard limit for playlist length is 10,000 tracks
PLAYLIST_MAX_TRACKS = 10000

# Waits of 1, 2, 4, 8 and 16 seconds, enough to ride out a short Spotify outage
SPOTIFY_MAX_ATTEMPTS = 6

# Only these HTTP errors are transient enough to be worth retrying. Anything
# else (e.g. a playlist that has reached Spotify's size limit) will fail again.
RETRYABLE_HTTP_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

# Token refresh errors (RFC 6749) that mean the login or app setup is invalid. Any
# other refresh error is an outage of Spotify's accounts service.
PERMANENT_OAUTH_ERRORS = frozenset({
    "invalid_request", "invalid_client", "invalid_grant", "unauthorized_client",
    "unsupported_grant_type", "invalid_scope", "access_denied"
})

PLAYLIST_SIZE_LIMIT_ERROR_CODE = "playlist_size_limit"
PLAYLIST_NOT_CLEARED_ERROR_CODE = "playlist_not_cleared"
NO_TRACKS_ERROR_CODE = "no_tracks"

CELERY_PROGRESS_STATE_CLEAN_UP_EXISTING_PLAYLIST_TEMPLATE = "Cleaning up existing tracks {}/{} ..."
CELERY_PROGRESS_STATE_CREATE_PLAYLIST_TEMPLATE = "Adding {}/{} tracks..."
CELERY_PROGRESS_STATE_CREATE_PLAYLIST_LAST_TEMPLATE = "Added {}/{} tracks"


def to_iso_utc(dt):
    """
    Convert a datetime to an ISO 8601 UTC string with a Z suffix.
    Accepts timezone-aware or naive datetimes (naive is treated as UTC).
    """
    if dt is None:
        return None
    if isinstance(dt, str):
        return dt
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def serialize_shuffle_events(events):
    """
    Serialize shuffle event documents so dates are ISO 8601 strings.
    """
    serialized = []
    for event in events:
        event_copy = dict(event)
        event_copy["shuffled_at"] = to_iso_utc(event_copy.get("shuffled_at"))
        serialized.append(event_copy)
    return serialized


def update_task_progress(task, state, meta, correlation_id=None):
    if (task is None):
        logError("Task is missing - Unable to update task state")
    else:
        # Ensure correlation_id is included in metadata
        if not isinstance(meta, dict):
            meta = {}
        if correlation_id:
            meta['correlation_id'] = correlation_id
        elif 'correlation_id' not in meta:
            # Try to get correlation_id from task request if available
            try:
                if hasattr(task, 'request') and task.request:
                    task_meta = task.request.get('meta', {})
                    if isinstance(task_meta, dict) and 'correlation_id' in task_meta:
                        meta['correlation_id'] = task_meta['correlation_id']
            except Exception:
                pass
        task.update_state(state=state, meta=meta)


def get_tracks_from_playlist(task, spotify: spotipy.Spotify, playlist_id: str, max_tracks: int = None) -> List[dict]:
    """
    Get tracks from a playlist based on playlist_id.
    Uses a separate Spotify call for retrieving Liked Tracks.
    If max_tracks is provided, stops retrieving once that many tracks have been collected.
    """
    offset = 0
    all_tracks = []
    skipped_tracks = 0

    while True:
        if playlist_id == LIKED_TRACKS_PLAYLIST_ID:
            tracks_response = call_with_retry(
                lambda: spotify.current_user_saved_tracks(limit=50, offset=offset), "get liked tracks")
        else:
            tracks_response = call_with_retry(
                lambda: spotify.playlist_items(playlist_id, limit=50, offset=offset), "get playlist tracks")

        if not tracks_response or "items" not in tracks_response or not tracks_response["items"]:
            break

        for track_entry in tracks_response["items"]:
            track = track_entry.get("track")

            if not track:
                skipped_tracks += 1
                continue

            # Extract track data
            if any(not track.get(field) for field in required_fields):
                skipped_tracks += 1
                continue

            # Extract artist data
            artists = track.get("artists", [])
            artist_list = [
                {"id": artist["id"], "name": artist["name"]}
                for artist in artists if "id" in artist and "name" in artist
            ]

            # is_local defaulting to False if missing
            is_local = track.get("is_local", False) or False

            # Append valid track
            all_tracks.append({
                "uri": track["uri"],
                "name": track["name"],
                "is_local": is_local,
                "id": track["id"],
                "artists": artist_list
            })

        offset += len(tracks_response["items"])

        update_task_progress(task=task, state='PROGRESS', meta={'progress': {
            'state': f"Retrieved {len(all_tracks)} tracks so far..."
        }})

        if max_tracks is not None and len(all_tracks) >= max_tracks:
            break

    if skipped_tracks:
        logInfo(f"Skipped {skipped_tracks} unavailable or local item(s) in playlist {playlist_id}")

    return all_tracks


def get_all_tracks_with_data_from_playlist(task, spotify: spotipy.Spotify, playlist_id: str):
    """
    Get tracks from playlist based on playlist_id
    Use separate spotify call for retrieving Liked Tracks
    """
    offset = 0
    all_tracks = []
    while True:
        if playlist_id == LIKED_TRACKS_PLAYLIST_ID:
            tracks_response = spotify.current_user_saved_tracks(limit=50, offset=offset)
        else:
            tracks_response = spotify.playlist_items(playlist_id, limit=50, offset=offset)
        if "items" in tracks_response:
            if len(tracks_response["items"]) == 0:
                break
            for track in tracks_response["items"]:
                all_tracks.append(track)
        offset += len(tracks_response["items"])
        update_task_progress(task, state='PROGRESS', meta={'progress': {
                             'state': "Retrieved " + str(len(all_tracks)) + " tracks so far..."}})
        if offset >= tracks_response["total"]:
            break
    return all_tracks


def get_liked_tracks_count(spotify: spotipy.Spotify):
    """
    Get number of songs in user library
    If error, return False
    """
    liked_tracks_response = spotify.current_user_saved_tracks()
    # get_liked_tracks_log = "Liked tracks response: {response}"
    # current_app.logger.debug(
    #     get_liked_tracks_log.format(response=liked_tracks_response))
    if "total" in liked_tracks_response:
        return liked_tracks_response["total"]
    return None


def get_all_track_audio_features(task, spotify: spotipy.Spotify, tracks: list):
    """
    Get audio features for all tracks
    If error, return False
    """
    update_task_progress(task, state='PROGRESS', meta={'progress': {'state': "Getting audio features for each track"}})
    tracks_left = len(tracks)
    index = 0
    all_track_features = []
    while tracks_left > 0:
        # Max 100 tracks at once
        if tracks_left < 100:
            tracks_to_analyse = tracks[index: index + tracks_left]
            tracks_left -= tracks_left
            index += tracks_left
        else:
            tracks_to_analyse = tracks[index: index + 100]
            tracks_left -= 100
            index += 100
        response = spotify.audio_features(tracks_to_analyse)
        all_track_features += response
        update_task_progress(
            task, state='PROGRESS', meta={
                'progress': {
                    'state': "Retrieved audio features for " + str(index) + " tracks so far..."}})
    return all_track_features


def calcFromMillis(milliseconds):
    seconds = (milliseconds / 1000) % 60
    seconds = int(seconds)
    minutes = (milliseconds / (1000 * 60)) % 60
    minutes = int(minutes)
    hours = (milliseconds / (1000 * 60 * 60)) % 24
    hours = int(hours)
    days = (milliseconds / (1000 * 60 * 60 * 24)) % 365
    days = int(days)
    return seconds, minutes, hours, days


def create_new_playlist_with_tracks(
        task,
        spotify: spotipy.Spotify,
        new_playlist_name: str,
        public_status: bool,
        playlist_description: str,
        tracks_to_add: List[str]):
    operation = "create_new_playlist"
    context: dict = {"playlist_name": new_playlist_name}
    try:
        if tracks_to_add is None:
            operation = "validate_tracks"
            raise Exception("No tracks to add")

        # Remove any invalid uris which have a whitespace
        tracks_to_add = validate_tracks(tracks_to_add)
        if not tracks_to_add:
            operation = "validate_tracks"
            raise Exception("No tracks to add")
        
        
        # Limit the number of tracks to Spotify's max
        playlist_trimmed = False
        if len(tracks_to_add) > PLAYLIST_MAX_TRACKS:
            tracks_to_add = tracks_to_add[:PLAYLIST_MAX_TRACKS]
            playlist_trimmed = True

        context["track_count"] = len(tracks_to_add)
        context["playlist_trimmed"] = playlist_trimmed

        # Create new playlist
        operation = "get_spotify_user"
        user_id = call_with_retry(spotify.me, "get Spotify user")["id"]
        context["user_id"] = user_id
        operation = "create_playlist"
        # A timed out create may have succeeded, so don't retry network failures
        new_playlist = call_with_retry(
            lambda: spotify.user_playlist_create(
                user=user_id,
                name=new_playlist_name,
                public=public_status,
                description=playlist_description),
            "create playlist",
            should_retry=lambda e: not isinstance(e, OSError) and is_retryable_error(e))
        new_playlist_id = new_playlist["id"]
        if new_playlist_id is None:
            operation = "create_playlist_missing_id"
            raise Exception("Created playlist id is missing")
        logInfo(
            "User: {user_id} -- Initialised playlist: {playlist_id}".format(
                user_id=user_id,
                playlist_id=new_playlist_id
            )
        )

        # Return playlist uri early to allow user to start listening while rest of tracks are being added
        playlist_uri = new_playlist["external_urls"]["spotify"]

        return add_all_tracks_to_playlist(task, spotify, tracks_to_add, user_id, playlist_uri, new_playlist_id, playlist_trimmed)
    except Exception as e:
        logOperationFailure(operation, e, **context)
        return {
            "status": "error",
            "error": "Unable to create new playlist / add tracks to playlist: " + str(e)
        }


def reuse_existing_playlist_with_updated_tracks(
        task,
        spotify: spotipy.Spotify,
        shuffled_playlist_id: str,
        shuffled_playlist_uri: str,
        tracks_to_add: List[str]):
    operation = "reuse_existing_playlist"
    context: dict = {
        "playlist_id": shuffled_playlist_id,
        "playlist_uri": shuffled_playlist_uri,
    }
    try:
        if tracks_to_add is None:
            operation = "validate_tracks"
            raise Exception("No tracks to add")

        # Remove any invalid uris which have a whitespace
        tracks_to_add = validate_tracks(tracks_to_add)
        if not tracks_to_add:
            operation = "validate_tracks"
            raise Exception("No tracks to add")
        
        # Limit the number of tracks to Spotify's max
        playlist_trimmed = False
        if len(tracks_to_add) > PLAYLIST_MAX_TRACKS:
            tracks_to_add = tracks_to_add[:PLAYLIST_MAX_TRACKS]
            playlist_trimmed = True

        context["track_count"] = len(tracks_to_add)
        context["playlist_trimmed"] = playlist_trimmed

        operation = "get_spotify_user"
        user_id = call_with_retry(spotify.me, "get Spotify user")["id"]
        context["user_id"] = user_id
        logInfo(
            "User: {user_id} -- Reusing playlist: {playlist_id}".format(
                user_id=user_id,
                playlist_id=shuffled_playlist_id
            )
        )

        # Retrieve all items in the existing playlist
        operation = "get_existing_tracks"
        all_tracks = get_tracks_from_playlist(task, spotify, shuffled_playlist_id)
        existing_track_uris = [track["uri"] for track in all_tracks if "uri" in track]

        # Remove all tracks from existing playlist
        if existing_track_uris:
            logInfo(
                "User: {user_id} -- Cleaning up playlist: {playlist_id}".format(
                    user_id=user_id,
                    playlist_id=shuffled_playlist_id
                )
            )
            total_batches = (len(existing_track_uris) + 99) // 100
            for i in range(0, len(existing_track_uris), 100):
                batch = existing_track_uris[i:i + 100]
                try:
                    call_with_retry(
                        lambda: spotify.playlist_remove_all_occurrences_of_items(shuffled_playlist_id, batch),
                        f"remove {len(batch)} tracks from playlist {shuffled_playlist_id}",
                        should_retry=is_retryable_playlist_write_error)
                except Exception as e:
                    logOperationFailure(
                        "clear_existing_playlist",
                        e,
                        **context,
                        batch_index=i // 100,
                        batch_size=len(batch),
                        total_batches=total_batches,
                        existing_track_count=len(existing_track_uris),
                    )
                    return {
                        "status": "error",
                        "error": "Unable to clear existing playlist before adding new tracks: " + str(e),
                        "error_code": PLAYLIST_NOT_CLEARED_ERROR_CODE
                    }
                # Don't provide playlist uri in progress update until tracks are completely removed
                update_task_progress(
                    task,
                    state="PROGRESS",
                    meta={
                        "progress": {
                            "state": CELERY_PROGRESS_STATE_CLEAN_UP_EXISTING_PLAYLIST_TEMPLATE.format(i, len(existing_track_uris)),
                        }
                    }
                )

        # Items we cannot clear (e.g. local files or unavailable tracks, which are
        # skipped when fetching tracks) still take up capacity, so check what is
        # left before adding to avoid tripping Spotify's playlist limit.
        operation = "check_playlist_capacity"
        remaining_capacity = PLAYLIST_MAX_TRACKS
        playlist_total = None
        try:
            playlist_total = call_with_retry(
                lambda: get_playlist_total(spotify, shuffled_playlist_id), "get playlist length")
            remaining_capacity = PLAYLIST_MAX_TRACKS - playlist_total
            if playlist_total > 0:
                logWarning(
                    f"User: {user_id} -- {playlist_total} item(s) remain in playlist: {shuffled_playlist_id}"
                )
        except Exception as e:
            logWarning(
                f"User: {user_id} -- Unable to check capacity of playlist {shuffled_playlist_id}: {str(e)}"
            )

        if remaining_capacity <= 0:
            return {
                "status": "error",
                "error": "Unable to clear existing playlist before adding new tracks",
                "error_code": PLAYLIST_NOT_CLEARED_ERROR_CODE
            }
        if len(tracks_to_add) > remaining_capacity:
            tracks_to_add = tracks_to_add[:remaining_capacity]
            playlist_trimmed = True
            context["track_count"] = len(tracks_to_add)
            context["playlist_trimmed"] = playlist_trimmed

        operation = "add_tracks"
        return add_all_tracks_to_playlist(
            task, spotify, tracks_to_add, user_id, shuffled_playlist_uri, shuffled_playlist_id, playlist_trimmed,
            existing_total=playlist_total)
    except Exception as e:
        logOperationFailure(operation, e, **context)
        return {
            "status": "error",
            "error": "Unable to reuse existing playlist / add tracks to playlist: " + str(e)
        }


def validate_tracks(track_list: List[str]) -> List[str]:
    valid_tracks = []
    invalid_tracks = []
    for track in track_list:
        if track.startswith("spotify:track:") and " " not in track[14:]:
            valid_tracks.append(track)
        else:
            invalid_tracks.append(track)
    if invalid_tracks:
        logWarning("Tracks without the correct uri format were removed")
        logWarning(str(invalid_tracks))
    return valid_tracks


def is_retryable_error(e: Exception) -> bool:
    """
    Transient Spotify errors (rate limits and server errors), failed token refreshes
    and network failures (timeouts, connection resets) are worth retrying. Other
    errors, including a playlist that has reached its size limit, are not.
    """
    if isinstance(e, SpotifyException):
        return e.http_status in RETRYABLE_HTTP_STATUS_CODES
    if isinstance(e, SpotifyOauthError):
        # spotipy refreshes expired tokens inside API calls and drops the HTTP status
        return e.error not in PERMANENT_OAUTH_ERRORS
    # requests' exceptions are all OSErrors
    return isinstance(e, OSError)


def is_retryable_playlist_write_error(e: Exception) -> bool:
    """
    Spotify intermittently returns 404 when writing to a playlist that exists.
    Only use this for playlists we have just created or listed.
    """
    return is_retryable_error(e) or (isinstance(e, SpotifyException) and e.http_status == 404)


def call_with_retry(
        func: Callable,
        description: str,
        should_retry: Callable[[Exception], bool] = is_retryable_error,
        max_attempts: int = SPOTIFY_MAX_ATTEMPTS):
    """
    Call Spotify, retrying transient failures with exponential backoff.
    Respects the Retry-After header for rate limited responses.
    """
    for attempt in range(max_attempts):
        try:
            return func()
        except Exception as e:
            if attempt == max_attempts - 1 or not should_retry(e):
                raise
            wait_seconds = 2 ** attempt
            retry_after = e.headers.get("Retry-After") if isinstance(e, SpotifyException) and e.headers else None
            if retry_after:
                try:
                    wait_seconds = float(retry_after)
                except (TypeError, ValueError):
                    pass
            logWarning(
                f"Failed to {description} (attempt {attempt + 1}/{max_attempts}): "
                f"{str(e)}. Retrying in {wait_seconds}s..."
            )
            time.sleep(wait_seconds)


def is_playlist_size_limit_error(e: Exception) -> bool:
    return (
        isinstance(e, SpotifyException)
        and e.http_status == 400
        and "playlist size limit" in str(e).lower()
    )


def get_playlist_total(spotify: spotipy.Spotify, playlist_id: str) -> int:
    return spotify.playlist_items(playlist_id, fields="total", limit=1)["total"]


def add_tracks_with_retry(
        spotify: spotipy.Spotify,
        playlist_id: str,
        tracks: List[str],
        expected_total: Optional[int] = None,
        max_attempts: int = SPOTIFY_MAX_ATTEMPTS,
        on_resend: Optional[Callable[[], None]] = None):
    """
    Add tracks to a playlist, retrying transient failures.

    A failed request may still have been applied (e.g. it timed out), so before
    sending the tracks again check whether the playlist has already reached
    expected_total, its length once these tracks are added. Without an
    expected_total the check is skipped.

    on_resend is called whenever the tracks are sent again. The earlier request may
    still be applied late, so the playlist's length can no longer be assumed.
    """
    already_sent = False

    def add_tracks():
        nonlocal already_sent
        if already_sent and expected_total is not None:
            if get_playlist_total(spotify, playlist_id) >= expected_total:
                logInfo(f"Tracks were already added to playlist {playlist_id}, not sending them again")
                return {"snapshot_id": None}
        if already_sent and on_resend is not None:
            on_resend()
        already_sent = True
        return spotify.playlist_add_items(playlist_id, tracks)

    return call_with_retry(
        add_tracks,
        f"add {len(tracks)} tracks to playlist {playlist_id}",
        should_retry=is_retryable_playlist_write_error,
        max_attempts=max_attempts)


def add_all_tracks_to_playlist(
        task,
        spotify: spotipy.Spotify,
        tracks_to_add: List[str],
        user_id: str,
        playlist_uri: str,
        new_playlist_id: str,
        playlist_trimmed: bool,
        existing_total: Optional[int] = 0):
    playlist_total = existing_total
    length_uncertain = False

    def mark_length_uncertain():
        nonlocal length_uncertain
        length_uncertain = True

    # Add 100 tracks per call
    calls_required = (len(tracks_to_add) + 99) // 100
    for i in range(calls_required):
        batch = tracks_to_add[i * 100: i * 100 + 100]
        if not batch:
            continue

        if length_uncertain:
            # An earlier batch was sent more than once and may have been added twice.
            # Read the real length, or this batch could be mistaken for already added.
            try:
                playlist_total = call_with_retry(
                    lambda: get_playlist_total(spotify, new_playlist_id),
                    "get playlist length",
                    should_retry=is_retryable_playlist_write_error)
            except Exception as e:
                logWarning(f"Unable to check length of playlist {new_playlist_id}: {str(e)}")
                playlist_total = None

        expected_total = None if playlist_total is None else playlist_total + len(batch)
        try:
            add_items_response = add_tracks_with_retry(
                spotify, new_playlist_id, batch, expected_total=expected_total,
                on_resend=mark_length_uncertain)
        except Exception as e:
            logOperationFailure(
                "add_tracks_batch",
                e,
                user_id=user_id,
                playlist_id=new_playlist_id,
                playlist_uri=playlist_uri,
                batch_index=i,
                batch_size=len(batch),
                total_tracks=len(tracks_to_add),
                calls_required=calls_required,
            )
            return {
                "status": "error",
                "error": "Unable to add tracks to playlist " + new_playlist_id + ": " + str(e),
                "error_code": PLAYLIST_SIZE_LIMIT_ERROR_CODE if is_playlist_size_limit_error(e) else None
            }
        if "snapshot_id" not in add_items_response:
            logOperationFailure(
                "add_tracks_missing_snapshot_id",
                user_id=user_id,
                playlist_id=new_playlist_id,
                playlist_uri=playlist_uri,
                batch_index=i,
                batch_size=len(batch),
                total_tracks=len(tracks_to_add),
                add_items_response=add_items_response,
            )
            return {
                "status": "error",
                "error": "Unable to add tracks to playlist " + new_playlist_id
            }
        playlist_total = expected_total

        if i == calls_required - 1:
            update_task_progress(
                task,
                state="PROGRESS",
                meta={
                    "progress": {
                        "state": CELERY_PROGRESS_STATE_CREATE_PLAYLIST_TEMPLATE.format(
                            i * 100 + len(batch),
                            len(tracks_to_add)
                        ),
                        "playlist_uri": playlist_uri
                    }
                }
            )
        else:
            update_task_progress(
                task,
                state="PROGRESS",
                meta={
                    "progress": {
                        "state": CELERY_PROGRESS_STATE_CREATE_PLAYLIST_LAST_TEMPLATE.format(
                            i * 100 + len(batch),
                            len(tracks_to_add)
                        ),
                        "playlist_uri": playlist_uri
                    }
                }
            )

    create_playlist_with_tracks_success_log = (
        "User: {user_id}"
        + "-- Created playlist: {playlist_id}"
        + "-- Length: {length:d}"
    )
    logInfo(
        create_playlist_with_tracks_success_log.format(
            user_id=user_id,
            playlist_id=new_playlist_id,
            length=len(tracks_to_add)))

    return {
        "status": "success",
        "playlist_uri": playlist_uri,
        "num_of_tracks": len(tracks_to_add),
        "creation_time": datetime.now(),
        "playlist_trimmed": playlist_trimmed
    }
