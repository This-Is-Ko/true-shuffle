
TRUESHUFFLE_SESSION_ID_KEY = "trueshuffle-sessionId"

# Session Database
SESSION_DB_USER_ID_KEY = "user_id"
SESSION_DB_ACCESS_TOKEN_KEY = "access_token"
SESSION_DB_REFRESH_TOKEN_KEY = "refresh_token"
SESSION_DB_EXPIRES_AT_KEY = "expires_at"
SESSION_DB_SCOPE_KEY = "scope"
SESSION_DB_SESSION_EXPIRY_KEY = "session_expiry"


# User
USER_ID_KEY = "user_id"
PLAYLIST_COUNT_KEY = "playlist_count"
TRACK_COUNT_KEY = "track_count"
LAST_UPDATED_KEY = "last_updated"
TRACKERS_ENABLED_KEY = "trackers_enabled"
OVERALL_COUNTER_KEY = "overall_counter"
IS_ADMIN_KEY = "is_admin"
CREATED_AT_KEY = "created_at"

# Shuffle locks
# Running shuffles keep renewing their lock, so this mainly limits how long a
# crashed worker can block a playlist.
SHUFFLE_LOCK_TTL_SECONDS = 15 * 60
SHUFFLE_LOCK_RENEW_INTERVAL_SECONDS = 5 * 60
# Stop renewing eventually so a hung shuffle cannot block a playlist forever
SHUFFLE_LOCK_MAX_RENEWALS = 12

# Shuffle events
SHUFFLE_EVENTS_PLAYLIST_ID_KEY = "playlist_id"
SHUFFLE_EVENTS_PLAYLIST_NAME_KEY = "playlist_name"
SHUFFLE_EVENTS_TRACKS_SHUFFLED_KEY = "tracks_shuffled"
SHUFFLE_EVENTS_SHUFFLED_AT_KEY = "shuffled_at"
SHUFFLE_EVENTS_DURATION_SECONDS_KEY = "duration_seconds"
SHUFFLE_EVENTS_CELERY_TASK_ID_KEY = "celery_task_id"
SHUFFLE_EVENTS_PLAYLIST_IMAGE_URL_KEY = "playlist_image_url"
SHUFFLE_EVENTS_STATUS_KEY = "status"
SHUFFLE_EVENTS_ERROR_MESSAGE_KEY = "error_message"

SHUFFLE_EVENTS_STATUS_SUCCESS = "success"
SHUFFLE_EVENTS_STATUS_FAILED = "failed"
