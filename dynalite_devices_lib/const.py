"""Constants for the Dynalite component."""

import logging

LOGGER = logging.getLogger(__package__)
DOMAIN = "dynalite-devices"
DATA_CONFIGS = "dynalite_configs"

CONF_ACT_LEVEL = "actual_level"
CONF_ACTION = "action"
CONF_ACTION_CMD = "cmd"
CONF_ACTION_REPORT = "report"
CONF_ACTION_STOP = "stop"
CONF_ACTION_PRESET = "preset"
CONF_ACTIVE = "active"
ACTIVE_INIT = "init"
ACTIVE_OFF = "off"
ACTIVE_ON = "on"
ALL_AREAS = 0  # a preset sent to area 0 reaches every area
CONF_AREA = "area"
CONF_AREA_OVERRIDE = "areaoverride"
CONF_AUTO_DISCOVER = "autodiscover"
CONF_BASE_LINK_AREA = "base_link_area"
CONF_BOX = "box"
CONF_CHANNEL = "channel"
CONF_CHANNEL_COVER = "channelcover"
CONF_CHANNEL_TYPE = "type"
CONF_CLOSE_PRESET = "close"
CONF_DEFAULT = "default"
CONF_DEVICE_CLASS = "class"
CONF_DEFAULT_PRESET_LEVELS = "default_preset_levels"
CONF_DEVICE_CODE = "device_code"
CONF_DURATION = "duration"
CONF_FADE = "fade"
CONF_HANDLE_AREA_ZERO = "handle_area_zero"
CONF_LEARN_PRESET_LEVELS = "learn_preset_levels"
CONF_HIDDEN_ENTITY = "hidden"
CONF_HOST = "host"
CONF_LEVEL = "level"
CONF_NAME = "name"
CONF_NO_DEFAULT = "nodefault"
CONF_NONE = "none"
CONF_OPEN_PRESET = "open"
CONF_PANEL = "panel"
CONF_POLL_TIMER = "polltimer"
CONF_PORT = "port"
CONF_PREFERENCE = "preference"
CONF_PRESET = "preset"
CONF_PRESET_LEVELS = "preset_levels"
CONF_QUERY_CHANNEL = "query_channel"
CONF_QUERY_LOWEST = "query_lowest"  # internal: no query channel was set
CONF_REPORT_CHANNEL = "report_channel"
CONF_ROOM = "room"
CONF_ROOM_OFF = "room_off"
CONF_ROOM_ON = "room_on"
CONF_SETPOINT = "setpoint"
CONF_SETPOINT_JOIN = "setpoint_join"
CONF_SOURCE_AREA = "source_area"
CONF_STATE_TYPE = "state_type"
CONF_STATE_VALUE = "state_value"
CONF_STOP_PRESET = "stop"
CONF_TEMPERATURE = "temperature"
CONF_TEMPLATE = "template"
CONF_TILT_TIME = "tilt"
CONF_TIME_COVER = "timecover"
CONF_TRGT_LEVEL = "target_level"
CONF_TRIGGER = "trigger"
CONF_VALUE = "value"

ATTR_BRIGHTNESS = "brightness"
ATTR_POSITION = "position"
ATTR_TILT_POSITION = "tilt_position"

DEFAULT_CHANNEL_TYPE = "light"
# Factory preset levels are wrong on sites with their own programming, so opt-in
DEFAULT_DEFAULT_PRESET_LEVELS = False
# Asking the channels for their preset levels adds bus traffic, so it is opt-in
DEFAULT_LEARN_PRESET_LEVELS = False
DEFAULT_COVER_CLASS = "shutter"
DEFAULT_NAME = "dynalite"
DEFAULT_PANEL_DEVICE_CODE = 0xFD  # Antumbra panels (DACM)
DEFAULT_PANEL_STATE_TYPE = 0x12  # physical state type of the panel temperature
DEFAULT_PORT = 12345
DEFAULT_QUERY_CHANNEL = 1
DEFAULT_SETPOINT_JOIN = 0xFF  # the join of every other packet the library sends
DEFAULT_TEMPLATES: dict[str, dict[str, str | int]] = {
    CONF_ROOM: {CONF_ROOM_ON: "1", CONF_ROOM_OFF: "4"},
    CONF_TRIGGER: {CONF_TRIGGER: "1"},
    CONF_HIDDEN_ENTITY: {},
    CONF_TIME_COVER: {
        CONF_CHANNEL_COVER: "0",
        CONF_DEVICE_CLASS: DEFAULT_COVER_CLASS,
        CONF_OPEN_PRESET: "1",
        CONF_CLOSE_PRESET: "2",
        CONF_STOP_PRESET: "4",
        CONF_DURATION: 60,
        CONF_TILT_TIME: 0,
    },
}
# The level of every channel in presets 1-8 of a load controller from the factory
FACTORY_PRESET_LEVELS = {1: 1.0, 2: 0.7, 3: 0.4, 4: 0.0, 5: 0.8, 6: 0.6, 7: 0.5, 8: 0.2}

DEFAULT_PRESETS = {
    "1": {CONF_NAME: "On", CONF_LEVEL: 1.0},
    "4": {CONF_NAME: "Off", CONF_LEVEL: 0.0},
}

EVENT_CHANNEL = "CHANNEL"
EVENT_CONNECTED = "CONNECTED"
EVENT_DISCONNECTED = "DISCONNECTED"
EVENT_PRESET = "PRESET"
EVENT_PACKET = "PACKET"
EVENT_PHYSICAL_STATE = "PHYSICAL_STATE"
EVENT_PRESET_LEVEL = "PRESET_LEVEL"
EVENT_USER_PREFERENCE = "USER_PREFERENCE"

# The user preference of an area that holds its temperature setpoint
USER_PREFERENCE_SETPOINT = 0x0D

NOTIFICATION_PACKET = "PACKET"
NOTIFICATION_PRESET = "PRESET"

CONNECTION_RETRY_DELAY = 1  # seconds to reconnect
CONNECTION_TIMEOUT = 10  # seconds to wait for the gateway to accept
KEEPALIVE_IDLE = 30  # seconds of silence before TCP keepalive probes start
KEEPALIVE_INTERVAL = 10  # seconds between keepalive probes
KEEPALIVE_COUNT = 3  # unanswered probes before the connection is dropped
UNACKED_TIMEOUT = 60  # seconds sent data may go unacknowledged before that
QUEUED_PACKET_TIMEOUT = 10  # seconds a queued packet may wait out a disconnect
DYNET2_MAX_LENGTH = 128  # bytes, the longest frame devices say they send
DYNET2_FRAME_TIMEOUT = 0.5  # seconds to wait for the rest of a DyNet 2 frame
# Seconds after a query is sent that its answer may arrive. If the network stalls,
# that can be until the connection counts as lost.
REPORT_TIMEOUT = UNACKED_TIMEOUT + 10
MESSAGE_DELAY = 0.2  # seconds between sending

# Panel temperature polling: one request at a time, round-robin over the panels
TEMPERATURE_POLL_PERIOD = 60  # seconds - each panel is asked at most this often
TEMPERATURE_MIN_REQUEST_GAP = 3  # seconds - between any two temperature requests
TEMPERATURE_MAX_MISSES = 3  # unanswered requests in a row before unavailable
