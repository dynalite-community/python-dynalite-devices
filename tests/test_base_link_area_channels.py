"""Tests for channel commands that reach a channel through its base link area.

A load controller takes a channel level or stop sent to a channel's base link
area as one sent to its own area, for the channel with the same number. Some
controllers move all shutters this way, instead of with a preset.
"""

import asyncio

import pytest

import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.dynet import DynetPacket
from dynalite_devices_lib.timed_cover import Motion

from .test_base_link_area import BLA, LINKED_AREAS, config_with, start
from .test_compatibility import ignore_callbacks, sent
from .test_cover_base_link_area import AREA, closed, cover_config, motion

LINKED = ["2_channel_1", "3_channel_1"]
NOT_LINKED = ["2_channel_2", "3_channel_2", "5_channel_1"]


def raw(area, data_0, opcode, data_1, data_2=0):
    """Return a packet as a controller sends it, with its checksum."""
    message = [0x1C, area, data_0, opcode, data_1, data_2, 0xFF]
    return DynetPacket(msg=[*message, DynetPacket.calc_sum(message)])


def shutter_config(channel_cover=2):
    """Return a time cover on channel 2 that takes 1 s, linked to BLA."""
    return cover_config(channel_cover=channel_cover, **{dyn_const.CONF_DURATION: 1})


def levels(gateway, area_channels):
    """Return the levels of channels of the network, by 'area_channel_n'."""
    areas = gateway.dyn_dev.network.areas
    result = []
    for name in area_channels:
        area, _, channel = name.split("_")
        result.append(areas[int(area)].channels[int(channel)].level)
    return result


async def set_all(gateway, devices, level):
    """Give all the configured channels a level from their own area."""
    for name in LINKED + NOT_LINKED:
        area, _, channel = name.split("_")
        packet = DynetPacket.set_channel_level_packet(int(area), int(channel), level, 0)
        await gateway.receive(packet)
    assert all(devices[name].level == level for name in LINKED + NOT_LINKED)
    ignore_callbacks(gateway)


@pytest.mark.asyncio
async def test_shutters_down_and_up(mock_gateway):
    """Test that 0x81 levels on the base link area close and open the cover.

    The bytes are those of a controller's "all shutters" command: 0xFF is 0 %
    and 0x01 is 100 %, channel 2 in bank 0xFF.
    """
    devices = await start(mock_gateway, shutter_config())
    cover = devices[f"{AREA}_time_cover"]
    await closed(mock_gateway)
    await mock_gateway.receive(raw(BLA, 0x01, 0x81, 0xFF))
    assert motion(mock_gateway) == Motion.OPENING
    await asyncio.sleep(1.3)
    assert motion(mock_gateway) == Motion.STOPPED
    assert cover.current_cover_position == 100
    await mock_gateway.receive(raw(BLA, 0xFF, 0x81, 0xFF))
    assert cover.is_closing
    await asyncio.sleep(0.3)
    # A stop of the cover's channel, then of all channels, stops it
    for channel_byte in (1, 0xFF):
        await mock_gateway.receive(raw(BLA, 0xFF, 0x81, 0xFF))
        assert cover.is_closing
        await mock_gateway.receive(raw(BLA, channel_byte, 0x76, 0))
        assert motion(mock_gateway) == Motion.STOPPED
    assert 0 < cover.current_cover_position < 100
    assert await sent(mock_gateway) == []
    ignore_callbacks(mock_gateway)


@pytest.mark.parametrize(
    "config",
    [
        shutter_config(channel_cover=3),  # another channel
        shutter_config(channel_cover=0),  # no channel
        cover_config(bla=None, channel_cover=2),
        cover_config(bla=BLA + 1, channel_cover=2),
    ],
)
@pytest.mark.asyncio
async def test_cover_not_linked_stays(mock_gateway, config):
    """Test that a level for another channel or area does not move the cover."""
    await start(mock_gateway, config)
    await closed(mock_gateway)
    await mock_gateway.receive(raw(BLA, 0x01, 0x81, 0xFF))
    assert motion(mock_gateway) == Motion.STOPPED
    await mock_gateway.receive(raw(BLA, 0xFF, 0x76, 0))
    assert motion(mock_gateway) == Motion.STOPPED
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_channel_level_reaches_linked_channels(mock_gateway):
    """Test that a level sent to the base link area sets the linked channels.

    Only those with the same number: not the unlinked channel of the partly
    linked area, nor the one linked to another area.
    """
    devices = await start(mock_gateway, config_with(**LINKED_AREAS))
    await set_all(mock_gateway, devices, 0.0)
    await mock_gateway.receive(DynetPacket.set_channel_level_packet(BLA, 1, 0.6, 0))
    for name in LINKED:
        assert devices[name].level == pytest.approx(0.6, abs=0.01)
    assert levels(mock_gateway, LINKED) == [devices[name].level for name in LINKED]
    assert [devices[name].level for name in NOT_LINKED] == [0, 0, 0]
    assert levels(mock_gateway, NOT_LINKED) == [0, 0, 0]
    updated = {call[1][0] for call in mock_gateway.update_dev_func.mock_calls}
    assert {devices[name] for name in LINKED} <= updated
    assert not {devices[name] for name in NOT_LINKED} & updated
    # Channel 2 of area 2 is linked too, but channel 2 is not what was sent
    await mock_gateway.receive(DynetPacket.set_channel_level_packet(BLA, 2, 1, 0))
    assert devices["2_channel_2"].level == 1
    assert devices["3_channel_2"].level == 0
    assert await sent(mock_gateway) == []
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_channel_stop_reaches_linked_channels(mock_gateway):
    """Test that a stop sent to the base link area stops the linked channels."""
    devices = await start(mock_gateway, config_with(**LINKED_AREAS))
    await set_all(mock_gateway, devices, 0.0)
    await mock_gateway.receive(DynetPacket.stop_channel_fade_packet(BLA, 1))
    updated = {call[1][0] for call in mock_gateway.update_dev_func.mock_calls}
    assert {devices[name] for name in LINKED} <= updated
    assert not {devices[name] for name in NOT_LINKED} & updated
    ignore_callbacks(mock_gateway)
    # A stop of all channels reaches every channel linked to the area
    await mock_gateway.receive(raw(BLA, 0xFF, 0x76, 0))
    updated = {call[1][0] for call in mock_gateway.update_dev_func.mock_calls}
    linked = {devices[name] for name in [*LINKED, "2_channel_2"]}
    assert linked <= updated
    assert not {devices["3_channel_2"], devices["5_channel_1"]} & updated
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_report_does_not_reach_linked_channels(mock_gateway):
    """Test that a reported level of the base link area moves nothing else."""
    devices = await start(
        mock_gateway,
        config_with(
            **LINKED_AREAS, **{"a4": shutter_config()[dyn_const.CONF_AREA][str(AREA)]}
        ),
    )
    await set_all(mock_gateway, devices, 0.0)
    for channel in (1, 2):
        packet = DynetPacket.report_channel_level_packet(BLA, channel, 1, 0.5)
        await mock_gateway.receive(packet)
    assert [devices[name].level for name in LINKED + NOT_LINKED] == [0] * 5
    assert mock_gateway.dyn_dev.network.areas[4].cover.motion is Motion.STOPPED
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_own_command_to_linked_channel_stays_there(mock_gateway):
    """Test that setting a linked channel sends the same bytes and moves only it.

    The base link area and the other channels linked to it do not follow it.
    """
    devices = await start(mock_gateway, config_with(**LINKED_AREAS))
    await set_all(mock_gateway, devices, 0.0)
    await devices["2_channel_1"].async_turn_on()
    assert await sent(mock_gateway) == [
        DynetPacket.set_channel_level_packet(2, 1, 1, 0).msg.hex()
    ]
    assert devices["2_channel_1"].level == 1
    assert devices["3_channel_1"].level == 0
    assert levels(mock_gateway, ["3_channel_1"]) == [0]
    ignore_callbacks(mock_gateway)
