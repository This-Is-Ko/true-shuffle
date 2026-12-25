 /**
 * Constants for shuffle functionality
 */

// Shuffle types supported by the backend. All shuffles reuse an existing
// shuffled playlist when one is present (previously the "Clutter free" mode).
export const SHUFFLE_TYPE = {
    REUSE_EXISTING_PLAYLIST: "REUSE_EXISTING_PLAYLIST"
};

// Maximum retry attempts for different shuffle states
export const MAX_RETRY_ATTEMPTS = {
    PROGRESS_STATE: 70,
    PENDING_STATE: 30,
    ERROR_STATE: 5,
    FALLBACK_STATE: 30
};

// Polling configuration
export const POLLING_CONFIG = {
    INITIAL_WAIT_TIME_MS: 1000,
    MAX_WAIT_TIME_MS: 20000,
    BACKOFF_INCREMENT_MS: 100
};

// Error messages
export const ERROR_MESSAGES = {
    AUTHENTICATION_FAILED: "Unable to authenticate your account, please logout and try again",
    CONNECTION_FAILED: "Unable to connect to Spotify, please try again later",
    SHUFFLE_STATE_FAILED: "Unable to get shuffle state. Please try again later",
    SHUFFLE_STATE_CHECK_FAILED: "Error while checking shuffle state. Please try again later",
    SHUFFLE_FAILED: "The shuffle could not be completed. Please try again later.",
    NO_TRACKS: "There are no songs to shuffle in this playlist. Add some songs and try again.",
    PLAYLIST_SIZE_LIMIT: "Spotify's 10,000-track playlist limit was reached before the shuffle could finish. Please try again."
};

