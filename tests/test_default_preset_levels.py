"""Tests for the factory levels of presets 1-8, for channels without their own.

A load controller from the factory has every channel at 100 % in preset 1, 70 %
in 2, 40 % in 3, 0 % in 4, 80 % in 5, 60 % in 6, 50 % in 7 and 20 % in 8.
"""

import pytest

from dynalite_devices_lib.config import DynaliteConfig
import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.dynet import DynetPacket
from dynalite_devices_lib.network_config import NetworkConfig

from .test_base_link_area import BLA, start
from .test_compatibility import ignore_callbacks
from .test_preset_levels import (
    channel_level,
    check_changed,
    config_with,
    levels,
    select,
)

FACTORY = {1: 1.0, 2: 0.7, 3: 0.4, 4: 0.0, 5: 0.8, 6: 0.6, 7: 0.5, 8: 0.2}

# Area 2 has a light, a switch and a light with its own level for preset 1.
# Area 3 is linked to BLA, and area 7 is a time cover.
AREAS = {
    "a2": {
        dyn_const.CONF_PRESET: {"1": {}, "4": {}},
        dyn_const.CONF_CHANNEL: {
            "1": {},
            "2": {dyn_const.CONF_CHANNEL_TYPE: "switch"},
            "3": levels(p1=0.3),
        },
    },
    "a3": {dyn_const.CONF_CHANNEL: {"1": {dyn_const.CONF_BASE_LINK_AREA: BLA}}},
    "a7": {
        dyn_const.CONF_TEMPLATE: dyn_const.CONF_TIME_COVER,
        dyn_const.CONF_CHANNEL_COVER: 1,
        dyn_const.CONF_CHANNEL: {"1": {}},
    },
}


def defaults_config(defaults=True, active=dyn_const.ACTIVE_OFF):
    """Return the areas, with default_preset_levels set."""
    return config_with(active, defaults, **AREAS)


@pytest.mark.asyncio
async def test_factory_levels(mock_gateway):
    """Test that each of presets 1-8 sets the factory level, and others nothing."""
    devices = await start(mock_gateway, defaults_config())
    for preset, level in FACTORY.items():
        await select(mock_gateway, 2, preset)
        assert channel_level(mock_gateway, 2, 1) == level
        assert devices["2_channel_1"].brightness == int(level * 255)
        # a switch is on at any level above 0
        assert devices["2_channel_2"].is_on == (level > 0)
    await select(mock_gateway, 2, 9)
    assert channel_level(mock_gateway, 2, 1) == FACTORY[8]
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_own_level_comes_first(mock_gateway):
    """Test that a channel's own level wins, and the factory fills the others."""
    devices = await start(mock_gateway, defaults_config())
    await select(mock_gateway, 2, 1)
    assert channel_level(mock_gateway, 2, 3) == 0.3
    await select(mock_gateway, 2, 2)
    assert channel_level(mock_gateway, 2, 3) == 0.7
    assert devices["2_channel_3"].is_on
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_off_leaves_channels(mock_gateway):
    """Test that without default_preset_levels only a channel's own level is set."""
    devices = await start(mock_gateway, defaults_config(False))
    await select(mock_gateway, 2, 1)
    assert channel_level(mock_gateway, 2, 1) is None
    assert channel_level(mock_gateway, 2, 3) == 0.3
    await check_changed(mock_gateway, devices, "2_channel_3")


@pytest.mark.asyncio
async def test_base_link_area_and_area_zero(mock_gateway):
    """Test that linked channels and area 0 take the factory levels too."""
    await start(mock_gateway, defaults_config())
    await select(mock_gateway, BLA, 2)
    assert channel_level(mock_gateway, 3, 1) == 0.7
    assert channel_level(mock_gateway, 2, 1) is None
    await select(mock_gateway, 0, 3)
    assert channel_level(mock_gateway, 3, 1) == 0.4
    assert channel_level(mock_gateway, 2, 1) == 0.4
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_report_sets_nothing(mock_gateway):
    """Test that a reported preset does not take the factory levels."""
    devices = await start(mock_gateway, defaults_config())
    await mock_gateway.receive(DynetPacket.report_area_preset_packet(2, 1))
    await check_changed(mock_gateway, devices)


@pytest.mark.asyncio
async def test_time_cover_untouched(mock_gateway):
    """Test that a time cover's channel takes no factory level, in any way."""
    devices = await start(mock_gateway, defaults_config())
    for area in (7, 0):
        await select(mock_gateway, area, 1)
    await mock_gateway.receive(DynetPacket.fade_area_channel_preset_packet(7, 1, 1, 0))
    assert channel_level(mock_gateway, 7, 1) is None
    assert devices["7_channel_1"].brightness == 0
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_channel_to_preset(mock_gateway):
    """Test a channel told to go to a preset: own level, area level, then factory."""
    area = {
        dyn_const.CONF_PRESET: {"2": {dyn_const.CONF_LEVEL: 0.2}},
        dyn_const.CONF_CHANNEL: {"1": levels(p2=0.6), "2": {}},
    }
    await start(mock_gateway, config_with(defaults=True, a2=area))
    for preset, expected in ((2, (0.6, 0.2)), (3, (0.4, 0.4))):
        await mock_gateway.receive(
            DynetPacket.fade_area_channel_preset_packet(2, 256, preset, 0)
        )
        assert (
            channel_level(mock_gateway, 2, 1),
            channel_level(mock_gateway, 2, 2),
        ) == expected
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_off_by_default(mock_gateway):
    """Test that without the setting a preset sets no factory levels."""
    config = defaults_config()
    del config[dyn_const.CONF_DEFAULT_PRESET_LEVELS]
    devices = await start(mock_gateway, config)
    for preset in FACTORY:
        await select(mock_gateway, 2, preset)
        assert channel_level(mock_gateway, 2, 1) is None
        assert channel_level(mock_gateway, 2, 2) is None
    assert devices["2_channel_1"].brightness == 0
    assert not devices["2_channel_2"].is_on
    # A channel's own level is still set
    await select(mock_gateway, 2, 1)
    assert channel_level(mock_gateway, 2, 3) == 0.3
    ignore_callbacks(mock_gateway)


def test_config():
    """Test the setting in the dict and typed configurations, off by default."""
    assert DynaliteConfig({}).default_preset_levels is False
    setting = {dyn_const.CONF_DEFAULT_PRESET_LEVELS: True}
    assert DynaliteConfig(setting).default_preset_levels is True
    assert NetworkConfig().default_preset_levels is False
    for value in (True, False):
        network = NetworkConfig(default_preset_levels=value)
        assert DynaliteConfig.from_network(network, {}).default_preset_levels is value


@pytest.mark.parametrize("value", ["false", 0, None])
def test_config_invalid(value):
    """Test that the setting is a boolean."""
    with pytest.raises(ValueError):
        DynaliteConfig({dyn_const.CONF_DEFAULT_PRESET_LEVELS: value})
