"""The configuration of a Dynet network."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from .const import (
    ACTIVE_INIT,
    ACTIVE_OFF,
    ACTIVE_ON,
    DEFAULT_DEFAULT_PRESET_LEVELS,
    DEFAULT_LEARN_PRESET_LEVELS,
    DEFAULT_PANEL_STATE_TYPE,
    DEFAULT_SETPOINT_JOIN,
)

# What fits in a packet that recalls a preset
MAX_PRESET = 2048  # 256 banks of 8


class StateQueries(StrEnum):
    """When to ask the bus for presets and levels."""

    # Never, so only follow what happens on the bus
    OFF = ACTIVE_OFF
    # When something is new, and after a reconnect
    INIT = ACTIVE_INIT
    # Also for the levels of an area's channels, whenever it recalls a preset
    ON = ACTIVE_ON


@dataclass(frozen=True, kw_only=True)
class PresetConfig:
    """The settings of a preset."""

    # "Preset 1" and so on if None
    name: str | None = None
    # In seconds, or None for the fade of the area
    fade: float | None = None


@dataclass(frozen=True, kw_only=True)
class ChannelConfig:
    """The settings of a channel."""

    # "Channel 1" and so on if None
    name: str | None = None
    # In seconds, or None for the fade of the area
    fade: float | None = None
    # The base link area set for the channel in its load controller, if any. A
    # preset sent to it reaches the channel as if it were sent to its own area.
    base_link_area: int | None = None
    # The level, from 0.0 to 1.0, that the load controller stores for the channel
    # in each preset. A selected preset that reaches the channel sets it to that.
    preset_levels: Mapping[int, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Check the base link area and the preset levels.

        Area 0 is all areas, so it can't be a base link area.
        """
        if self.base_link_area is not None and not 1 <= self.base_link_area <= 255:
            raise ValueError(f"A base link area is 1-255, got {self.base_link_area}")
        for preset, level in self.preset_levels.items():
            if not 1 <= preset <= MAX_PRESET:
                raise ValueError(f"A preset is 1-{MAX_PRESET}, got {preset}")
            if not 0 <= level <= 1:
                raise ValueError(f"A preset level is 0.0-1.0, got {level}")


@dataclass(frozen=True, kw_only=True)
class TimedCoverConfig:
    """The settings of a cover that is moved by presets of its area."""

    open_preset: int = 1
    close_preset: int = 2
    stop_preset: int = 4
    # The channel that reports the movement, if there is one
    channel: int | None = None
    # Seconds to open or close completely
    duration: float = 60
    # Seconds to tilt completely, or 0 without tilt
    tilt_duration: float = 0
    # The base link area of the cover's channels in their load controller, if
    # any. A preset sent to it moves the cover as one sent to its own area.
    base_link_area: int | None = None

    def __post_init__(self) -> None:
        """Check the durations and the base link area."""
        if self.duration <= 0 or self.tilt_duration < 0:
            raise ValueError("A cover needs time to move")
        if self.base_link_area is not None and not 1 <= self.base_link_area <= 255:
            raise ValueError(f"A base link area is 1-255, got {self.base_link_area}")


@dataclass(frozen=True, kw_only=True)
class AreaConfig:
    """The settings of an area. Only the presets and channels in here are added."""

    # "Area 1" and so on if None
    name: str | None = None
    # In seconds, or None for the fade of the network
    fade: float | None = None
    presets: Mapping[int, PresetConfig] = field(default_factory=dict)
    channels: Mapping[int, ChannelConfig] = field(default_factory=dict)
    cover: TimedCoverConfig | None = None
    # The channel in the packet that asks for the current preset. Only a device
    # with that channel in the area answers, so None asks the lowest channel of
    # the area, or channel 1 if it has none.
    query_channel: int | None = None
    # Whether the area has a temperature setpoint, user preference 0x0D. It is
    # followed on the bus and can be set, but never asked for.
    setpoint: bool = False
    # The join byte of the packets that set the setpoint
    setpoint_join: int = DEFAULT_SETPOINT_JOIN

    def __post_init__(self) -> None:
        """Check the join."""
        if not 0 <= self.setpoint_join <= 255:
            raise ValueError(f"A join is 0-255, not {self.setpoint_join}")


@dataclass(frozen=True, kw_only=True)
class PanelConfig:
    """The settings of a panel that is asked for its temperature."""

    # "Panel 1" and so on if None
    name: str | None = None
    # The physical state type that has the temperature
    state_type: int = DEFAULT_PANEL_STATE_TYPE


@dataclass(frozen=True, kw_only=True)
class NetworkConfig:
    """The settings of a network, apart from how to connect to it."""

    areas: Mapping[int, AreaConfig] = field(default_factory=dict)
    # By device code and box
    panels: Mapping[tuple[int, int], PanelConfig] = field(default_factory=dict)
    # In seconds, for areas without their own
    fade: float = 0
    state_queries: StateQueries = StateQueries.INIT
    # Whether to add the areas, presets and channels that are seen on the bus
    discover: bool = False
    # Seconds between updates of the position of a moving cover
    cover_interval: float = 1.0
    # Whether a preset selected in area 0 (all areas) is also one of every area
    handle_area_zero: bool = True
    # Whether a channel without its own level in presets 1-8 takes the factory one.
    # Off by default, as a site with its own programming has other levels.
    default_preset_levels: bool = DEFAULT_DEFAULT_PRESET_LEVELS
    # Whether to ask each light and switch channel once for its preset levels.
    # Off by default, as that adds bus traffic.
    learn_preset_levels: bool = DEFAULT_LEARN_PRESET_LEVELS
