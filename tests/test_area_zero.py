"""Tests for presets selected in area 0, which is all areas.

A load controller moves every channel on a preset of area 0, as on one of its own
area, base link area or not. The bus carries nothing for the channels' areas.
"""

import pytest

from dynalite_devices_lib.config import DynaliteConfig
import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.dynet import DynetPacket
from dynalite_devices_lib.network import PresetRecalled
from dynalite_devices_lib.network_config import NetworkConfig

from .common import packet_notification, preset_notification
from .test_base_link_area import (
    LINKED_AREAS,
    config_with,
    current_preset,
    linked_notification,
    start,
    turn_on,
)
from .test_compatibility import ignore_callbacks, sent

ALL = 0


def zero_config(active=dyn_const.ACTIVE_OFF, handle=None):
    """Return the linked areas, with handle_area_zero set if it is not None."""
    config = config_with(active, **LINKED_AREAS)
    if handle is not None:
        config[dyn_const.CONF_HANDLE_AREA_ZERO] = handle
    return config


@pytest.mark.asyncio
async def test_area_zero_reaches_every_area(mock_gateway):
    """Test that every configured area takes a preset of area 0.

    That includes the partly linked area, the one linked to another base link
    area and the one without channels. Area 0 keeps its own preset and
    notification, first.
    """
    devices = await start(mock_gateway, zero_config())
    room = devices["2_room_switch"]
    await turn_on(mock_gateway, 2, 3, 5, 6)
    recalled = []
    mock_gateway.dyn_dev.network.subscribe_presets(recalled.append)
    packet = DynetPacket.select_area_preset_packet(ALL, 4, 0)
    await mock_gateway.receive(packet)
    assert not room.is_on
    for area in (2, 3, 5, 6):
        assert current_preset(mock_gateway, area) == 4
    for area in (3, 5, 6):
        assert not devices[f"{area}_preset_1"].is_on
        assert devices[f"{area}_preset_4"].is_on
    await mock_gateway.check_notifications(
        [
            packet_notification(packet.raw_msg),
            preset_notification(ALL, 4),
            *(linked_notification(area, 4, ALL) for area in (2, 3, 5, 6)),
        ]
    )
    assert recalled == [
        PresetRecalled(area=ALL, preset=4),
        *(
            PresetRecalled(area=area, preset=4, source_area=ALL)
            for area in (2, 3, 5, 6)
        ),
    ]
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_own_command_to_area_zero(mock_gateway):
    """Test that a preset the library sends to area 0 counts too."""
    devices = await start(mock_gateway, zero_config())
    await turn_on(mock_gateway, 2, 3)
    mock_gateway.dyn_dev.select_preset(ALL, 4, 0)
    assert await sent(mock_gateway) == [
        DynetPacket.select_area_preset_packet(ALL, 4, 0).msg.hex()
    ]
    assert not devices["2_room_switch"].is_on
    assert devices["3_preset_4"].is_on
    await mock_gateway.check_notifications(
        [
            preset_notification(ALL, 4),
            *(linked_notification(area, 4, ALL) for area in (2, 3, 5, 6)),
        ]
    )
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_area_zero_report_reaches_nothing(mock_gateway):
    """Test that a reported preset of area 0 moves no other area."""
    devices = await start(mock_gateway, zero_config())
    await turn_on(mock_gateway, 2, 3)
    packet = DynetPacket.report_area_preset_packet(ALL, 4)
    await mock_gateway.receive(packet)
    assert devices["2_room_switch"].is_on
    assert devices["3_preset_1"].is_on
    await mock_gateway.check_notifications(
        [packet_notification(packet.raw_msg), preset_notification(ALL, 4)]
    )
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_area_zero_off(mock_gateway):
    """Test that with handle_area_zero off, area 0 is just another area."""
    devices = await start(mock_gateway, zero_config(handle=False))
    await turn_on(mock_gateway, 2, 3)
    packet = DynetPacket.select_area_preset_packet(ALL, 4, 0)
    await mock_gateway.receive(packet)
    assert devices["2_room_switch"].is_on
    assert devices["3_preset_1"].is_on
    await mock_gateway.check_notifications(
        [packet_notification(packet.raw_msg), preset_notification(ALL, 4)]
    )
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_configured_area_zero_is_not_reached_twice(mock_gateway):
    """Test that a configured area 0 takes its preset once, as its own."""
    config = zero_config()
    config[dyn_const.CONF_AREA]["0"] = {
        dyn_const.CONF_NO_DEFAULT: True,
        dyn_const.CONF_PRESET: {"4": {}},
    }
    devices = await start(mock_gateway, config)
    packet = DynetPacket.select_area_preset_packet(ALL, 4, 0)
    await mock_gateway.receive(packet)
    assert devices["0_preset_4"].is_on
    await mock_gateway.check_notifications(
        [
            packet_notification(packet.raw_msg),
            preset_notification(ALL, 4),
            *(linked_notification(area, 4, ALL) for area in (2, 3, 5, 6)),
        ]
    )
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_area_zero_active_on_asks_every_channel(mock_gateway):
    """Test that with active on, every configured channel is asked once."""
    await start(mock_gateway, zero_config(dyn_const.ACTIVE_ON))
    await sent(mock_gateway)  # the queries at startup
    ignore_callbacks(mock_gateway)
    await mock_gateway.receive(DynetPacket.select_area_preset_packet(ALL, 4, 0))
    assert await sent(mock_gateway) == [
        DynetPacket.request_channel_level_packet(area, channel).msg.hex()
        for area, channel in ((2, 1), (2, 2), (3, 1), (3, 2), (5, 1))
    ]
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_area_zero_off_active_on_asks_nothing(mock_gateway):
    """Test that with handle_area_zero off, area 0 has no channels to ask."""
    await start(mock_gateway, zero_config(dyn_const.ACTIVE_ON, handle=False))
    await sent(mock_gateway)
    ignore_callbacks(mock_gateway)
    await mock_gateway.receive(DynetPacket.select_area_preset_packet(ALL, 4, 0))
    assert await sent(mock_gateway) == []
    ignore_callbacks(mock_gateway)


@pytest.mark.parametrize(
    ("value", "result"), [(None, True), (True, True), (False, False)]
)
def test_handle_area_zero_config(value, result):
    """Test that area 0 is handled unless it is turned off."""
    config = {} if value is None else {dyn_const.CONF_HANDLE_AREA_ZERO: value}
    assert DynaliteConfig(config).handle_area_zero is result


@pytest.mark.parametrize("value", ["false", 0, 1, None])
def test_handle_area_zero_config_invalid(value):
    """Test that only true or false is taken."""
    with pytest.raises(ValueError):
        DynaliteConfig({dyn_const.CONF_HANDLE_AREA_ZERO: value})


@pytest.mark.parametrize("value", [True, False])
def test_typed_handle_area_zero(value):
    """Test that the typed configuration sets the same, and is on by default."""
    assert NetworkConfig().handle_area_zero
    config = DynaliteConfig.from_network(NetworkConfig(handle_area_zero=value), {})
    assert config.handle_area_zero is value
