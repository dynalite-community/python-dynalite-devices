"""The configuration of a Dynet network."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from .const import (
    ACTIVE_INIT,
    ACTIVE_OFF,
    ACTIVE_ON,
    DEFAULT_PANEL_STATE_TYPE,
)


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

    def __post_init__(self) -> None:
        """Check the base link area. Area 0 is all areas, so it can't be one."""
        if self.base_link_area is not None and not 1 <= self.base_link_area <= 255:
            raise ValueError(f"A base link area is 1-255, got {self.base_link_area}")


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

    def __post_init__(self) -> None:
        """Check the durations."""
        if self.duration <= 0 or self.tilt_duration < 0:
            raise ValueError("A cover needs time to move")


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
