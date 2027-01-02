"""Configure the areas, presets, and channels."""

from collections.abc import Collection
from typing import Any

from .const import (
    ACTIVE_INIT,
    ACTIVE_OFF,
    ACTIVE_ON,
    CONF_ACTIVE,
    CONF_AREA,
    CONF_AREA_OVERRIDE,
    CONF_AUTO_DISCOVER,
    CONF_BASE_LINK_AREA,
    CONF_CHANNEL,
    CONF_CHANNEL_COVER,
    CONF_CHANNEL_TYPE,
    CONF_CLOSE_PRESET,
    CONF_DEFAULT,
    CONF_DEFAULT_PRESET_LEVELS,
    CONF_DEVICE_CLASS,
    CONF_DEVICE_CODE,
    CONF_DURATION,
    CONF_FADE,
    CONF_HANDLE_AREA_ZERO,
    CONF_HIDDEN_ENTITY,
    CONF_HOST,
    CONF_LEARN_PRESET_LEVELS,
    CONF_LEVEL,
    CONF_NAME,
    CONF_NO_DEFAULT,
    CONF_OPEN_PRESET,
    CONF_PANEL,
    CONF_POLL_TIMER,
    CONF_PORT,
    CONF_PRESET,
    CONF_PRESET_LEVELS,
    CONF_QUERY_CHANNEL,
    CONF_QUERY_LOWEST,
    CONF_ROOM,
    CONF_ROOM_OFF,
    CONF_ROOM_ON,
    CONF_SETPOINT,
    CONF_SETPOINT_JOIN,
    CONF_STATE_TYPE,
    CONF_STOP_PRESET,
    CONF_TEMPERATURE,
    CONF_TEMPLATE,
    CONF_TILT_TIME,
    CONF_TIME_COVER,
    CONF_TRIGGER,
    DEFAULT_CHANNEL_TYPE,
    DEFAULT_DEFAULT_PRESET_LEVELS,
    DEFAULT_LEARN_PRESET_LEVELS,
    DEFAULT_NAME,
    DEFAULT_PANEL_DEVICE_CODE,
    DEFAULT_PANEL_STATE_TYPE,
    DEFAULT_PORT,
    DEFAULT_PRESETS,
    DEFAULT_QUERY_CHANNEL,
    DEFAULT_SETPOINT_JOIN,
    DEFAULT_TEMPLATES,
)
from .network_config import MAX_PRESET, AreaConfig, NetworkConfig


def _without_none(settings: dict[str, Any]) -> dict[str, Any]:
    """Return the settings that have a value, so that the others get a default."""
    return {conf: value for conf, value in settings.items() if value is not None}


PRESET_CONFS = {
    CONF_ROOM: [CONF_ROOM_ON, CONF_ROOM_OFF],
    CONF_TRIGGER: [CONF_TRIGGER],
    CONF_TIME_COVER: [CONF_OPEN_PRESET, CONF_CLOSE_PRESET, CONF_STOP_PRESET],
}

TIME_COVER_VALUE_CONFS = [CONF_DEVICE_CLASS, CONF_DURATION, CONF_TILT_TIME]


class DynaliteConfig:
    """Configure the Dynalite bridge."""

    def __init__(self, config: dict[str, Any]) -> None:
        """Configure the Dynalite bridge."""
        # insert the global values
        self.host = config.get(CONF_HOST, "localhost")  # Default value for testing
        self.port = config.get(CONF_PORT, DEFAULT_PORT)
        self.name = config.get(CONF_NAME, f"{DEFAULT_NAME}-{self.host}")
        self.auto_discover = config.get(CONF_AUTO_DISCOVER, False)
        temp_active = config.get(CONF_ACTIVE, ACTIVE_INIT)
        if temp_active is True:
            self.active = ACTIVE_ON
        elif temp_active is False:
            self.active = ACTIVE_OFF
        else:
            self.active = temp_active
        self.poll_timer = config.get(CONF_POLL_TIMER, 1.0)
        self.handle_area_zero = config.get(CONF_HANDLE_AREA_ZERO, True)
        if not isinstance(self.handle_area_zero, bool):
            raise ValueError(
                f"{CONF_HANDLE_AREA_ZERO} must be true or false,"
                f" got {self.handle_area_zero}"
            )
        self.default_preset_levels = config.get(
            CONF_DEFAULT_PRESET_LEVELS, DEFAULT_DEFAULT_PRESET_LEVELS
        )
        if not isinstance(self.default_preset_levels, bool):
            raise ValueError(
                f"{CONF_DEFAULT_PRESET_LEVELS} must be true or false,"
                f" got {self.default_preset_levels}"
            )
        self.learn_preset_levels = config.get(
            CONF_LEARN_PRESET_LEVELS, DEFAULT_LEARN_PRESET_LEVELS
        )
        if not isinstance(self.learn_preset_levels, bool):
            raise ValueError(
                f"{CONF_LEARN_PRESET_LEVELS} must be true or false,"
                f" got {self.learn_preset_levels}"
            )
        self.default_fade = config.get(CONF_DEFAULT, {}).get(CONF_FADE, 0)
        # None when not set, so each area can ask one of its own channels
        user_query_channel = config.get(CONF_DEFAULT, {}).get(CONF_QUERY_CHANNEL)
        self.default_query_channel = int(
            DEFAULT_QUERY_CHANNEL if user_query_channel is None else user_query_channel
        )
        self.set_query_channel = (
            None if user_query_channel is None else self.default_query_channel
        )
        # create the templates
        config_templates = config.get(CONF_TEMPLATE, {})
        templates: dict[str, dict[str, str | int]] = {}
        # for template in DEFAULT_TEMPLATES:
        for template in DEFAULT_TEMPLATES:
            templates[template] = {}
            cur_template = config_templates.get(template, {})
            for conf in DEFAULT_TEMPLATES[template]:
                templates[template][conf] = cur_template.get(
                    conf, DEFAULT_TEMPLATES[template][conf]
                )
        # create default presets
        config_presets = config.get(CONF_PRESET, DEFAULT_PRESETS)
        self.default_presets = {
            int(preset): self.configure_preset(
                preset, config_presets[preset], self.default_fade
            )
            for preset in config_presets
        }
        # create the areas with their channels and presets
        self.area = {}
        for area_val in config.get(CONF_AREA, {}):  # may be a string '123'
            area = int(area_val)
            area_config = config[CONF_AREA].get(area_val)
            self.area[area] = self.configure_area(
                area,
                area_config,
                self.default_fade,
                self.set_query_channel,
                templates,
                self.default_presets,
            )
        # create the panels to read the temperature from
        self.temperature_panels = self.configure_temperature_panels(
            config.get(CONF_TEMPERATURE, {})
        )
        # the same, by device code and box
        self.panels = {
            (panel[CONF_DEVICE_CODE], box): panel
            for box, panel in self.temperature_panels.items()
        }

    @classmethod
    def from_network(
        cls, network: NetworkConfig, connection: dict[str, Any]
    ) -> "DynaliteConfig":
        """Return the configuration for a typed one, with the connection's settings."""
        config = cls(
            {
                **connection,
                CONF_ACTIVE: network.state_queries.value,
                CONF_AUTO_DISCOVER: network.discover,
                CONF_POLL_TIMER: network.cover_interval,
                CONF_HANDLE_AREA_ZERO: network.handle_area_zero,
                CONF_DEFAULT_PRESET_LEVELS: network.default_preset_levels,
                CONF_LEARN_PRESET_LEVELS: network.learn_preset_levels,
                CONF_DEFAULT: {CONF_FADE: network.fade},
                CONF_AREA: {
                    number: cls._area_to_dict(area)
                    for number, area in network.areas.items()
                },
            }
        )
        # The dict has room for only one device code per box
        for (device_code, box), panel in network.panels.items():
            settings = {
                CONF_DEVICE_CODE: device_code,
                CONF_STATE_TYPE: panel.state_type,
                **_without_none({CONF_NAME: panel.name}),
            }
            [resolved] = cls.configure_temperature_panels(
                {CONF_PANEL: {box: settings}}
            ).values()
            config.panels[device_code, box] = resolved
        return config

    @staticmethod
    def _area_to_dict(area: AreaConfig) -> dict[str, Any]:
        """Return the settings of an area as in the dict configuration."""
        result: dict[str, Any] = {
            **_without_none(
                {
                    CONF_NAME: area.name,
                    CONF_FADE: area.fade,
                    CONF_QUERY_CHANNEL: area.query_channel,
                }
            ),
            CONF_NO_DEFAULT: True,
            CONF_PRESET: {
                number: _without_none({CONF_NAME: preset.name, CONF_FADE: preset.fade})
                for number, preset in area.presets.items()
            },
            CONF_CHANNEL: {
                number: _without_none(
                    {
                        CONF_NAME: channel.name,
                        CONF_FADE: channel.fade,
                        CONF_BASE_LINK_AREA: channel.base_link_area,
                        CONF_PRESET_LEVELS: dict(channel.preset_levels) or None,
                    }
                )
                for number, channel in area.channels.items()
            },
        }
        if area.setpoint:
            result[CONF_SETPOINT] = True
            result[CONF_SETPOINT_JOIN] = area.setpoint_join
        if area.cover:
            result.update(
                {
                    CONF_TEMPLATE: CONF_TIME_COVER,
                    CONF_OPEN_PRESET: area.cover.open_preset,
                    CONF_CLOSE_PRESET: area.cover.close_preset,
                    CONF_STOP_PRESET: area.cover.stop_preset,
                    CONF_CHANNEL_COVER: area.cover.channel or 0,
                    CONF_DURATION: area.cover.duration,
                    CONF_TILT_TIME: area.cover.tilt_duration,
                    **_without_none({CONF_BASE_LINK_AREA: area.cover.base_link_area}),
                }
            )
        return result

    @staticmethod
    def configure_byte(value: int | str, conf: str) -> int:
        """Return a byte from an int or a string such as '253' or '0xFD'."""
        if isinstance(value, str) and value.strip().lower().startswith("0x"):
            result = int(value, 16)
        else:
            result = int(value)
        if not 0 <= result <= 255:
            raise ValueError(f"{conf} must be 0-255, got {value}")
        return result

    @staticmethod
    def configure_base_link_area(value: float | str) -> int:
        """Return a base link area, which can be any area but 0 (all areas)."""
        if isinstance(value, float) and not value.is_integer():
            raise ValueError(f"{CONF_BASE_LINK_AREA} must be 1-255, got {value}")
        result = DynaliteConfig.configure_byte(
            value if isinstance(value, str) else int(value), CONF_BASE_LINK_AREA
        )
        if result == 0:
            raise ValueError(f"{CONF_BASE_LINK_AREA} must be 1-255, got {value}")
        return result

    @staticmethod
    def configure_preset_levels(levels: dict[Any, Any]) -> dict[int, float]:
        """Return the level of a channel for each preset, from 0.0 to 1.0.

        Presets are numbers or strings such as '1'.
        """
        if not isinstance(levels, dict):
            raise ValueError(f"{CONF_PRESET_LEVELS} must be a dict, got {levels}")
        result: dict[int, float] = {}
        for preset_val, level in levels.items():
            preset = int(preset_val)
            if not 1 <= preset <= MAX_PRESET:
                raise ValueError(
                    f"{CONF_PRESET_LEVELS}: preset must be 1-{MAX_PRESET},"
                    f" got {preset_val}"
                )
            if isinstance(level, bool) or not isinstance(level, int | float):
                raise ValueError(
                    f"{CONF_PRESET_LEVELS}: level must be a number, got {level}"
                )
            if not 0 <= level <= 1:
                raise ValueError(
                    f"{CONF_PRESET_LEVELS}: level must be 0.0-1.0, got {level}"
                )
            result[preset] = float(level)
        return result

    @staticmethod
    def configure_temperature_panels(
        temperature_config: dict[str, Any],
    ) -> dict[int, dict[str, Any]]:
        """Return the configuration of the panels to read the temperature from.

        Panels are a dict of box to panel config, or a list of boxes.
        """
        default_device_code = DynaliteConfig.configure_byte(
            temperature_config.get(CONF_DEVICE_CODE, DEFAULT_PANEL_DEVICE_CODE),
            CONF_DEVICE_CODE,
        )
        default_state_type = DynaliteConfig.configure_byte(
            temperature_config.get(CONF_STATE_TYPE, DEFAULT_PANEL_STATE_TYPE),
            CONF_STATE_TYPE,
        )
        panels = temperature_config.get(CONF_PANEL, {})
        if not isinstance(panels, dict):
            panels = {box: {} for box in panels}
        result: dict[int, dict[str, Any]] = {}
        for box_val, panel_config in panels.items():  # box may be a string '26'
            box = DynaliteConfig.configure_byte(box_val, CONF_PANEL)
            panel_config = panel_config or {}
            result[box] = {
                CONF_NAME: panel_config.get(CONF_NAME, f"Panel {box}"),
                CONF_DEVICE_CODE: DynaliteConfig.configure_byte(
                    panel_config.get(CONF_DEVICE_CODE, default_device_code),
                    CONF_DEVICE_CODE,
                ),
                CONF_STATE_TYPE: DynaliteConfig.configure_byte(
                    panel_config.get(CONF_STATE_TYPE, default_state_type),
                    CONF_STATE_TYPE,
                ),
            }
        return result

    @staticmethod
    def configure_preset(
        preset: int,
        preset_config: dict[str, float | str],
        default_fade: float,
        hidden: bool = False,
    ) -> dict[str, str | float | bool]:
        """Return the configuration of a preset."""
        result = {
            CONF_NAME: preset_config.get(CONF_NAME, f"Preset {preset}"),
            CONF_FADE: preset_config.get(CONF_FADE, default_fade),
        }
        if CONF_LEVEL in preset_config:
            result[CONF_LEVEL] = preset_config[CONF_LEVEL]
        if hidden:
            result[CONF_HIDDEN_ENTITY] = True
        return result

    @staticmethod
    def configure_channel(
        channel: int,
        channel_config: dict[str, float | str],
        default_fade: float,
        hidden: bool = False,
    ) -> dict[str, Any]:
        """Return the configuration of a channel.

        A channel with a base link area also follows the presets sent to that
        area, as the load controller does. Its preset levels are where a
        selected preset takes it.
        """
        result: dict[str, Any] = {
            CONF_NAME: channel_config.get(CONF_NAME, f"Channel {channel}"),
            CONF_FADE: channel_config.get(CONF_FADE, default_fade),
            CONF_CHANNEL_TYPE: channel_config.get(
                CONF_CHANNEL_TYPE, DEFAULT_CHANNEL_TYPE
            ),
        }
        if channel_config.get(CONF_BASE_LINK_AREA) is not None:
            result[CONF_BASE_LINK_AREA] = DynaliteConfig.configure_base_link_area(
                channel_config[CONF_BASE_LINK_AREA]
            )
        if channel_config.get(CONF_PRESET_LEVELS) is not None:
            result[CONF_PRESET_LEVELS] = DynaliteConfig.configure_preset_levels(
                channel_config[CONF_PRESET_LEVELS]  # type: ignore[arg-type]
            )
        if hidden:
            result[CONF_HIDDEN_ENTITY] = True
        return result

    @staticmethod
    def lowest_channel(channels: Collection[int]) -> int:
        """Return the lowest of the channels, or the default one without any."""
        return min(channels) if channels else DEFAULT_QUERY_CHANNEL

    @staticmethod
    def configure_area(
        area: int,
        area_config: dict[str, Any],
        default_fade: float,
        default_query_channel: int | None,
        templates: dict[str, dict[str, str | int]],
        default_presets: dict[int, Any],
    ) -> dict[str, Any]:
        """Return the configuration of an area.

        A preset query names a channel, and only a device with that channel in
        the area answers. So unless set, the query channel is the lowest
        channel of the area, or the default one if it has none.
        """
        result = {
            CONF_NAME: area_config.get(CONF_NAME, f"Area {area}"),
            CONF_FADE: area_config.get(CONF_FADE, default_fade),
        }
        for conf in [CONF_TEMPLATE, CONF_AREA_OVERRIDE]:
            if conf in area_config:
                result[conf] = area_config[conf]
        # User defined presets and channels first, then template presets, then defaults
        area_presets = {
            int(preset): DynaliteConfig.configure_preset(
                preset, area_config[CONF_PRESET][preset], result[CONF_FADE]
            )
            for preset in area_config.get(CONF_PRESET, {})
        }
        area_channels = {
            int(channel): DynaliteConfig.configure_channel(
                channel, area_config[CONF_CHANNEL][channel], result[CONF_FADE]
            )
            for channel in area_config.get(CONF_CHANNEL, {})
        }
        # add the entities implicitly defined by templates
        template = area_config.get(CONF_TEMPLATE)
        if template:
            # ensure presets are there
            for conf in PRESET_CONFS[template]:
                preset = int(area_config.get(conf, templates[template][conf]))
                result[conf] = preset
                if preset not in area_presets:
                    if template == CONF_TRIGGER:
                        area_presets[preset] = DynaliteConfig.configure_preset(
                            preset,
                            {CONF_NAME: result[CONF_NAME]},
                            result[CONF_FADE],
                            False,
                        )
                    else:
                        area_presets[preset] = DynaliteConfig.configure_preset(
                            preset, {}, result[CONF_FADE], True
                        )
        if template == CONF_TIME_COVER:  # time cover also has non-preset conf
            for conf in TIME_COVER_VALUE_CONFS:
                result[conf] = area_config.get(conf, templates[template][conf])
            channel_cover = int(
                area_config.get(
                    CONF_CHANNEL_COVER, templates[template][CONF_CHANNEL_COVER]
                )
            )
            result[CONF_CHANNEL_COVER] = channel_cover
            # The cover's channels are in the load controller, which may give
            # them a base link area, even without a channel in this config
            if area_config.get(CONF_BASE_LINK_AREA) is not None:
                result[CONF_BASE_LINK_AREA] = DynaliteConfig.configure_base_link_area(
                    area_config[CONF_BASE_LINK_AREA]
                )
            if 0 < channel_cover < 255 and channel_cover not in area_channels:
                area_channels[channel_cover] = DynaliteConfig.configure_channel(
                    channel_cover, {}, result[CONF_FADE], True
                )
        # Default presets
        if not area_config.get(CONF_NO_DEFAULT, False) and not template:
            for preset in default_presets:
                if preset not in area_presets:
                    area_presets[preset] = default_presets[preset]
        result[CONF_PRESET] = area_presets
        result[CONF_CHANNEL] = area_channels
        if CONF_QUERY_CHANNEL in area_config:
            query_channel = int(area_config[CONF_QUERY_CHANNEL])
        elif default_query_channel is not None:
            query_channel = default_query_channel
        else:
            query_channel = DynaliteConfig.lowest_channel(area_channels)
            # the channels found on the bus later count as well
            result[CONF_QUERY_LOWEST] = True
        result[CONF_QUERY_CHANNEL] = query_channel
        # Only areas with a setpoint get these, so the others stay as they were
        if area_config.get(CONF_SETPOINT, False):
            result[CONF_SETPOINT] = True
            result[CONF_SETPOINT_JOIN] = DynaliteConfig.configure_byte(
                area_config.get(CONF_SETPOINT_JOIN, DEFAULT_SETPOINT_JOIN),
                CONF_SETPOINT_JOIN,
            )
        return result
