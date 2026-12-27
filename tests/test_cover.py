"""Tests for Dynalite coverss."""

import asyncio
from unittest.mock import patch

import pytest

import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.dynet import DynetPacket

from .common import packet_notification, preset_notification


@pytest.mark.asyncio
async def test_cover_no_tilt(mock_gateway):
    """Test basic cover functionality."""
    name = "NAME"
    [
        channel_device,
        open_device,
        close_device,
        stop_device,
        cover_device,
    ] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_POLL_TIMER: 0.05,
            dyn_const.CONF_AREA: {
                "1": {
                    dyn_const.CONF_NAME: name,
                    dyn_const.CONF_TEMPLATE: dyn_const.CONF_TIME_COVER,
                    dyn_const.CONF_DURATION: 0.5,
                    dyn_const.CONF_OPEN_PRESET: 1,
                    dyn_const.CONF_CLOSE_PRESET: 2,
                    dyn_const.CONF_STOP_PRESET: 3,
                    dyn_const.CONF_CHANNEL_COVER: 4,
                    dyn_const.CONF_CHANNEL: {"4": {}},
                    dyn_const.CONF_PRESET: {"1": {}, "2": {}, "3": {}},
                }
            },
        },
        5,
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    assert channel_device.category == "light"
    assert open_device.category == "switch"
    assert close_device.category == "switch"
    assert stop_device.category == "switch"
    assert cover_device.category == "cover"
    assert cover_device.name == name
    assert cover_device.unique_id == "dynalite_area_1_time_cover"
    assert cover_device.available
    assert cover_device.area_name == name
    assert cover_device.get_master_area == name
    assert not cover_device.has_tilt
    assert cover_device.device_class == dyn_const.DEFAULT_COVER_CLASS
    # Initialize to closed - otherwise it takes the first one as the init status
    packet_to_send = DynetPacket.report_area_preset_packet(1, 2)
    await mock_gateway.receive(packet_to_send)
    await mock_gateway.check_updates(
        [open_device, close_device, stop_device, cover_device], True
    )
    await mock_gateway.check_notifications(
        [packet_notification(packet_to_send.raw_msg), preset_notification(1, 2)]
    )
    # It is closed. Let's open
    assert cover_device.is_closed
    await cover_device.async_open_cover()
    await mock_gateway.check_updates(
        [open_device, close_device, stop_device, cover_device], True
    )
    await mock_gateway.check_single_write(
        DynetPacket.select_area_preset_packet(1, 1, 0)
    )
    await mock_gateway.check_notifications([preset_notification(1, 1)])
    assert open_device.is_on
    assert not close_device.is_on
    assert not stop_device.is_on
    await asyncio.sleep(0.25)
    assert cover_device.is_opening
    assert 40 < cover_device.current_cover_position < 60
    await asyncio.sleep(0.4)
    assert (
        not cover_device.is_closed
        and not cover_device.is_opening
        and not cover_device.is_closing
    )
    assert cover_device.current_cover_position == 100
    await mock_gateway.check_updates([cover_device], True)
    # It is open. Now let's close
    await cover_device.async_close_cover()
    await mock_gateway.check_updates(
        [open_device, close_device, stop_device, cover_device], True
    )
    await mock_gateway.check_single_write(
        DynetPacket.select_area_preset_packet(1, 2, 0)
    )
    await mock_gateway.check_notifications([preset_notification(1, 2)])
    assert close_device.is_on
    assert not open_device.is_on
    assert not stop_device.is_on
    await asyncio.sleep(0.25)
    await mock_gateway.check_updates([cover_device], True)
    assert cover_device.is_closing
    assert 40 < cover_device.current_cover_position < 60
    # Stop halfway
    await cover_device.async_stop_cover()
    await mock_gateway.check_updates(
        [open_device, close_device, stop_device, cover_device], True
    )
    await mock_gateway.check_single_write(
        DynetPacket.select_area_preset_packet(1, 3, 0)
    )
    await mock_gateway.check_notifications([preset_notification(1, 3)])
    assert stop_device.is_on
    assert not open_device.is_on
    assert not close_device.is_on
    assert (
        not cover_device.is_closed
        and not cover_device.is_opening
        and not cover_device.is_closing
    )
    # And continue to full close
    await cover_device.async_close_cover()
    await mock_gateway.check_updates(
        [open_device, close_device, stop_device, cover_device], True
    )
    await mock_gateway.check_single_write(
        DynetPacket.select_area_preset_packet(1, 2, 0)
    )
    await mock_gateway.check_notifications([preset_notification(1, 2)])
    await asyncio.sleep(0.4)
    await mock_gateway.check_updates([cover_device], True)
    assert cover_device.is_closed
    assert cover_device.current_cover_position == 0
    # Now open it half-way
    await cover_device.async_set_cover_position(position=50)
    await mock_gateway.check_updates(
        [open_device, close_device, stop_device, cover_device], True
    )
    await mock_gateway.check_notifications(
        [
            preset_notification(1, 1),
            preset_notification(1, 3),
            preset_notification(1, 3),
        ]
    )
    assert (
        not cover_device.is_closed
        and not cover_device.is_opening
        and not cover_device.is_closing
    )
    assert 40 < cover_device.current_cover_position < 60
    await cover_device.async_set_cover_position(position=25)
    await mock_gateway.check_updates(
        [open_device, close_device, stop_device, cover_device], True
    )
    await mock_gateway.check_notifications(
        [
            preset_notification(1, 2),
            preset_notification(1, 3),
            preset_notification(1, 3),
        ]
    )
    assert (
        not cover_device.is_closed
        and not cover_device.is_opening
        and not cover_device.is_closing
    )
    assert 15 < cover_device.current_cover_position < 35
    await cover_device.async_open_cover()
    await mock_gateway.check_updates(
        [open_device, close_device, stop_device, cover_device], True
    )
    await mock_gateway.check_notifications([preset_notification(1, 1)])
    assert cover_device.is_opening
    mock_gateway.reset()
    await cover_device.async_set_cover_position(
        position=cover_device.current_cover_position
    )
    await mock_gateway.check_updates(
        [open_device, close_device, stop_device, cover_device], True
    )
    await mock_gateway.check_notifications([preset_notification(1, 3)])
    await mock_gateway.check_single_write(
        DynetPacket.select_area_preset_packet(1, 3, 0)
    )
    assert (
        not cover_device.is_closed
        and not cover_device.is_opening
        and not cover_device.is_closing
    )
    # Now send commands
    packet_to_send = DynetPacket.report_area_preset_packet(1, 1)
    await mock_gateway.receive(packet_to_send)
    await mock_gateway.check_updates(
        [open_device, close_device, stop_device, cover_device], True
    )
    await mock_gateway.check_notifications(
        [packet_notification(packet_to_send.raw_msg), preset_notification(1, 1)]
    )
    assert cover_device.is_opening
    packet_to_send = DynetPacket.report_area_preset_packet(1, 2)
    await mock_gateway.receive(packet_to_send)
    await mock_gateway.check_updates(
        [open_device, close_device, stop_device, cover_device], True
    )
    await mock_gateway.check_notifications(
        [packet_notification(packet_to_send.raw_msg), preset_notification(1, 2)]
    )
    assert cover_device.is_closing
    packet_to_send = DynetPacket.report_area_preset_packet(1, 3)
    await mock_gateway.receive(packet_to_send)
    await mock_gateway.check_updates(
        [open_device, close_device, stop_device, cover_device], True
    )
    await mock_gateway.check_notifications(
        [packet_notification(packet_to_send.raw_msg), preset_notification(1, 3)]
    )
    assert not cover_device.is_closing and not cover_device.is_opening
    packet_to_send = DynetPacket.report_area_preset_packet(1, 1)
    await mock_gateway.receive(packet_to_send)
    await mock_gateway.check_updates(
        [open_device, close_device, stop_device, cover_device], True
    )
    await mock_gateway.check_notifications(
        [packet_notification(packet_to_send.raw_msg), preset_notification(1, 1)]
    )
    await asyncio.sleep(0.3)
    await mock_gateway.check_updates([cover_device], True)
    packet_to_send = DynetPacket.report_channel_level_packet(1, 4, 0, 1)
    await mock_gateway.receive(packet_to_send)
    await mock_gateway.check_updates([cover_device, channel_device], True)
    await mock_gateway.check_notifications(
        [packet_notification(packet_to_send.raw_msg)]
    )
    assert cover_device.is_closing
    await asyncio.sleep(0.01)
    # Open and then stop with channel
    packet_to_send = DynetPacket.report_channel_level_packet(1, 4, 1, 0)
    await mock_gateway.receive(packet_to_send)
    await mock_gateway.check_updates([cover_device, channel_device], True)
    await mock_gateway.check_notifications(
        [packet_notification(packet_to_send.raw_msg)]
    )
    assert cover_device.is_opening
    packet_to_send = DynetPacket.stop_channel_fade_packet(1, 4)
    await mock_gateway.receive(packet_to_send)
    await mock_gateway.check_updates([cover_device, channel_device], True)
    await mock_gateway.check_notifications(
        [packet_notification(packet_to_send.raw_msg)]
    )
    assert not cover_device.is_opening
    assert not cover_device.is_closing
    # Open and then stop with area (channel=0xff)
    packet_to_send = DynetPacket.report_channel_level_packet(1, 4, 0, 1)
    await mock_gateway.receive(packet_to_send)
    await mock_gateway.check_updates([cover_device, channel_device], True)
    await mock_gateway.check_notifications(
        [packet_notification(packet_to_send.raw_msg)]
    )
    await asyncio.sleep(0.1)
    packet_to_send = DynetPacket.report_channel_level_packet(1, 4, 1, 0)
    await mock_gateway.receive(packet_to_send)
    await mock_gateway.check_updates([cover_device, channel_device], True)
    await mock_gateway.check_notifications(
        [packet_notification(packet_to_send.raw_msg)]
    )
    assert cover_device.is_opening
    packet_to_send = DynetPacket.stop_channel_fade_packet(1, 256)
    await mock_gateway.receive(packet_to_send)
    await mock_gateway.check_updates([cover_device, channel_device], True)
    await mock_gateway.check_notifications(
        [packet_notification(packet_to_send.raw_msg)]
    )
    assert not cover_device.is_opening
    assert not cover_device.is_closing
    cover_device.init_level(50)
    assert cover_device.current_cover_position == 50
    cover_device.init_level(0)
    assert cover_device.is_closed
    with pytest.raises(ValueError):
        cover_device.init_level(-1)
    with pytest.raises(ValueError):
        cover_device.init_level(101)


@pytest.mark.asyncio
async def test_cover_with_tilt(mock_gateway):
    """Test the cover tilt functionality."""
    name = "NAME"
    [cover_device] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_POLL_TIMER: 0.05,
            dyn_const.CONF_AREA: {
                "1": {
                    dyn_const.CONF_NAME: name,
                    dyn_const.CONF_TEMPLATE: dyn_const.CONF_TIME_COVER,
                    dyn_const.CONF_DEVICE_CLASS: "blind",
                    dyn_const.CONF_DURATION: 0.5,
                    dyn_const.CONF_TILT_TIME: 0.25,
                    dyn_const.CONF_OPEN_PRESET: 1,
                    dyn_const.CONF_CLOSE_PRESET: 2,
                    dyn_const.CONF_STOP_PRESET: 3,
                    dyn_const.CONF_CHANNEL_COVER: 4,
                }
            },
        }
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    assert cover_device.category == "cover"
    assert cover_device.device_class == "blind"
    assert cover_device.has_tilt
    # Initialize to closed - otherwise it takes the first one as the init status
    packet_to_send = DynetPacket.report_area_preset_packet(1, 2)
    await mock_gateway.receive(packet_to_send)
    await mock_gateway.check_updates([cover_device], True)
    await mock_gateway.check_notifications(
        [packet_notification(packet_to_send.raw_msg), preset_notification(1, 2)]
    )
    # It is closed. Let's open
    assert cover_device.is_closed
    assert cover_device.current_cover_tilt_position == 0
    asyncio.create_task(cover_device.async_open_cover_tilt())
    await mock_gateway.check_single_write(
        DynetPacket.select_area_preset_packet(1, 1, 0)
    )
    await mock_gateway.check_updates([cover_device], True)
    await mock_gateway.check_notifications([preset_notification(1, 1)])
    await asyncio.sleep(0.125)
    await mock_gateway.check_updates([cover_device], True)
    assert cover_device.is_opening
    assert 30 < cover_device.current_cover_tilt_position < 70
    # Stop halfway
    await cover_device.async_stop_cover_tilt()
    await mock_gateway.check_updates([cover_device], True)
    await mock_gateway.check_single_write(
        DynetPacket.select_area_preset_packet(1, 3, 0)
    )
    await mock_gateway.check_notifications([preset_notification(1, 3)])
    await cover_device.async_open_cover_tilt()
    await mock_gateway.check_notifications(
        [
            preset_notification(1, 1),
            preset_notification(1, 3),
            preset_notification(1, 3),
        ]
    )
    await mock_gateway.check_updates([cover_device], True)
    assert cover_device.current_cover_tilt_position == 100
    assert 30 < cover_device.current_cover_position < 70
    assert (
        not cover_device.is_closed
        and not cover_device.is_opening
        and not cover_device.is_closing
    )
    await asyncio.sleep(0.1)
    mock_gateway.reset()
    asyncio.create_task(cover_device.async_open_cover_tilt())
    await mock_gateway.check_writes([])
    # It is open. Now let's close
    mock_gateway.reset()
    asyncio.create_task(cover_device.async_close_cover_tilt())
    await mock_gateway.check_updates([cover_device], True)
    await mock_gateway.check_single_write(
        DynetPacket.select_area_preset_packet(1, 2, 0)
    )
    await mock_gateway.check_notifications([preset_notification(1, 2)])
    await asyncio.sleep(0.125)
    await mock_gateway.check_updates([cover_device], True)
    assert cover_device.is_closing
    assert 30 < cover_device.current_cover_tilt_position < 70
    # Stop halfway
    await cover_device.async_stop_cover_tilt()
    await mock_gateway.check_updates([cover_device], True)
    await mock_gateway.check_single_write(
        DynetPacket.select_area_preset_packet(1, 3, 0)
    )
    await mock_gateway.check_notifications([preset_notification(1, 3)])
    assert 30 < cover_device.current_cover_tilt_position < 70
    assert (
        not cover_device.is_closed
        and not cover_device.is_opening
        and not cover_device.is_closing
    )
    # And continue to full close
    await cover_device.async_close_cover()
    await mock_gateway.check_updates([cover_device], True)
    await mock_gateway.check_single_write(
        DynetPacket.select_area_preset_packet(1, 2, 0)
    )
    await mock_gateway.check_notifications([preset_notification(1, 2)])
    await asyncio.sleep(0.6)
    await mock_gateway.check_updates([cover_device], True)
    assert cover_device.is_closed
    assert cover_device.current_cover_tilt_position == 0
    mock_gateway.reset()
    asyncio.create_task(cover_device.async_close_cover_tilt())
    await mock_gateway.check_updates([])
    await mock_gateway.check_writes([])
    # Now open it half-way
    await cover_device.async_set_cover_tilt_position(tilt_position=50)
    await mock_gateway.check_notifications(
        [
            preset_notification(1, 1),
            preset_notification(1, 3),
            preset_notification(1, 3),
        ]
    )
    await mock_gateway.check_updates([cover_device], True)
    await asyncio.sleep(0.3)
    await mock_gateway.check_updates([])
    assert (
        not cover_device.is_closed
        and not cover_device.is_opening
        and not cover_device.is_closing
    )
    assert 30 < cover_device.current_cover_tilt_position < 70


@pytest.mark.asyncio
async def test_cover_no_channel(mock_gateway):
    """Test a cover without an associated channel."""
    name = "NAME"
    [cover_device] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_POLL_TIMER: 0.05,
            dyn_const.CONF_AREA: {
                "1": {
                    dyn_const.CONF_NAME: name,
                    dyn_const.CONF_TEMPLATE: dyn_const.CONF_TIME_COVER,
                    dyn_const.CONF_DURATION: 0.5,
                    dyn_const.CONF_OPEN_PRESET: 1,
                    dyn_const.CONF_CLOSE_PRESET: 2,
                    dyn_const.CONF_STOP_PRESET: 3,
                }
            },
        }
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    assert cover_device.category == "cover"
    # Initialize to closed - otherwise it takes the first one as the init status
    packet_to_send = DynetPacket.report_area_preset_packet(1, 2)
    await mock_gateway.receive(packet_to_send)
    await mock_gateway.check_updates([cover_device], True)
    await mock_gateway.check_notifications(
        [packet_notification(packet_to_send.raw_msg), preset_notification(1, 2)]
    )
    # It is closed. Let's open
    assert cover_device.is_closed
    await cover_device.async_open_cover()
    await mock_gateway.check_single_write(
        DynetPacket.select_area_preset_packet(1, 1, 0)
    )
    await mock_gateway.check_updates([cover_device], True)
    await mock_gateway.check_notifications([preset_notification(1, 1)])
    await asyncio.sleep(0.25)
    await mock_gateway.check_updates([cover_device], True)
    assert cover_device.is_opening
    assert 40 < cover_device.current_cover_position < 60
    await asyncio.sleep(0.4)
    await mock_gateway.check_updates([cover_device], True)
    assert (
        not cover_device.is_closed
        and not cover_device.is_opening
        and not cover_device.is_closing
    )
    assert cover_device.current_cover_position == 100


@pytest.mark.asyncio
@pytest.mark.parametrize(("preset", "position"), [(1, 100), (2, 0)])
async def test_cover_moving_while_reconnecting(mock_gateway, preset, position):
    """Test a reconnect while a cover with a channel is opening.

    The position goes on if it still opens, and turns around if it was closed.
    """
    devices = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: dyn_const.ACTIVE_INIT,
            dyn_const.CONF_POLL_TIMER: 0.05,
            dyn_const.CONF_AREA: {
                "1": {
                    dyn_const.CONF_TEMPLATE: dyn_const.CONF_TIME_COVER,
                    dyn_const.CONF_DURATION: 1,
                    dyn_const.CONF_OPEN_PRESET: 1,
                    dyn_const.CONF_CLOSE_PRESET: 2,
                    dyn_const.CONF_STOP_PRESET: 3,
                    dyn_const.CONF_CHANNEL_COVER: 4,
                    dyn_const.CONF_CHANNEL: {"4": {}, "5": {}},
                    dyn_const.CONF_PRESET: {"1": {}, "2": {}, "3": {}},
                }
            },
        },
        6,
    )
    [cover] = [device for device in devices if device.category == "cover"]
    assert await mock_gateway.async_setup_dyn_dev()
    assert await mock_gateway.answer_preset_queries({1: 2}) == [1]
    await cover.async_open_cover()
    await asyncio.sleep(0.2)
    mock_gateway.reset()
    with patch("dynalite_devices_lib.dynalite.CONNECTION_RETRY_DELAY", 0.1):
        await mock_gateway.shutdown()
        await asyncio.sleep(0.05)
        await mock_gateway.async_setup_server()
        await asyncio.sleep(0.2)
    received = bytes(mock_gateway.in_buffer)
    for channel, asked in ((4, False), (5, True)):
        query = DynetPacket.request_channel_level_packet(1, channel).msg
        assert (query in received) == asked
    assert await mock_gateway.answer_preset_queries({1: preset}) == [1]
    assert cover.is_opening == (preset == 1)
    await asyncio.sleep(1.2)
    assert cover.current_cover_position == position
    mock_gateway.update_dev_func.reset_mock()
    mock_gateway.notification_func.reset_mock()
