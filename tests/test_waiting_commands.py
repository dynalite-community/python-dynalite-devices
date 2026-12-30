"""Tests for commands of the typed API that wait until they are sent."""

import asyncio
from unittest.mock import patch

import pytest

import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.dynet import DynetPacket
from dynalite_devices_lib.network import NotConnectedError
from dynalite_devices_lib.timed_cover import Motion

from .common import hold_packets, release_packets, waiting_packets

AREAS = {
    "1": {
        dyn_const.CONF_NO_DEFAULT: True,
        dyn_const.CONF_PRESET: {"1": {}, "4": {}},
        dyn_const.CONF_CHANNEL: {"1": {}},
    }
}
BLIND = {"2": {dyn_const.CONF_TEMPLATE: dyn_const.CONF_TIME_COVER}}


async def start(mock_gateway, areas, active=False):
    """Connect, and return the network."""
    mock_gateway.dyn_dev.configure(
        {dyn_const.CONF_ACTIVE: active, dyn_const.CONF_AREA: areas}
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await asyncio.sleep(0.01)
    mock_gateway.reset()
    return mock_gateway.dyn_dev.network


def forget_calls(mock_gateway):
    """Forget what the application was told."""
    mock_gateway.update_dev_func.reset_mock()
    mock_gateway.notification_func.reset_mock()


@pytest.mark.asyncio
async def test_state_follows_when_sent(mock_gateway):
    """Test that a command changes the state when it is sent, not before."""
    area = (await start(mock_gateway, AREAS)).areas[1]
    hold_packets(mock_gateway)
    commands = [
        asyncio.create_task(area.recall_preset(1)),
        asyncio.create_task(area.channels[1].set_level(0.5)),
    ]
    await asyncio.sleep(1)
    assert len(waiting_packets(mock_gateway)) == 2
    assert (area.current_preset, area.channels[1].level) == (None, None)
    release_packets(mock_gateway)
    await asyncio.gather(*commands)
    assert area.current_preset.number == 1
    assert area.channels[1].level == pytest.approx(0.5, abs=0.01)
    mock_gateway.reset()
    forget_calls(mock_gateway)


@pytest.mark.asyncio
async def test_failed_command_changes_nothing(mock_gateway):
    """Test a connection that is lost for too long, also with active off."""
    network = await start(mock_gateway, AREAS | BLIND)
    area, cover = network.areas[1], network.areas[2].cover
    await area.recall_preset(4)
    await area.channels[1].set_level(0)
    cover.restore(0.5)
    hold_packets(mock_gateway)
    commands = [
        asyncio.create_task(command)
        for command in (
            area.recall_preset(1),
            area.channels[1].set_level(1),
            cover.open(),
            network.request_preset(1),
            network.request_level(1, 1),
        )
    ]
    await asyncio.sleep(1)
    with patch("dynalite_devices_lib.dynalite.CONNECTION_RETRY_DELAY", 12):
        started = asyncio.get_running_loop().time()
        await mock_gateway.shutdown()
        results = await asyncio.gather(*commands, return_exceptions=True)
        assert [type(result) for result in results] == [NotConnectedError] * 5
        # 10 s since they were given
        waited = asyncio.get_running_loop().time() - started
        assert waited == pytest.approx(9, abs=0.1)
        assert area.current_preset.number == 4
        assert area.channels[1].level == 0
        assert (cover.position, cover.motion) == (0.5, Motion.STOPPED)
        mock_gateway.reset()
        mock_gateway.dyn_dev._dynalite.scheduler.delay = 0
        await mock_gateway.async_setup_server()
        await asyncio.sleep(5)
    # The areas are asked for their state, and nothing else is sent
    await mock_gateway.check_writes(
        [
            DynetPacket.request_area_preset_packet(1, 1),
            DynetPacket.request_channel_level_packet(1, 1),
            DynetPacket.request_area_preset_packet(2, 1),
        ]
    )
    forget_calls(mock_gateway)


@pytest.mark.asyncio
async def test_command_survives_a_short_disconnect(mock_gateway):
    """Test that a command is sent when the connection is back in time."""
    area = (await start(mock_gateway, AREAS)).areas[1]
    hold_packets(mock_gateway)
    command = asyncio.create_task(area.recall_preset(1))
    await asyncio.sleep(1)
    with patch("dynalite_devices_lib.dynalite.CONNECTION_RETRY_DELAY", 3):
        await mock_gateway.shutdown()
        await asyncio.sleep(1)
        mock_gateway.dyn_dev._dynalite.scheduler.delay = 0
        await mock_gateway.async_setup_server()
        await command
    assert area.current_preset.number == 1
    await mock_gateway.check_single_write(
        DynetPacket.select_area_preset_packet(1, 1, 0)
    )
    forget_calls(mock_gateway)


@pytest.mark.asyncio
async def test_command_when_closing(mock_gateway):
    """Test that a command that waits fails when the application disconnects."""
    area = (await start(mock_gateway, AREAS)).areas[1]
    hold_packets(mock_gateway)
    command = asyncio.create_task(area.recall_preset(1))
    await asyncio.sleep(0.1)
    await mock_gateway.dyn_dev.async_reset()
    with pytest.raises(NotConnectedError):
        await command
    forget_calls(mock_gateway)


@pytest.mark.asyncio
async def test_requests(mock_gateway):
    """Test asking for states, also of an area that is not configured."""
    network = await start(mock_gateway, AREAS)
    recalled = []
    network.subscribe_presets(recalled.append)
    await network.request_preset(1)
    await network.request_preset(9)
    await network.request_level(1, 1)
    await mock_gateway.check_writes(
        [
            DynetPacket.request_area_preset_packet(1, 1),
            DynetPacket.request_area_preset_packet(9, 1),
            DynetPacket.request_channel_level_packet(1, 1),
        ]
    )
    await mock_gateway.receive(DynetPacket.report_area_preset_packet(9, 4))
    await mock_gateway.receive(DynetPacket.report_channel_level_packet(1, 1, 1, 1))
    assert [(preset.area, preset.reported) for preset in recalled] == [(9, True)]
    assert network.areas[1].channels[1].level == 1
    with pytest.raises(ValueError, match="does not fit"):
        await network.request_preset(300)
    await mock_gateway.dyn_dev.async_reset()
    for request in (network.request_preset(1), network.request_level(1, 1)):
        with pytest.raises(NotConnectedError):
            await request
    forget_calls(mock_gateway)


@pytest.mark.asyncio
async def test_stop_fails_when_disconnected_too_long(mock_gateway):
    """Test that a cover that could not be stopped moves on to its end."""
    cover = (await start(mock_gateway, BLIND)).areas[2].cover
    cover.restore(0.0)
    move = asyncio.create_task(cover.set_position(0.5))  # of 60 s
    await asyncio.sleep(20)
    with patch("dynalite_devices_lib.dynalite.CONNECTION_RETRY_DELAY", 60):
        await mock_gateway.shutdown()
        with pytest.raises(NotConnectedError):
            await move
        assert cover.motion is Motion.OPENING
        await asyncio.sleep(25)
        assert (cover.motion, cover.position) == (Motion.STOPPED, 1.0)
        await mock_gateway.async_setup_server()
    mock_gateway.reset()
    forget_calls(mock_gateway)


@pytest.mark.asyncio
async def test_commands_first_after_start(mock_gateway_with_delay):
    """Test that start-up queries don't hold up a command, or undo it."""
    gateway = mock_gateway_with_delay
    areas = {str(area): {dyn_const.CONF_NO_DEFAULT: True} for area in range(1, 51)}
    gateway.dyn_dev.configure(
        {dyn_const.CONF_ACTIVE: dyn_const.ACTIVE_INIT, dyn_const.CONF_AREA: areas}
    )
    assert await gateway.async_setup_dyn_dev()
    await asyncio.sleep(1)
    area = gateway.dyn_dev.network.areas[1]
    gateway.reset()
    started = asyncio.get_running_loop().time()
    await area.recall_preset(1)
    assert asyncio.get_running_loop().time() - started <= 0.21
    # The answer from before it
    await gateway.receive(DynetPacket.report_area_preset_packet(1, 4))
    assert area.current_preset.number == 1
    await asyncio.sleep(12)
    asked = [gateway.in_buffer[i + 1] for i in range(8, len(gateway.in_buffer), 8)]
    assert asked == list(range(asked[0], 51))
    gateway.reset()
    forget_calls(gateway)
