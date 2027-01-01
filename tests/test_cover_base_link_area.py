"""Tests for time covers that follow the presets sent to their base link area.

The load controller keeps the base link area of the cover's channels, which the
configuration of a time cover usually does not list, so it is set on the area.
"""

import asyncio
from unittest.mock import call

import pytest

from dynalite_devices_lib.config import DynaliteConfig
import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.dynet import DynetPacket
from dynalite_devices_lib.network import PresetRecalled
from dynalite_devices_lib.network_config import (
    AreaConfig,
    ChannelConfig,
    NetworkConfig,
    TimedCoverConfig,
)
from dynalite_devices_lib.timed_cover import Motion

from .common import packet_notification, preset_notification
from .test_base_link_area import BLA, linked_notification, start
from .test_compatibility import ignore_callbacks

AREA = 2
OPEN, CLOSE, STOP = 1, 2, 4


def cover_config(bla=BLA, channel_cover=3, **settings):
    """Return a configuration with a time cover in area 2."""
    area = {
        dyn_const.CONF_TEMPLATE: dyn_const.CONF_TIME_COVER,
        dyn_const.CONF_CHANNEL_COVER: channel_cover,
        dyn_const.CONF_DURATION: 10,
        **settings,
    }
    if bla is not None:
        area[dyn_const.CONF_BASE_LINK_AREA] = bla
    return {
        dyn_const.CONF_ACTIVE: dyn_const.ACTIVE_OFF,
        dyn_const.CONF_POLL_TIMER: 0.05,
        dyn_const.CONF_AREA: {str(AREA): area},
    }


def motion(gateway):
    """Return how the cover of area 2 moves."""
    return gateway.dyn_dev.network.areas[AREA].cover.motion


async def closed(gateway):
    """Start with the cover closed, as its own area reported it."""
    await gateway.receive(DynetPacket.report_area_preset_packet(AREA, CLOSE))
    assert motion(gateway) == Motion.STOPPED
    assert gateway.dyn_dev.network.areas[AREA].cover.position == 0
    ignore_callbacks(gateway)


@pytest.mark.parametrize("channel_cover", [3, 0])
@pytest.mark.asyncio
async def test_base_link_area_moves_cover(mock_gateway, channel_cover):
    """Test that open, stop and close in the base link area move the cover.

    With or without a channel for the cover.
    """
    devices = await start(mock_gateway, cover_config(channel_cover=channel_cover))
    cover = devices[f"{AREA}_time_cover"]
    await closed(mock_gateway)
    recalled = []
    mock_gateway.dyn_dev.network.subscribe_presets(recalled.append)
    for preset, moving in ((OPEN, Motion.OPENING), (STOP, Motion.STOPPED)):
        packet = DynetPacket.select_area_preset_packet(BLA, preset, 0)
        await mock_gateway.receive(packet)
        assert motion(mock_gateway) == moving
        assert mock_gateway.notification_func.mock_calls == [
            call(packet_notification(packet.raw_msg)),
            call(preset_notification(BLA, preset)),
            call(linked_notification(AREA, preset)),
        ]
        await asyncio.sleep(2)
        ignore_callbacks(mock_gateway)
    assert 0 < cover.current_cover_position < 100
    await mock_gateway.receive(DynetPacket.select_area_preset_packet(BLA, CLOSE, 0))
    assert motion(mock_gateway) == Motion.CLOSING
    assert cover.is_closing
    await asyncio.sleep(10)
    assert cover.is_closed
    assert recalled[:2] == [
        PresetRecalled(area=BLA, preset=OPEN),
        PresetRecalled(area=AREA, preset=OPEN, source_area=BLA),
    ]
    assert mock_gateway.dyn_dev.network.areas[AREA].current_preset.number == CLOSE
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_cover_without_base_link_area_stays(mock_gateway):
    """Test that without the setting, a preset of another area moves nothing."""
    await start(mock_gateway, cover_config(bla=None))
    await closed(mock_gateway)
    packet = DynetPacket.select_area_preset_packet(BLA, OPEN, 0)
    await mock_gateway.receive(packet)
    assert motion(mock_gateway) == Motion.STOPPED
    await mock_gateway.check_notifications(
        [packet_notification(packet.raw_msg), preset_notification(BLA, OPEN)]
    )


@pytest.mark.asyncio
async def test_other_base_link_area_moves_nothing(mock_gateway):
    """Test that a preset of another area than the cover's base link area does not."""
    await start(mock_gateway, cover_config(bla=BLA + 1))
    await closed(mock_gateway)
    await mock_gateway.receive(DynetPacket.select_area_preset_packet(BLA, OPEN, 0))
    assert motion(mock_gateway) == Motion.STOPPED
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_report_does_not_move_cover(mock_gateway):
    """Test that a reported preset of the base link area moves no cover."""
    await start(mock_gateway, cover_config())
    await closed(mock_gateway)
    packet = DynetPacket.report_area_preset_packet(BLA, OPEN)
    await mock_gateway.receive(packet)
    assert motion(mock_gateway) == Motion.STOPPED
    await mock_gateway.check_notifications(
        [packet_notification(packet.raw_msg), preset_notification(BLA, OPEN)]
    )


@pytest.mark.parametrize("bla", [BLA, None])
@pytest.mark.asyncio
async def test_area_zero_moves_cover(mock_gateway, bla):
    """Test that a preset of area 0 moves a cover, base link area or not."""
    await start(mock_gateway, cover_config(bla=bla))
    await closed(mock_gateway)
    packet = DynetPacket.select_area_preset_packet(0, OPEN, 0)
    await mock_gateway.receive(packet)
    assert motion(mock_gateway) == Motion.OPENING
    await mock_gateway.check_notifications(
        [
            packet_notification(packet.raw_msg),
            preset_notification(0, OPEN),
            linked_notification(AREA, OPEN, 0),
        ]
    )
    await asyncio.sleep(10)
    assert motion(mock_gateway) == Motion.STOPPED
    ignore_callbacks(mock_gateway)


@pytest.mark.parametrize("bla", [None, BLA])
def test_no_extra_entity(mock_gateway, bla):
    """Test that the setting adds no entity: the cover's channel stays hidden."""
    mock_gateway.dyn_dev.configure(cover_config(bla=bla))
    devices = mock_gateway.new_dev_func.mock_calls[0][1][0]
    assert [device.unique_id for device in devices] == [
        f"dynalite_area_{AREA}_time_cover"
    ]
    assert mock_gateway.dyn_dev._added_channels[AREA][3].hidden


@pytest.mark.parametrize(
    ("value", "result"), [(BLA, BLA), (str(BLA), BLA), ("0x61", 97), (255, 255)]
)
def test_cover_base_link_area_config(value, result):
    """Test the values a time cover's base link area can have."""
    config = DynaliteConfig(cover_config(bla=value))
    area = config.area[AREA]
    assert area[dyn_const.CONF_BASE_LINK_AREA] == result
    # The cover's channel is still added the same way
    assert area[dyn_const.CONF_CHANNEL][3][dyn_const.CONF_HIDDEN_ENTITY]


def test_cover_base_link_area_config_default():
    """Test that a time cover has no base link area unless it is set."""
    area = DynaliteConfig(cover_config(bla=None)).area[AREA]
    assert dyn_const.CONF_BASE_LINK_AREA not in area


def test_base_link_area_only_for_cover():
    """Test that the area setting is only read for a time cover."""
    config = DynaliteConfig(
        {dyn_const.CONF_AREA: {"2": {dyn_const.CONF_BASE_LINK_AREA: BLA}}}
    )
    assert dyn_const.CONF_BASE_LINK_AREA not in config.area[AREA]


@pytest.mark.parametrize("value", [0, 256, -1, "x", 97.5])
def test_cover_base_link_area_config_invalid(value):
    """Test that area 0, which is all areas, and non-areas are refused."""
    with pytest.raises(ValueError):
        DynaliteConfig(cover_config(bla=value))


@pytest.mark.parametrize("value", [0, 256])
def test_typed_cover_base_link_area_invalid(value):
    """Test that the typed configuration refuses the same values."""
    with pytest.raises(ValueError):
        TimedCoverConfig(base_link_area=value)


def test_typed_cover_base_link_area():
    """Test that the typed configuration gives the same settings."""
    for bla in (BLA, None):
        network = NetworkConfig(
            areas={
                AREA: AreaConfig(
                    cover=TimedCoverConfig(channel=3, base_link_area=bla),
                    channels={5: ChannelConfig()},
                )
            }
        )
        area = DynaliteConfig.from_network(network, {}).area[AREA]
        assert area.get(dyn_const.CONF_BASE_LINK_AREA) == bla


@pytest.mark.asyncio
async def test_typed_cover_follows_base_link_area(mock_gateway):
    """Test that a cover from the typed configuration follows its base link area."""
    network = NetworkConfig(
        areas={AREA: AreaConfig(cover=TimedCoverConfig(base_link_area=BLA))},
        cover_interval=0.05,
    )
    mock_gateway.dyn_dev.network.configure(network)
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    await closed(mock_gateway)
    await mock_gateway.receive(DynetPacket.select_area_preset_packet(BLA, OPEN, 0))
    assert motion(mock_gateway) == Motion.OPENING
    await asyncio.sleep(60)
    ignore_callbacks(mock_gateway)
