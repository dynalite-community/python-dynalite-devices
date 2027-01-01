"""Tests for the levels that a selected preset gives the channels it reaches.

A load controller stores a level for each channel in each preset, and a selected
preset moves the channel to it. The library sets the channels whose level is
known, as if they reported it, and leaves the others alone.
"""

import pytest

from dynalite_devices_lib.config import DynaliteConfig
import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.dynalitebase import DynaliteChannelBaseDevice
from dynalite_devices_lib.dynet import DynetPacket
from dynalite_devices_lib.network_config import AreaConfig, ChannelConfig, NetworkConfig

from .test_base_link_area import BLA, config_with as base_config, start
from .test_compatibility import ignore_callbacks, sent


def levels(bla=None, channel_type=None, **presets):
    """Return the settings of a channel with levels for presets p1, p4 and so on."""
    settings = {
        dyn_const.CONF_PRESET_LEVELS: {
            preset.removeprefix("p"): level for preset, level in presets.items()
        }
    }
    if bla is not None:
        settings[dyn_const.CONF_BASE_LINK_AREA] = bla
    if channel_type is not None:
        settings[dyn_const.CONF_CHANNEL_TYPE] = channel_type
    return settings


PRESETS = {dyn_const.CONF_PRESET: {"1": {}, "4": {}}}

# Area 2 has one channel with levels and one without. Area 3 is partly linked to
# BLA, area 5 is all linked, and area 7 is a time cover.
AREAS = {
    "a2": {**PRESETS, dyn_const.CONF_CHANNEL: {"1": levels(p1=0.8, p4=0), "2": {}}},
    "a3": {
        **PRESETS,
        dyn_const.CONF_CHANNEL: {"1": levels(BLA, p1=0.5, p4=0.1), "2": levels(p4=0)},
    },
    "a5": {
        **PRESETS,
        dyn_const.CONF_CHANNEL: {
            "1": levels(BLA, p1=1.0, p4=0),
            "2": levels(BLA, "switch", p1=0.7, p4=0),
        },
    },
    "a7": {
        dyn_const.CONF_TEMPLATE: dyn_const.CONF_TIME_COVER,
        dyn_const.CONF_CHANNEL_COVER: 1,
        dyn_const.CONF_CHANNEL: {"1": levels(p1=1.0, p2=0, p4=0.5)},
    },
}


def config_with(active=dyn_const.ACTIVE_OFF, defaults=False, **areas):
    """Return a configuration with the given areas, by default without factory levels."""
    config = base_config(active, **areas)
    config[dyn_const.CONF_DEFAULT_PRESET_LEVELS] = defaults
    return config


def channel_level(gateway, area, channel):
    """Return the level of a channel in the network."""
    return gateway.dyn_dev.network.areas[area].channels[channel].level


async def select(gateway, area, preset):
    """Receive a selected preset."""
    await gateway.receive(DynetPacket.select_area_preset_packet(area, preset, 0))


async def check_changed(gateway, devices, *names):
    """Check that exactly these channels told the application about a change."""
    updates = [call[1][0] for call in gateway.update_dev_func.mock_calls]
    channels = {
        device for device in updates if isinstance(device, DynaliteChannelBaseDevice)
    }
    assert channels == {devices[name] for name in names}
    ignore_callbacks(gateway)


@pytest.mark.asyncio
async def test_select_sets_known_levels(mock_gateway):
    """Test that a select in an area sets the channels with a level, and only them."""
    devices = await start(mock_gateway, config_with(**AREAS))
    recorded = []
    mock_gateway.dyn_dev.network.areas[2].channels[1].subscribe(
        lambda: recorded.append(channel_level(mock_gateway, 2, 1))
    )
    await select(mock_gateway, 2, 1)
    assert devices["2_channel_1"].brightness == int(0.8 * 255)
    assert channel_level(mock_gateway, 2, 1) == 0.8
    assert recorded == [0.8]
    # unknown: stays as it was
    assert devices["2_channel_2"].brightness == 0
    assert channel_level(mock_gateway, 2, 2) is None
    await check_changed(mock_gateway, devices, "2_channel_1")
    await select(mock_gateway, 2, 4)
    assert not devices["2_channel_1"].is_on
    await check_changed(mock_gateway, devices, "2_channel_1")


@pytest.mark.asyncio
async def test_select_at_level_changes_nothing(mock_gateway):
    """Test that a channel already at its level is not updated again."""
    devices = await start(mock_gateway, config_with(**AREAS))
    await select(mock_gateway, 2, 1)
    ignore_callbacks(mock_gateway)
    await select(mock_gateway, 2, 1)
    await check_changed(mock_gateway, devices)
    assert devices["2_channel_1"].brightness == int(0.8 * 255)


@pytest.mark.asyncio
async def test_unknown_level_after_report_is_not_reset(mock_gateway):
    """Test that a preset without a known level keeps a reported level."""
    devices = await start(mock_gateway, config_with(**AREAS))
    await mock_gateway.receive(DynetPacket.report_channel_level_packet(2, 2, 0.3, 0.3))
    ignore_callbacks(mock_gateway)
    brightness = devices["2_channel_2"].brightness
    assert brightness > 0
    await select(mock_gateway, 2, 1)
    assert devices["2_channel_2"].brightness == brightness
    await check_changed(mock_gateway, devices, "2_channel_1")


@pytest.mark.asyncio
async def test_own_select_sets_levels(mock_gateway):
    """Test that a preset the library selects sets the levels too."""
    devices = await start(mock_gateway, config_with(**AREAS))
    await devices["2_preset_1"].async_turn_on()
    await sent(mock_gateway)
    assert devices["2_channel_1"].brightness == int(0.8 * 255)
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_report_does_not_set_levels(mock_gateway):
    """Test that a reported preset leaves the levels: it only answers a query."""
    devices = await start(mock_gateway, config_with(**AREAS))
    await mock_gateway.receive(DynetPacket.report_area_preset_packet(2, 1))
    assert devices["2_preset_1"].is_on
    assert devices["2_channel_1"].brightness == 0
    assert channel_level(mock_gateway, 2, 1) is None
    await check_changed(mock_gateway, devices)


@pytest.mark.asyncio
async def test_base_link_area_sets_linked_channels(mock_gateway):
    """Test that a select in a base link area sets each linked channel.

    That includes the linked channel of a partly linked area, whose preset
    stays. A channel that is not linked stays too, and so does a switch's
    on/off from a level above 0.
    """
    devices = await start(mock_gateway, config_with(**AREAS))
    await select(mock_gateway, BLA, 1)
    assert devices["3_channel_1"].brightness == int(0.5 * 255)
    assert devices["5_channel_1"].brightness == 255
    assert devices["5_channel_2"].is_on
    assert channel_level(mock_gateway, 5, 2) == 0.7
    assert devices["2_channel_1"].brightness == 0
    assert not devices["3_preset_1"].is_on
    await check_changed(
        mock_gateway, devices, "3_channel_1", "5_channel_1", "5_channel_2"
    )
    await select(mock_gateway, BLA, 4)
    assert devices["3_channel_1"].brightness == int(0.1 * 255)
    assert not devices["5_channel_2"].is_on
    await check_changed(
        mock_gateway, devices, "3_channel_1", "5_channel_1", "5_channel_2"
    )


@pytest.mark.asyncio
async def test_base_link_area_report_sets_nothing(mock_gateway):
    """Test that a reported preset of a base link area sets no levels."""
    devices = await start(mock_gateway, config_with(**AREAS))
    await mock_gateway.receive(DynetPacket.report_area_preset_packet(BLA, 1))
    await check_changed(mock_gateway, devices)


@pytest.mark.asyncio
@pytest.mark.parametrize("handle", [True, False])
async def test_area_zero_sets_every_channel(mock_gateway, handle):
    """Test that area 0 sets every channel with a level, unless turned off."""
    config = config_with(**AREAS)
    config[dyn_const.CONF_HANDLE_AREA_ZERO] = handle
    devices = await start(mock_gateway, config)
    await select(mock_gateway, 0, 1)
    if not handle:
        await check_changed(mock_gateway, devices)
        return
    assert devices["2_channel_1"].brightness == int(0.8 * 255)
    assert devices["3_channel_1"].brightness == int(0.5 * 255)
    await check_changed(
        mock_gateway,
        devices,
        "2_channel_1",
        "3_channel_1",
        "5_channel_1",
        "5_channel_2",
    )
    await select(mock_gateway, 0, 4)
    # Area 3's channel 2 has a level only for preset 4, and is at it already
    assert channel_level(mock_gateway, 3, 2) == 0
    await check_changed(
        mock_gateway,
        devices,
        "2_channel_1",
        "3_channel_1",
        "3_channel_2",
        "5_channel_1",
        "5_channel_2",
    )


@pytest.mark.asyncio
async def test_time_cover_takes_no_levels(mock_gateway):
    """Test that a time cover's channel keeps its level: a preset moves the cover."""
    devices = await start(mock_gateway, config_with(**AREAS))
    for area in (7, 0):
        await select(mock_gateway, area, 1)
        assert channel_level(mock_gateway, 7, 1) is None
        assert devices["7_channel_1"].brightness == 0
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_active_on_still_asks(mock_gateway):
    """Test that with active on, the channels are still asked after a select."""
    await start(mock_gateway, config_with(dyn_const.ACTIVE_ON, a2=AREAS["a2"]))
    await sent(mock_gateway)  # the queries at startup
    ignore_callbacks(mock_gateway)
    await select(mock_gateway, 2, 1)
    assert await sent(mock_gateway) == [
        DynetPacket.request_channel_level_packet(2, channel).msg.hex()
        for channel in (1, 2)
    ]
    assert channel_level(mock_gateway, 2, 1) == 0.8
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_channel_to_preset_prefers_channel_level(mock_gateway):
    """Test that a channel told to go to a preset takes its own level first.

    Without one, it takes the preset's area level, as before.
    """
    area = {
        dyn_const.CONF_PRESET: {"2": {dyn_const.CONF_LEVEL: 0.2}},
        dyn_const.CONF_CHANNEL: {"1": levels(p2=0.6), "2": {}},
    }
    devices = await start(mock_gateway, config_with(a2=area))
    await mock_gateway.receive(
        DynetPacket.fade_area_channel_preset_packet(2, 256, 2, 0)
    )
    assert devices["2_channel_1"].brightness == int(0.6 * 255)
    assert devices["2_channel_2"].brightness == int(0.2 * 255)
    ignore_callbacks(mock_gateway)


@pytest.mark.parametrize(
    ("value", "result"),
    [
        ({}, {}),
        ({"1": 0.5, 4: 0}, {1: 0.5, 4: 0.0}),
        ({"2048": 1}, {2048: 1.0}),
    ],
)
def test_preset_levels_config(value, result):
    """Test the values that preset levels can have."""
    channel = DynaliteConfig.configure_channel(1, {"preset_levels": value}, 0)
    assert channel[dyn_const.CONF_PRESET_LEVELS] == result


def test_preset_levels_config_default():
    """Test that a channel has no preset levels unless they are set."""
    for settings in ({}, {"preset_levels": None}):
        channel = DynaliteConfig.configure_channel(1, settings, 0)
        assert dyn_const.CONF_PRESET_LEVELS not in channel


@pytest.mark.parametrize(
    "value",
    [
        {"0": 0.5},
        {"2049": 0.5},
        {"x": 0.5},
        {"1": 1.5},
        {"1": -0.1},
        {"1": "x"},
        {"1": True},
        [1],
    ],
)
def test_preset_levels_config_invalid(value):
    """Test that presets and levels that don't exist are refused."""
    with pytest.raises(ValueError):
        DynaliteConfig(
            {dyn_const.CONF_AREA: {"2": {"channel": {"1": {"preset_levels": value}}}}}
        )


@pytest.mark.parametrize("value", [{0: 0.5}, {2049: 0.5}, {1: 1.5}, {1: -0.1}])
def test_typed_preset_levels_invalid(value):
    """Test that the typed configuration refuses the same values."""
    with pytest.raises(ValueError):
        ChannelConfig(preset_levels=value)


def test_typed_preset_levels():
    """Test that the typed configuration sets the same preset levels."""
    network = NetworkConfig(
        areas={
            2: AreaConfig(
                channels={1: ChannelConfig(preset_levels={1: 0.8}), 2: ChannelConfig()}
            )
        }
    )
    channels = DynaliteConfig.from_network(network, {}).area[2][dyn_const.CONF_CHANNEL]
    assert channels[1][dyn_const.CONF_PRESET_LEVELS] == {1: 0.8}
    assert dyn_const.CONF_PRESET_LEVELS not in channels[2]
