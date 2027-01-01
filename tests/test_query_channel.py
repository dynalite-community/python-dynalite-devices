"""Tests for the channel that a preset query of an area names.

Only a device with that channel in the area answers, so by default the query
names the lowest channel the area has.
"""

import pytest

from dynalite_devices_lib.config import DynaliteConfig
import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.dynet import DynetPacket
from dynalite_devices_lib.network_config import AreaConfig, ChannelConfig, NetworkConfig

from .test_compatibility import ignore_callbacks, sent, start
from .test_dynalite import _reconnect


def query(area, channel):
    """Return the preset query of an area on a channel, as hex."""
    return DynetPacket.request_area_preset_packet(area, channel).msg.hex()


def level(area, channel):
    """Return the level query of a channel, as hex."""
    return DynetPacket.request_channel_level_packet(area, channel).msg.hex()


def config_with(area_settings=None, default=None, active=dyn_const.ACTIVE_INIT):
    """Return area 12 with channels 2 and 3, and area 13 with none."""
    config = {
        dyn_const.CONF_ACTIVE: active,
        dyn_const.CONF_AREA: {
            "12": {
                dyn_const.CONF_NO_DEFAULT: True,
                dyn_const.CONF_CHANNEL: {"3": {}, "2": {}},
                **(area_settings or {}),
            },
            "13": {dyn_const.CONF_NO_DEFAULT: True},
        },
    }
    if default is not None:
        config[dyn_const.CONF_DEFAULT] = {dyn_const.CONF_QUERY_CHANNEL: default}
    return config


STARTUP_LEVELS = [level(12, 3), level(12, 2)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("area_settings", "default", "area_12", "area_13"),
    [
        (None, None, 2, 1),
        ({dyn_const.CONF_QUERY_CHANNEL: 5}, None, 5, 1),
        ({dyn_const.CONF_QUERY_CHANNEL: "5"}, 4, 5, 4),
        (None, 4, 4, 4),
        (None, 1, 1, 1),
    ],
    ids=["lowest", "area", "area-over-default", "default", "default-1"],
)
async def test_startup_query_channel(
    mock_gateway, area_settings, default, area_12, area_13
):
    """Test the channel of the startup queries, and that a set one wins."""
    await start(mock_gateway, config_with(area_settings, default), 2)
    assert await sent(mock_gateway) == [
        query(12, area_12),
        *STARTUP_LEVELS,
        query(13, area_13),
    ]


@pytest.mark.asyncio
async def test_time_cover_channel_counts(mock_gateway):
    """Test that the channel of a time cover is a channel of the area."""
    config = {
        dyn_const.CONF_ACTIVE: dyn_const.ACTIVE_INIT,
        dyn_const.CONF_AREA: {
            "12": {
                dyn_const.CONF_TEMPLATE: dyn_const.CONF_TIME_COVER,
                dyn_const.CONF_CHANNEL_COVER: 4,
            }
        },
    }
    await start(mock_gateway, config, 1)
    assert (await sent(mock_gateway))[0] == query(12, 4)
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_reconnect_query_channel(mock_gateway):
    """Test that the queries after a reconnect name the same channel."""
    await start(mock_gateway, config_with(), 2)
    await sent(mock_gateway)  # the queries at startup
    await _reconnect(mock_gateway)
    assert await sent(mock_gateway) == [
        query(12, 2),
        *STARTUP_LEVELS,
        query(13, 1),
    ]
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("area_settings", "default", "area_12", "area_13", "unknown"),
    [
        (None, None, 2, 1, 1),
        ({dyn_const.CONF_QUERY_CHANNEL: 5}, None, 5, 1, 1),
        (None, 4, 4, 4, 4),
    ],
    ids=["lowest", "area", "default"],
)
async def test_request_area_preset_channel(
    mock_gateway, area_settings, default, area_12, area_13, unknown
):
    """Test the channel of a preset request without one, and that one given wins."""
    await start(mock_gateway, config_with(area_settings, default, False), 2)
    assert await sent(mock_gateway) == []
    mock_gateway.dyn_dev.request_area_preset(12, None)
    mock_gateway.dyn_dev.request_area_preset(13, None)
    mock_gateway.dyn_dev.request_area_preset(14, None)
    mock_gateway.dyn_dev.request_area_preset(12, 7)
    assert await sent(mock_gateway) == [
        query(12, area_12),
        query(13, area_13),
        query(14, unknown),
        query(12, 7),
    ]


@pytest.mark.parametrize(
    ("query_channel", "area_12", "area_13"),
    [(None, 2, 1), (5, 5, 5)],
    ids=["lowest", "set"],
)
def test_typed_query_channel(query_channel, area_12, area_13):
    """Test that the typed configuration asks the same channels."""
    channels = {3: ChannelConfig(), 2: ChannelConfig()}
    network = NetworkConfig(
        areas={
            12: AreaConfig(channels=channels, query_channel=query_channel),
            13: AreaConfig(query_channel=query_channel),
        }
    )
    config = DynaliteConfig.from_network(network, {})
    assert config.area[12][dyn_const.CONF_QUERY_CHANNEL] == area_12
    assert config.area[13][dyn_const.CONF_QUERY_CHANNEL] == area_13


def report(area, channel):
    """Return a report of a channel level, which makes the channel known."""
    return DynetPacket.report_channel_level_packet(area, channel, 0, 0)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("area_settings", "default", "channels", "expected"),
    [
        (None, None, [2], 2),
        (None, None, [3, 2], 2),
        (None, None, [], 1),
        (None, 4, [2], 4),
        ({dyn_const.CONF_QUERY_CHANNEL: 5}, None, [2], 5),
        ({dyn_const.CONF_CHANNEL: {"3": {}}}, None, [5], 3),
        ({dyn_const.CONF_CHANNEL: {"3": {}}}, None, [2], 2),
    ],
    ids=[
        "discovered",
        "lowest-discovered",
        "none",
        "default-wins",
        "area-wins",
        "configured-lower",
        "discovered-lower",
    ],
)
async def test_discovered_channels_count(
    mock_gateway, area_settings, default, channels, expected
):
    """Test that the query asks the lowest channel the area has when it is sent."""
    config = {
        dyn_const.CONF_ACTIVE: dyn_const.ACTIVE_INIT,
        dyn_const.CONF_AUTO_DISCOVER: True,
    }
    if area_settings is not None:
        config[dyn_const.CONF_AREA] = {
            "20": {dyn_const.CONF_NO_DEFAULT: True, **area_settings}
        }
    if default is not None:
        config[dyn_const.CONF_DEFAULT] = {dyn_const.CONF_QUERY_CHANNEL: default}
    configured = (area_settings or {}).get(dyn_const.CONF_CHANNEL, {})
    mock_gateway.configure_dyn_dev(config, len(configured))
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    for channel in channels:
        await mock_gateway.receive(report(20, channel))
    if not channels:  # a preset makes the area known
        await mock_gateway.receive(DynetPacket.report_area_preset_packet(20, 1))
    await sent(mock_gateway)
    await _reconnect(mock_gateway)
    assert (await sent(mock_gateway))[0] == query(20, expected)
    mock_gateway.dyn_dev.request_area_preset(20, None)
    assert await sent(mock_gateway) == [query(20, expected)]
    ignore_callbacks(mock_gateway)
    mock_gateway.new_dev_func.reset_mock()
