"""Tests for an area's preset following the presets of its channels.

A load controller keeps the current preset per channel. So an area is in a
preset when all its channels are, as far as known, and in none when they are in
different ones. Notifications stay per area, as the bus messages are.
"""

import pytest

import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.dynalite import Dynalite
from dynalite_devices_lib.dynet import DynetPacket

from .common import packet_notification, preset_notification
from .test_base_link_area import BLA, current_preset, start
from .test_compatibility import ignore_callbacks
from .test_preset_levels import config_with, select

PRESETS = {dyn_const.CONF_PRESET: {"1": {}, "4": {}}}
LINKED = {dyn_const.CONF_BASE_LINK_AREA: BLA}

# Area 3 is a room with one channel linked to BLA and one not. Area 6 has no
# channels, and area 7 is a time cover.
AREAS = {
    "a3": {
        dyn_const.CONF_TEMPLATE: dyn_const.CONF_ROOM,
        dyn_const.CONF_CHANNEL: {"1": LINKED, "2": {}},
    },
    "a6": PRESETS,
    "a7": {
        dyn_const.CONF_TEMPLATE: dyn_const.CONF_TIME_COVER,
        dyn_const.CONF_CHANNEL_COVER: 1,
        dyn_const.CONF_CHANNEL: {"1": {}},
    },
}


def report_packet(area, channel, preset):
    """Return the answer of a channel to "request preset", as on the bus."""
    message = [0x1C, area, preset - 1, 0x62, channel - 1, 0, 0xFF]
    message.append(DynetPacket.calc_sum(message))
    return DynetPacket(msg=message)


def test_report_has_its_channel():
    """Test that a preset report says which channel answered."""
    event = Dynalite.event_from_packet(report_packet(3, 2, 4))
    assert event.data[dyn_const.CONF_REPORT_CHANNEL] == 2
    assert event.data[dyn_const.CONF_PRESET] == 4
    assert event.data[dyn_const.CONF_ACTION] == dyn_const.CONF_ACTION_REPORT


@pytest.mark.asyncio
async def test_partly_reached_area_shows_no_preset(mock_gateway):
    """Test that an area whose channels are in different presets shows none.

    It shows a preset again once they are all in one, also when that comes from
    the base link area, which still sends the area no notification.
    """
    devices = await start(mock_gateway, config_with(**AREAS))
    room = devices["3_room_switch"]
    await select(mock_gateway, 3, 1)
    assert room.is_on
    ignore_callbacks(mock_gateway)
    packet = DynetPacket.select_area_preset_packet(BLA, 4, 0)
    await mock_gateway.receive(packet)
    assert not room.is_on
    assert current_preset(mock_gateway, 3) is None
    await mock_gateway.check_updates([room], True)
    await mock_gateway.check_notifications(
        [packet_notification(packet.raw_msg), preset_notification(BLA, 4)]
    )
    packet = DynetPacket.select_area_preset_packet(BLA, 1, 0)
    await mock_gateway.receive(packet)
    assert room.is_on
    assert current_preset(mock_gateway, 3) == 1
    await mock_gateway.check_updates([room], True)
    await mock_gateway.check_notifications(
        [packet_notification(packet.raw_msg), preset_notification(BLA, 1)]
    )


@pytest.mark.asyncio
async def test_own_select_brings_all_channels_together(mock_gateway):
    """Test that a preset of the area itself puts all its channels in it."""
    devices = await start(mock_gateway, config_with(**AREAS))
    await select(mock_gateway, BLA, 4)
    await select(mock_gateway, 3, 1)
    await select(mock_gateway, BLA, 4)
    assert current_preset(mock_gateway, 3) is None
    await select(mock_gateway, 3, 4)
    assert current_preset(mock_gateway, 3) == 4
    assert not devices["3_room_switch"].is_on
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_report_is_for_its_channel(mock_gateway):
    """Test that a report sets the preset of the channel that answered only."""
    devices = await start(mock_gateway, config_with(**AREAS))
    await select(mock_gateway, 3, 1)
    ignore_callbacks(mock_gateway)
    packet = report_packet(3, 2, 4)
    await mock_gateway.receive(packet)
    assert current_preset(mock_gateway, 3) is None
    assert not devices["3_room_switch"].is_on
    # The report is still passed on for the area, as the bus message is
    await mock_gateway.check_notifications(
        [packet_notification(packet.raw_msg), preset_notification(3, 4)]
    )
    await mock_gateway.receive(report_packet(3, 1, 4))
    assert current_preset(mock_gateway, 3) == 4
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_unknown_channels_do_not_count(mock_gateway):
    """Test that a channel whose preset is not known yet does not hold it back.

    At startup, only the query channel is asked for the preset.
    """
    devices = await start(mock_gateway, config_with(**AREAS))
    await mock_gateway.receive(report_packet(3, 1, 1))
    assert current_preset(mock_gateway, 3) == 1
    assert devices["3_room_switch"].is_on
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_area_zero_puts_everything_in_one_preset(mock_gateway):
    """Test that after area 0, every area shows its preset."""
    await start(mock_gateway, config_with(**AREAS))
    await select(mock_gateway, 3, 1)
    await select(mock_gateway, BLA, 4)
    await select(mock_gateway, 0, 4)
    for area in (3, 6, 7):
        assert current_preset(mock_gateway, area) == 4
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_areas_without_channels_and_covers(mock_gateway):
    """Test that an area without channels, and a time cover, follow the bus.

    A time cover's presets are moves, so its channel's preset does not count.
    """
    devices = await start(mock_gateway, config_with(**AREAS))
    await select(mock_gateway, 6, 4)
    assert devices["6_preset_4"].is_on
    await mock_gateway.receive(report_packet(7, 1, 2))
    await select(mock_gateway, 7, 1)
    assert current_preset(mock_gateway, 7) == 1
    ignore_callbacks(mock_gateway)
