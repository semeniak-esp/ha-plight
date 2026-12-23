"""Constants for the P-Light integration."""

from datetime import timedelta

DOMAIN = "plight"

CONF_PIN = "pin"

MANUFACTURER = "Pinying (P-Light)"
MODEL = "PYLamp-4C"

UPDATE_INTERVAL = timedelta(seconds=60)
# After a user command, keep the BLE link this many seconds for follow-up commands.
# Status polls close a link they opened straight away, so the phone app can connect.
IDLE_DISCONNECT_SECONDS = 20
# Keep showing the last known state for this many failed polls in a row (e.g. the
# phone app holds the lamp's only connection) before marking entities unavailable.
POLL_FAILURES_BEFORE_UNAVAILABLE = 3
# Re-sync the lamp clock (used by its timer programs) at most this often.
# Hourly keeps drift small; a daylight-saving change triggers a sync at the next poll.
TIME_SYNC_INTERVAL = timedelta(hours=1)

# Select options: (option key, work mode, id)
MODE_MANUAL = "manual"
SCENE_OPTIONS = [f"scene_{i + 1}" for i in range(8)]
PROGRAM_OPTIONS = [
    "program_japanese",
    "program_dutch",
    "program_jungle",
    "program_diy_1",
    "program_diy_2",
    "program_diy_3",
]
MODE_OPTIONS = [MODE_MANUAL, *SCENE_OPTIONS, *PROGRAM_OPTIONS]
