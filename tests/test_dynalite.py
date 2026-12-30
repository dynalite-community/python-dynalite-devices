"""Tests for DynaliteDevices."""

import asyncio
import errno
import socket
from unittest.mock import Mock, patch

import pytest
import pytest_asyncio

import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.dynet import DynetPacket, dynet2_checksum
from dynalite_devices_lib.opcodes import SyncType

from .common import packet_notification, preset_notification


@pytest.mark.asyncio
async def test_dynalite_disconnection(mock_gateway):
    """Test a network disconnection."""
    devices = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {
                "1": {dyn_const.CONF_CHANNEL: {"1": {}, "2": {}}},
                "2": {dyn_const.CONF_TEMPLATE: dyn_const.CONF_ROOM},
                "3": {dyn_const.CONF_TEMPLATE: dyn_const.CONF_TIME_COVER},
            },
            dyn_const.CONF_PRESET: {"6": {}},
        },
        5,
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    for device in devices:
        assert device.available
    # Disconnect
    with patch("dynalite_devices_lib.dynalite.CONNECTION_RETRY_DELAY", 0.1):
        await mock_gateway.shutdown()
        await asyncio.sleep(0.05)
        await mock_gateway.check_single_update(None)
        for device in devices:
            assert not device.available
        await asyncio.sleep(0.2)
        await mock_gateway.async_setup_server()
        # Wait for reconnect
        await asyncio.sleep(0.2)
        await mock_gateway.check_single_update(None)
        for device in devices:
            assert device.available


@pytest.mark.asyncio
async def test_dynalite_connection_reset(mock_gateway):
    """Test a connection reset."""
    devices = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: True,
            dyn_const.CONF_AREA: {
                "1": {dyn_const.CONF_CHANNEL: {"1": {}, "2": {}}},
                "2": {dyn_const.CONF_TEMPLATE: dyn_const.CONF_ROOM},
                "3": {dyn_const.CONF_TEMPLATE: dyn_const.CONF_TIME_COVER},
            },
            dyn_const.CONF_PRESET: {"6": {}},
        },
        5,
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    for device in devices:
        assert device.available
    # Disconnect
    with patch("dynalite_devices_lib.dynalite.CONNECTION_RETRY_DELAY", 0.1):
        # abort instead of close causes the connection to be reset
        writer = mock_gateway.writer
        writer.transport.abort()
        await mock_gateway.shutdown()
        await asyncio.sleep(0.05)
        await mock_gateway.check_single_update(None)
        for device in devices:
            assert not device.available
        await mock_gateway.async_setup_server()
        await asyncio.sleep(0.1)
        await mock_gateway.check_single_update(None)
        for device in devices:
            assert device.available


@pytest.mark.asyncio
async def test_dynalite_no_server(mock_gateway):
    """Test when no server is configured."""
    mock_gateway.configure_dyn_dev({dyn_const.CONF_PORT: 12333}, 0)
    assert not await mock_gateway.async_setup_dyn_dev()


@pytest.mark.asyncio
async def test_dynalite_shutdown_with_server_down(mock_gateway):
    """Test when shutting down while the server is down. Different flow in async_reset."""
    [device] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {"1": {dyn_const.CONF_CHANNEL: {"1": {}}}},
            dyn_const.CONF_PRESET: {},
        },
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    assert device.available
    # Disconnect
    await mock_gateway.shutdown()
    await asyncio.sleep(0.1)
    await mock_gateway.check_single_update(None)
    assert not device.available


@pytest.mark.asyncio
async def test_dynalite_split_message(mock_gateway):
    """Test when a received message is split into two packets."""
    [device] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {"1": {dyn_const.CONF_CHANNEL: {"1": {}}}},
            dyn_const.CONF_PRESET: {},
        },
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    assert not device.is_on
    packet = DynetPacket.set_channel_level_packet(1, 1, 1.0, 0.5)
    msg1 = packet.msg[0:5]
    msg2 = packet.msg[5:8]
    await mock_gateway.receive_message(msg1)
    await mock_gateway.receive_message(msg2)
    await mock_gateway.check_single_update(device)
    await mock_gateway.check_notifications([packet_notification(packet.raw_msg)])
    assert device.is_on


@pytest.mark.asyncio
async def test_dynalite_shift_message(mock_gateway):
    """Test when a received message arrives out of the normal 8bit pattern."""
    [device] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {"1": {dyn_const.CONF_CHANNEL: {"1": {}}}},
            dyn_const.CONF_PRESET: {},
        },
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    assert not device.is_on
    packet = DynetPacket.set_channel_level_packet(1, 1, 1.0, 0.5)
    message = bytearray([3, 7, 12]) + packet.msg
    await mock_gateway.receive_message(message)
    await mock_gateway.check_single_update(device)
    await mock_gateway.check_notifications([packet_notification(packet.raw_msg)])
    assert device.is_on


@pytest.mark.asyncio
async def test_dynalite_debug_message(mock_gateway):
    """Test when a DEBUG message arrives."""
    [device] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {"1": {dyn_const.CONF_CHANNEL: {"1": {}}}},
            dyn_const.CONF_PRESET: {},
        },
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    assert not device.is_on
    # putting a debug message + a device-on message half-way.
    # will verify that it will first read the debug message and then ignore other
    packet = DynetPacket.set_channel_level_packet(1, 1, 1.0, 0.5)
    outer = [SyncType.DEBUG_MSG.value, 64, 65] + packet.raw_msg[:4]
    outer.append(DynetPacket.calc_sum(outer))
    await mock_gateway.receive_message(bytes(outer + packet.raw_msg[4:]))
    await mock_gateway.check_notifications([packet_notification(outer)])
    assert not device.is_on
    await mock_gateway.receive(packet)
    await mock_gateway.check_single_update(device)
    await mock_gateway.check_notifications([packet_notification(packet.raw_msg)])
    assert device.is_on


@pytest.mark.asyncio
async def test_dynalite_device_message(mock_gateway):
    """Test when a DEVICE message arrives."""
    [device] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {"1": {dyn_const.CONF_CHANNEL: {"1": {}}}},
            dyn_const.CONF_PRESET: {},
        },
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    assert not device.is_on
    # putting a device message + a device-on message half-way.
    # will verify that it will first read the device message and then ignore other
    packet = DynetPacket.set_channel_level_packet(1, 1, 1.0, 0.5)
    outer = [SyncType.DEVICE.value, 65, 66] + packet.raw_msg[:4]
    outer.append(DynetPacket.calc_sum(outer))
    await mock_gateway.receive_message(bytes(outer + packet.raw_msg[4:]))
    await mock_gateway.check_notifications([packet_notification(outer)])
    assert not device.is_on
    await mock_gateway.receive(packet)
    await mock_gateway.check_single_update(device)
    await mock_gateway.check_notifications([packet_notification(packet.raw_msg)])
    assert device.is_on


@pytest.mark.asyncio
async def test_dynalite_error_message(mock_gateway):
    """Test when a message arrives with the wrong checksum."""
    [device] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {"1": {dyn_const.CONF_CHANNEL: {"1": {}}}},
            dyn_const.CONF_PRESET: {},
        },
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    assert not device.is_on
    packet = DynetPacket.set_channel_level_packet(1, 1, 1.0, 0.5)
    message = packet.msg
    message[7] += 1
    await mock_gateway.receive_message(message)
    assert not device.is_on
    packet = DynetPacket.set_channel_level_packet(1, 1, 1.0, 0.5)
    await mock_gateway.receive(packet)
    await mock_gateway.check_single_update(device)
    await mock_gateway.check_notifications([packet_notification(packet.raw_msg)])
    assert device.is_on


@pytest.mark.asyncio
async def test_dynalite_unhandled_message(mock_gateway):
    """Test when a message arrives that we know but don't handle."""
    [device] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {"1": {dyn_const.CONF_CHANNEL: {"1": {}}}},
            dyn_const.CONF_PRESET: {},
        },
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    assert not device.is_on
    packet = DynetPacket(area=1, command=45, data=[0, 0, 0])
    await mock_gateway.receive(packet)
    await mock_gateway.check_notifications([packet_notification(packet.raw_msg)])
    assert not device.is_on
    packet = DynetPacket.set_channel_level_packet(1, 1, 1.0, 0.5)
    await mock_gateway.receive(packet)
    await mock_gateway.check_single_update(device)
    await mock_gateway.check_notifications([packet_notification(packet.raw_msg)])
    assert device.is_on


@pytest.mark.asyncio
async def test_dynalite_unknown_message(mock_gateway):
    """Test when a message arrives that we don't know."""
    [device] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {"1": {dyn_const.CONF_CHANNEL: {"1": {}}}},
            dyn_const.CONF_PRESET: {},
        },
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    assert not device.is_on
    packet = DynetPacket(area=1, command=200, data=[0, 0, 0])
    await mock_gateway.receive(packet)
    await mock_gateway.check_notifications([packet_notification(packet.raw_msg)])
    assert not device.is_on
    packet = DynetPacket.set_channel_level_packet(1, 1, 1.0, 0.5)
    await mock_gateway.receive(packet)
    await mock_gateway.check_single_update(device)
    await mock_gateway.check_notifications([packet_notification(packet.raw_msg)])
    assert device.is_on


@pytest.mark.asyncio
async def test_dynalite_two_messages(mock_gateway):
    """Test when two messages arrive together."""
    devices = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {"1": {dyn_const.CONF_CHANNEL: {"1": {}, "2": {}}}},
            dyn_const.CONF_PRESET: {},
        },
        2,
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    for device in devices:
        assert not device.is_on
    packet1 = DynetPacket.set_channel_level_packet(1, 1, 1.0, 0.5)
    packet2 = DynetPacket.set_channel_level_packet(1, 2, 1.0, 0.5)
    await mock_gateway.receive_message(packet1.msg + packet2.msg)
    await mock_gateway.check_updates(devices)
    await mock_gateway.check_notifications(
        [packet_notification(packet1.raw_msg), packet_notification(packet2.raw_msg)]
    )
    for device in devices:
        assert device.is_on


@pytest.mark.asyncio
async def test_dynalite_write_message_throttle(mock_gateway_with_delay):
    """Test that when we send many messages, it throttles the messages."""
    mock_gateway_with_delay.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: True,
            dyn_const.CONF_AREA: {
                i: {dyn_const.CONF_CHANNEL: {1: {}}} for i in range(1, 26)
            },
            dyn_const.CONF_PRESET: {},
        },
        25,
    )
    assert await mock_gateway_with_delay.async_setup_dyn_dev()
    await mock_gateway_with_delay.check_single_update(None)
    await asyncio.sleep(1)  # should be roughly 5 messages
    assert 3 * 8 <= len(mock_gateway_with_delay.in_buffer) <= 7 * 8


@pytest.mark.asyncio
async def test_dynalite_reset_while_connected(mock_gateway):
    """Test that a reset closes a live connection without waiting for traffic."""
    [device] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {"1": {dyn_const.CONF_CHANNEL: {"1": {}}}},
            dyn_const.CONF_PRESET: {},
        },
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    assert device.available
    # The gateway stays connected and silent, as a quiet bus would
    await asyncio.wait_for(mock_gateway.dyn_dev.async_reset(), timeout=1)
    await asyncio.sleep(0.05)
    # The gateway saw the connection close
    assert mock_gateway.writer is None


@pytest.mark.asyncio
async def test_dynalite_connect_timeout(mock_gateway):
    """Test that connecting gives up when the gateway never answers."""
    mock_gateway.configure_dyn_dev({}, 0)

    async def never_connects(*args, **kwargs):
        await asyncio.sleep(10)

    with (
        patch("dynalite_devices_lib.dynalite.CONNECTION_TIMEOUT", 0.05),
        patch("dynalite_devices_lib.dynalite.asyncio.open_connection", never_connects),
    ):
        assert not await asyncio.wait_for(mock_gateway.async_setup_dyn_dev(), timeout=1)


async def _break_connection_and_reconnect(mock_gateway, error):
    """Make the next read fail with error and check that the library reconnects."""
    [device] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {"1": {dyn_const.CONF_CHANNEL: {"1": {}}}},
            dyn_const.CONF_PRESET: {},
        },
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    assert device.available
    dynalite = mock_gateway.dyn_dev._dynalite
    old_writer = mock_gateway.writer
    old_library_writer = dynalite._writer
    with (
        patch("dynalite_devices_lib.dynalite.CONNECTION_RETRY_DELAY", 0.1),
        patch.object(dynalite._reader, "read", side_effect=error),
    ):
        # One byte wakes the pending read, so the next read raises
        await mock_gateway.receive_message(bytes([SyncType.LOGICAL.value]))
        await asyncio.sleep(0.05)
        await mock_gateway.check_single_update(None)
        assert not device.available
        await asyncio.sleep(0.2)
        await mock_gateway.check_single_update(None)
        assert device.available
    # The library closed its old socket and the gateway accepted a new one
    assert old_library_writer.is_closing()
    assert mock_gateway.writer is not None
    assert mock_gateway.writer is not old_writer


@pytest.mark.asyncio
async def test_dynalite_disconnect_closes_socket(mock_gateway):
    """Test that the old socket is closed before reconnecting."""
    await _break_connection_and_reconnect(mock_gateway, ConnectionResetError())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        TimeoutError(errno.ETIMEDOUT, "Operation timed out"),
        OSError(errno.EHOSTUNREACH, "No route to host"),
        ConnectionAbortedError(),
        BrokenPipeError(),
    ],
)
async def test_dynalite_read_error_reconnects(mock_gateway, error):
    """Test that any socket error while reading leads to a reconnect."""
    await _break_connection_and_reconnect(mock_gateway, error)


@pytest.mark.asyncio
async def test_dynalite_reset_while_reconnecting(mock_gateway):
    """Test a reset that lands just before a reconnect succeeds."""
    [device] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {"1": {dyn_const.CONF_CHANNEL: {"1": {}}}},
            dyn_const.CONF_PRESET: {},
        },
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    with patch("dynalite_devices_lib.dynalite.CONNECTION_RETRY_DELAY", 0.1):
        # The gateway drops the connection but keeps accepting new ones
        mock_gateway.reset_connection()
        await asyncio.sleep(0.05)
        await mock_gateway.check_single_update(None)
        assert not device.available
        # Nothing arrives on the new connection, as on a quiet bus
        await asyncio.wait_for(mock_gateway.dyn_dev.async_reset(), timeout=1)
        await asyncio.sleep(0.05)
    # The new connection was closed and never reported as connected
    assert mock_gateway.writer is None
    assert not device.available
    mock_gateway.update_dev_func.assert_not_called()


@pytest.mark.asyncio
async def test_dynalite_keepalive(mock_gateway):
    """Test that TCP keepalive is turned on for the gateway connection."""
    mock_gateway.configure_dyn_dev({}, 0)
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    sock = mock_gateway.dyn_dev._dynalite._writer.get_extra_info("socket")
    assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
    idle_option = getattr(
        socket, "TCP_KEEPIDLE", getattr(socket, "TCP_KEEPALIVE", None)
    )
    if idle_option is not None:
        idle = sock.getsockopt(socket.IPPROTO_TCP, idle_option)
        assert idle == dyn_const.KEEPALIVE_IDLE
    if hasattr(socket, "TCP_KEEPINTVL"):
        interval = sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL)
        assert interval == dyn_const.KEEPALIVE_INTERVAL
    if hasattr(socket, "TCP_KEEPCNT"):
        count = sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT)
        assert count == dyn_const.KEEPALIVE_COUNT
    if hasattr(socket, "TCP_USER_TIMEOUT"):
        timeout = sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT)
        assert timeout == dyn_const.UNACKED_TIMEOUT * 1000


@pytest.mark.asyncio
async def test_dynalite_keepalive_unsupported(mock_gateway):
    """Test that connecting still works when keepalive options are refused."""
    mock_gateway.configure_dyn_dev({}, 0)
    real_open_connection = asyncio.open_connection

    async def open_connection_refusing_options(*args, **kwargs):
        reader, writer = await real_open_connection(*args, **kwargs)
        sock = writer.get_extra_info("socket")
        refusing_socket = Mock(wraps=sock)
        refusing_socket.setsockopt.side_effect = OSError(
            errno.ENOPROTOOPT, "Protocol not available"
        )
        writer.get_extra_info = Mock(return_value=refusing_socket)
        return reader, writer

    with patch(
        "dynalite_devices_lib.dynalite.asyncio.open_connection",
        open_connection_refusing_options,
    ):
        assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)


@pytest.mark.asyncio
async def test_dynalite_drops_stale_packets_on_reconnect(mock_gateway, caplog):
    """Test that packets queued long before a reconnect are not sent."""
    mock_gateway.configure_dyn_dev({}, 0)
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    dynalite = mock_gateway.dyn_dev._dynalite
    stale_packet = DynetPacket.select_area_preset_packet(1, 1, 0)
    fresh_packet = DynetPacket.select_area_preset_packet(2, 1, 0)
    with (
        patch("dynalite_devices_lib.dynalite.CONNECTION_RETRY_DELAY", 0.1),
        patch("dynalite_devices_lib.dynalite.QUEUED_PACKET_TIMEOUT", 0.2),
    ):
        await mock_gateway.shutdown()
        await asyncio.sleep(0.05)
        await mock_gateway.check_single_update(None)
        dynalite.write(stale_packet)
        await asyncio.sleep(0.3)
        dynalite.write(fresh_packet)
        await mock_gateway.async_setup_server()
        await asyncio.sleep(0.2)
        await mock_gateway.check_single_update(None)
    await mock_gateway.check_single_write(fresh_packet)
    assert "Dropped 1 Dynet packet(s)" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("active", [False, dyn_const.ACTIVE_INIT, True])
async def test_dynalite_reconnect_requests_state(mock_gateway, active):
    """Test that states are queried again after a reconnect, if active."""
    mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: active,
            dyn_const.CONF_AREA: {"1": {dyn_const.CONF_CHANNEL: {"1": {}}}},
            dyn_const.CONF_PRESET: {},
        },
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    queries = [
        DynetPacket.request_area_preset_packet(1, 1),
        DynetPacket.request_channel_level_packet(1, 1),
    ]
    expected = queries if active is not False else []
    await mock_gateway.check_writes(expected)
    with patch("dynalite_devices_lib.dynalite.CONNECTION_RETRY_DELAY", 0.1):
        await mock_gateway.shutdown()
        await asyncio.sleep(0.05)
        await mock_gateway.check_single_update(None)
        await mock_gateway.async_setup_server()
        await asyncio.sleep(0.2)
        await mock_gateway.check_single_update(None)
    await mock_gateway.check_writes(expected)


@pytest.mark.asyncio
async def test_dynalite_reconnect_discards_partial_packet(mock_gateway):
    """Test that bytes left over from the old connection don't corrupt the new one."""
    [_, _, device_pres] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {"1": {dyn_const.CONF_CHANNEL: {"1": {}, "2": {}}}},
            dyn_const.CONF_PRESET: {"1": {}},
        },
        3,
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    with patch("dynalite_devices_lib.dynalite.CONNECTION_RETRY_DELAY", 0.1):
        # The connection drops partway through a device (0x5c) frame
        await mock_gateway.receive_message(bytes([SyncType.DEVICE.value, 0x01, 0x02]))
        await mock_gateway.shutdown()
        await asyncio.sleep(0.05)
        await mock_gateway.check_single_update(None)
        await mock_gateway.async_setup_server()
        await asyncio.sleep(0.2)
        await mock_gateway.check_single_update(None)
    # The first packet on the new connection is decoded as sent
    packet_to_send = DynetPacket.report_area_preset_packet(1, 1)
    await mock_gateway.receive(packet_to_send)
    await mock_gateway.check_single_update(device_pres)
    await mock_gateway.check_notifications(
        [packet_notification(packet_to_send.raw_msg), preset_notification(1, 1)]
    )


# Captured from a real gateway: a frame it sends to every new connection
DYNET2_FRAME = bytes.fromhex("ac0482dc005aaa5555000c0000000000000043c8")


@pytest_asyncio.fixture
async def preset_device(mock_gateway):
    """Set up a connection with one preset."""
    [device] = mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {
                "1": {
                    dyn_const.CONF_NO_DEFAULT: True,
                    dyn_const.CONF_PRESET: {"1": {}},
                }
            },
        }
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    return device


async def check_only_preset(mock_gateway, device):
    """Check that the preset packet, and nothing else, was received."""
    packet = DynetPacket.report_area_preset_packet(1, 1)
    await mock_gateway.check_single_update(device)
    await mock_gateway.check_notifications(
        [packet_notification(packet.raw_msg), preset_notification(1, 1)]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("sync", [SyncType.DEVICE, SyncType.DEBUG_MSG])
async def test_dynalite_bad_checksum_does_not_hide_packet(
    mock_gateway, preset_device, sync
):
    """Test noise that starts with a sync byte is not taken for a packet."""
    packet = DynetPacket.report_area_preset_packet(1, 1)
    await mock_gateway.receive_message(bytes([sync.value, 1, 2]) + packet.msg)
    await check_only_preset(mock_gateway, preset_device)


def dynet2_frame(body):
    """Build a DyNet 2 frame around a body, which must fill it."""
    frame = [0xAC, (len(body) + 4) // 4 - 1, *body]
    return bytes(frame + dynet2_checksum(frame))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "frame",
    [
        pytest.param(DYNET2_FRAME, id="captured"),
        # A memory read can hold bytes that happen to make a valid packet
        pytest.param(
            dynet2_frame(bytes.fromhex("1c006f0000005e17") * 2), id="holds-packet"
        ),
        pytest.param(dynet2_frame(bytes(124)), id="longest"),
    ],
)
@pytest.mark.parametrize("split", [False, True])
async def test_dynalite_dynet2_frame_skipped(mock_gateway, preset_device, frame, split):
    """Test a DyNet 2 frame is stepped over whole, also when it is split."""
    message = frame + DynetPacket.report_area_preset_packet(1, 1).msg
    for part in (message[:9], message[9:]) if split else (message,):
        await mock_gateway.receive_message(part)
    await check_only_preset(mock_gateway, preset_device)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "noise",
    [
        pytest.param(DYNET2_FRAME[:-1] + b"\x00", id="bad-checksum"),
        pytest.param(b"\xac\xff", id="too-long"),
    ],
)
async def test_dynalite_dynet2_noise(mock_gateway, preset_device, noise):
    """Test a 0xAC that starts no frame doesn't hold up the next packet."""
    packet = DynetPacket.report_area_preset_packet(1, 1)
    await mock_gateway.receive_message(noise + packet.msg)
    await check_only_preset(mock_gateway, preset_device)


@pytest.mark.asyncio
async def test_dynalite_dynet2_wait_expires(mock_gateway, preset_device):
    """Test a packet behind a stray 0xAC is only held up for a moment."""
    packet = DynetPacket.report_area_preset_packet(1, 1)
    with patch("dynalite_devices_lib.dynalite.DYNET2_FRAME_TIMEOUT", 0.1):
        # The packet's first byte reads as the length of a 116-byte frame
        await mock_gateway.receive_message(b"\xac" + packet.msg)
    await mock_gateway.check_updates([])
    await asyncio.sleep(0.1)
    await check_only_preset(mock_gateway, preset_device)


@pytest.mark.asyncio
async def test_dynalite_dynet2_wait_cancelled_on_disconnect(
    mock_gateway, preset_device
):
    """Test an unfinished DyNet 2 frame leaves no timer behind."""
    await mock_gateway.receive_message(DYNET2_FRAME[:10])
    dynalite = mock_gateway.dyn_dev._dynalite
    assert dynalite._dynet2_wait is not None
    await mock_gateway.dyn_dev.async_reset()
    assert dynalite._dynet2_wait is None


async def _setup_two_areas(mock_gateway, active=dyn_const.ACTIVE_INIT):
    """Set up two areas that are asked for their preset when connecting."""
    mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: active,
            dyn_const.CONF_AREA: {"1": {}, "2": {}},
        },
        4,
    )
    assert await mock_gateway.async_setup_dyn_dev()


async def _reconnect(mock_gateway, while_disconnected=None):
    """Lose the connection and wait until it is back."""
    with patch("dynalite_devices_lib.dynalite.CONNECTION_RETRY_DELAY", 0.1):
        await mock_gateway.shutdown()
        await asyncio.sleep(0.05)
        if while_disconnected:
            while_disconnected()
        await mock_gateway.async_setup_server()
        await asyncio.sleep(0.2)


async def _setup_and_reconnect(mock_gateway):
    """Set up two areas and reconnect. The new queries are not answered yet."""
    await _setup_two_areas(mock_gateway)
    assert await mock_gateway.answer_preset_queries({}) == [1, 2]
    await _reconnect(mock_gateway)


def _presets(mock_gateway):
    """Return the (area, preset) of the notifications since the last time."""
    presets = [
        (call.args[0].data[dyn_const.CONF_AREA], call.args[0].data["preset"])
        for call in mock_gateway.notification_func.mock_calls
        if call.args[0].notification == dyn_const.NOTIFICATION_PRESET
    ]
    mock_gateway.notification_func.reset_mock()
    mock_gateway.update_dev_func.reset_mock()
    return presets


@pytest.mark.asyncio
async def test_reports_at_setup_notify(mock_gateway):
    """Test that the answers to the first queries are notified, as always."""
    await _setup_two_areas(mock_gateway)
    assert await mock_gateway.answer_preset_queries({1: 4, 2: 1}) == [1, 2]
    assert _presets(mock_gateway) == [(1, 4), (2, 1)]


@pytest.mark.asyncio
async def test_reports_after_reconnect_do_not_notify(mock_gateway):
    """Test that the answers after a reconnect only update the state."""
    await _setup_and_reconnect(mock_gateway)
    network = mock_gateway.dyn_dev.network
    recalled = []
    network.subscribe_presets(lambda preset: recalled.append(preset.preset))
    # A press while the answers come in is still one
    await mock_gateway.receive(DynetPacket.select_area_preset_packet(1, 1, 0))
    assert _presets(mock_gateway) == [(1, 1)]
    assert await mock_gateway.answer_preset_queries({1: 4, 2: 1}) == [1, 2]
    assert _presets(mock_gateway) == []
    switches = mock_gateway.dyn_dev._added_presets[1]
    assert (switches[1].is_on, switches[4].is_on) == (False, True)
    assert network.areas[1].current_preset.number == 4
    assert recalled == [1]
    # The areas have answered, so any other report is not an answer. Nor is one
    # for an area that was not asked.
    for area in (1, 2, 3):
        await mock_gateway.receive(DynetPacket.report_area_preset_packet(area, 4))
    assert _presets(mock_gateway) == [(1, 4), (2, 4), (3, 4)]


@pytest.mark.asyncio
@pytest.mark.parametrize("requests", [1, 2])
async def test_request_before_reconnect_answer_notifies_once(mock_gateway, requests):
    """Test a request of the application while the reconnect query is unanswered.

    The area answers both queries, and only the application's one is notified.
    """
    await _setup_and_reconnect(mock_gateway)
    recalled = []
    mock_gateway.dyn_dev.network.subscribe_presets(recalled.append)
    for _ in range(requests):
        mock_gateway.dyn_dev.request_area_preset(1, None)
    asked = await mock_gateway.answer_preset_queries({1: 4, 2: 1})
    assert asked == [1, 2] + [1] * requests
    assert _presets(mock_gateway) == [(1, 4)] * requests
    assert len(recalled) == requests


@pytest.mark.asyncio
async def test_request_after_reconnect_answer_notifies(mock_gateway):
    """Test a request of the application once the reconnect query is answered."""
    await _setup_and_reconnect(mock_gateway)
    assert await mock_gateway.answer_preset_queries({1: 4, 2: 1}) == [1, 2]
    assert _presets(mock_gateway) == []
    mock_gateway.dyn_dev.request_area_preset(1, None)
    assert await mock_gateway.answer_preset_queries({1: 4}) == [1]
    assert _presets(mock_gateway) == [(1, 4)]


@pytest.mark.asyncio
async def test_request_while_disconnected_notifies_once(mock_gateway):
    """Test a request of the application that waits for the reconnect."""
    await _setup_two_areas(mock_gateway)
    assert await mock_gateway.answer_preset_queries({}) == [1, 2]
    await _reconnect(
        mock_gateway, lambda: mock_gateway.dyn_dev.request_area_preset(1, None)
    )
    assert await mock_gateway.answer_preset_queries({1: 4, 2: 1}) == [1, 1, 2]
    assert _presets(mock_gateway) == [(1, 4)]


@pytest.mark.asyncio
async def test_reconnect_twice_asks_once(mock_gateway_with_delay):
    """Test losing the connection again before all areas were asked.

    The queries that were not sent yet must not be sent as well as the new ones,
    or the areas answer twice. A request of the application is kept.
    """
    mock_gateway = mock_gateway_with_delay
    await _setup_two_areas(mock_gateway)
    await asyncio.sleep(0.5)
    assert await mock_gateway.answer_preset_queries({}) == [1, 2]
    dynalite = mock_gateway.dyn_dev._dynalite
    dynalite._message_delay = 60  # hold back the queries
    await _reconnect(mock_gateway)
    mock_gateway.dyn_dev.request_area_preset(2, None)
    assert len(dynalite._out_buffer) >= 2
    mock_gateway.reset()
    dynalite._message_delay = 0
    await _reconnect(mock_gateway)
    await asyncio.sleep(0.5)
    asked = await mock_gateway.answer_preset_queries({1: 4, 2: 1})
    assert sorted(asked) == [1, 2, 2]
    assert _presets(mock_gateway) == [(2, 1)]


@pytest.mark.asyncio
async def test_answers_when_connection_drops_do_not_notify(mock_gateway):
    """Test answers that are read together just before the connection is lost.

    Packets that are read together are handled one by one, so the last ones are
    handled after the disconnect.
    """
    await _setup_and_reconnect(mock_gateway)
    reader = mock_gateway.dyn_dev._dynalite._reader
    for area in (1, 2):
        reader.feed_data(bytes(DynetPacket.report_area_preset_packet(area, 4).msg))
    reader.feed_eof()
    await asyncio.sleep(0.05)
    assert not mock_gateway.dyn_dev.connected
    assert mock_gateway.dyn_dev._added_presets[2][4].is_on
    assert _presets(mock_gateway) == []
    mock_gateway.reset()


@pytest.mark.asyncio
@pytest.mark.parametrize("lost", ["reconnect query", "request"])
async def test_request_answered_once_notifies(mock_gateway, lost):
    """Test a request of the application when an area answers only one query.

    Whichever is lost, the application asked, so it is told the answer.
    """
    await _setup_and_reconnect(mock_gateway)
    if lost == "reconnect query":
        assert await mock_gateway.answer_preset_queries({}) == [1, 2]
        mock_gateway.dyn_dev.request_area_preset(1, None)
        assert await mock_gateway.answer_preset_queries({1: 4}) == [1]
    else:
        mock_gateway.dyn_dev.request_area_preset(1, None)
        await asyncio.sleep(0.01)
        mock_gateway.reset()
        await mock_gateway.receive(DynetPacket.report_area_preset_packet(1, 4))
    assert _presets(mock_gateway) == [(1, 4)]
    # The next request is answered as well
    mock_gateway.dyn_dev.request_area_preset(1, None)
    assert await mock_gateway.answer_preset_queries({1: 1}) == [1]
    assert _presets(mock_gateway) == [(1, 1)]


@pytest.mark.asyncio
async def test_raw_request_before_reconnect_answer_notifies_once(mock_gateway):
    """Test that a request the application builds itself counts as one too."""
    await _setup_and_reconnect(mock_gateway)
    mock_gateway.dyn_dev.write_packet(DynetPacket.request_area_preset_packet(1, 1))
    assert await mock_gateway.answer_preset_queries({1: 4, 2: 1}) == [1, 2, 1]
    assert _presets(mock_gateway) == [(1, 4)]


@pytest.mark.asyncio
async def test_unanswered_request_is_forgotten_on_reconnect(mock_gateway):
    """Test that a request from before a reconnect does not claim an answer after."""
    await _setup_two_areas(mock_gateway)
    assert await mock_gateway.answer_preset_queries({}) == [1, 2]
    mock_gateway.dyn_dev.request_area_preset(1, None)
    assert await mock_gateway.answer_preset_queries({}) == [1]
    await _reconnect(mock_gateway)
    assert await mock_gateway.answer_preset_queries({1: 4, 2: 1}) == [1, 2]
    assert _presets(mock_gateway) == []


@pytest.mark.asyncio
async def test_commands_ahead_of_reconnect_queries(mock_gateway_with_delay):
    """Test queries that wait for longer than an answer may take.

    Commands that were queued while disconnected are sent first, so the time to
    answer only starts once the query itself is sent.
    """
    mock_gateway = mock_gateway_with_delay
    dynalite = mock_gateway.dyn_dev._dynalite
    dynalite._message_delay = 0.02
    await _setup_two_areas(mock_gateway)
    await asyncio.sleep(0.1)
    assert await mock_gateway.answer_preset_queries({}) == [1, 2]

    def queue_commands():
        for _ in range(40):
            mock_gateway.dyn_dev.select_preset(1, 1, 0)

    with patch("dynalite_devices_lib.dynalite.REPORT_TIMEOUT", 0.3):
        await _reconnect(mock_gateway, queue_commands)
        # Nothing is asked yet when the timeout has passed since the reconnect
        await asyncio.sleep(0.2)
        assert dynalite._refresh_queries == {}
        assert len(dynalite._out_buffer) > 2
        async with asyncio.timeout(5):
            while dynalite._out_buffer:
                await asyncio.sleep(0.01)
        _presets(mock_gateway)  # the commands
        assert await mock_gateway.answer_preset_queries({1: 4, 2: 1}) == [1, 2]
    assert _presets(mock_gateway) == []


@pytest.mark.asyncio
async def test_unanswered_reconnect_query_expires(mock_gateway):
    """Test that an area that does not answer hides at most one report, briefly.

    Only a report that this application did not ask for, such as the answer to
    another device on the bus.
    """
    report = DynetPacket.report_area_preset_packet
    await _setup_and_reconnect(mock_gateway)
    assert await mock_gateway.answer_preset_queries({}) == [1, 2]
    await mock_gateway.receive(report(1, 4))
    assert _presets(mock_gateway) == []
    await mock_gateway.receive(report(1, 4))
    assert _presets(mock_gateway) == [(1, 4)]
    # Once the time to answer has passed, no report is hidden
    mock_gateway.dyn_dev._dynalite._refresh_queries[(2, None)] = 0.0
    await mock_gateway.receive(report(2, 4))
    assert _presets(mock_gateway) == [(2, 4)]


@pytest.mark.asyncio
async def test_command_does_not_wait_for_reconnect_queries(mock_gateway_with_delay):
    """Test that a command is sent before the queries that are still waiting."""
    mock_gateway = mock_gateway_with_delay
    dynalite = mock_gateway.dyn_dev._dynalite
    await _setup_two_areas(mock_gateway)
    await asyncio.sleep(0.5)
    assert await mock_gateway.answer_preset_queries({}) == [1, 2]
    dynalite._message_delay = 60  # hold back the queries
    await _reconnect(mock_gateway)
    mock_gateway.reset()
    waiting = [item[0].msg for item in dynalite._out_buffer]
    assert waiting
    commands = [
        DynetPacket.select_area_preset_packet(2, 1, 0),
        DynetPacket.select_area_preset_packet(1, 1, 0),
    ]
    mock_gateway.dyn_dev.select_preset(2, 1, 0)
    mock_gateway.dyn_dev.select_preset(1, 1, 0)
    # In the order they were given
    assert [item[0].msg for item in dynalite._out_buffer] == [
        *(command.msg for command in commands),
        *waiting,
    ]
    dynalite._message_delay = 0
    dynalite.write()
    await asyncio.sleep(0.05)
    assert bytes(mock_gateway.in_buffer[:16]) == b"".join(c.msg for c in commands)
    assert _presets(mock_gateway) == [(2, 1), (1, 1)]


@pytest.mark.asyncio
async def test_command_before_reconnect_answer_keeps_preset(mock_gateway):
    """Test that an answer from before a command does not undo it."""
    await _setup_and_reconnect(mock_gateway)
    mock_gateway.dyn_dev.select_preset(1, 1, 0)
    await asyncio.sleep(0.01)
    assert await mock_gateway.answer_preset_queries({1: 4, 2: 4}) == [1, 2]
    assert _presets(mock_gateway) == [(1, 1)]
    switches = mock_gateway.dyn_dev._added_presets
    assert (switches[1][1].is_on, switches[1][4].is_on) == (True, False)
    assert switches[2][4].is_on
    # Only that answer is ignored
    await mock_gateway.receive(DynetPacket.report_area_preset_packet(1, 4))
    assert switches[1][4].is_on
    assert _presets(mock_gateway) == [(1, 4)]


@pytest.mark.asyncio
async def test_request_after_command_updates_preset(mock_gateway):
    """Test that the answer to a request made after a command is used."""
    await _setup_and_reconnect(mock_gateway)
    mock_gateway.dyn_dev.select_preset(1, 1, 0)
    mock_gateway.dyn_dev.request_area_preset(1, None)
    await asyncio.sleep(0.01)
    mock_gateway.reset()
    await mock_gateway.receive(DynetPacket.report_area_preset_packet(1, 4))
    await mock_gateway.receive(DynetPacket.report_area_preset_packet(1, 1))
    assert mock_gateway.dyn_dev._added_presets[1][1].is_on
    assert _presets(mock_gateway) == [(1, 1), (1, 4)]


async def _setup_channels(mock_gateway, active=dyn_const.ACTIVE_INIT):
    """Set up an area with two channels, both off, and return them."""
    mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: active,
            dyn_const.CONF_AREA: {
                "1": {
                    dyn_const.CONF_NO_DEFAULT: True,
                    dyn_const.CONF_CHANNEL: {"1": {}, "2": {}},
                }
            },
        },
        2,
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await asyncio.sleep(0.05)
    mock_gateway.reset()
    return mock_gateway.dyn_dev._added_channels[1]


@pytest.mark.asyncio
async def test_command_before_reconnect_answer_keeps_level(mock_gateway):
    """Test that a level from before a command does not undo it."""
    report = DynetPacket.report_channel_level_packet
    channels = await _setup_channels(mock_gateway)
    await _reconnect(mock_gateway)
    await channels[1].async_turn_on()
    await mock_gateway.receive(report(1, 1, 0, 0))
    await mock_gateway.receive(report(1, 2, 0.5, 0.5))
    assert (channels[1].brightness, channels[2].brightness) == (255, 127)
    # Only that answer is ignored
    await mock_gateway.receive(report(1, 1, 0, 0))
    assert channels[1].brightness == 0
    assert _presets(mock_gateway) == []
    mock_gateway.reset()


@pytest.mark.asyncio
@pytest.mark.parametrize("disconnected", [True, False])
async def test_commanded_level_is_not_queried(mock_gateway_with_delay, disconnected):
    """Test that a channel is not asked for its level in the middle of a fade."""
    mock_gateway = mock_gateway_with_delay
    dynalite = mock_gateway.dyn_dev._dynalite
    dynalite._message_delay = 0.01
    channels = await _setup_channels(mock_gateway)

    def command():
        mock_gateway.dyn_dev.set_channel_level(1, 1, 1.0, 0)

    dynalite._message_delay = 60  # hold back the queries
    await _reconnect(mock_gateway, command if disconnected else None)
    if not disconnected:
        command()
    dynalite._message_delay = 0
    dynalite.write()
    await asyncio.sleep(0.05)
    sent = bytes(mock_gateway.in_buffer)
    assert DynetPacket.set_channel_level_packet(1, 1, 1.0, 2.0).msg[:4] in sent
    assert DynetPacket.request_channel_level_packet(1, 1).msg not in sent
    assert DynetPacket.request_channel_level_packet(1, 2).msg in sent
    assert channels[1].brightness == 255
    # Another reconnect asks again, as the command was sent
    mock_gateway.reset()
    await _reconnect(mock_gateway)
    assert DynetPacket.request_channel_level_packet(1, 1).msg in mock_gateway.in_buffer
    _presets(mock_gateway)
    mock_gateway.reset()


@pytest.mark.asyncio
async def test_reconnect_answer_does_not_ask_levels_again(mock_gateway):
    """Test that levels are asked for once after a reconnect, if active is on."""
    await _setup_channels(mock_gateway, dyn_const.ACTIVE_ON)
    await _reconnect(mock_gateway)
    queries = [DynetPacket.request_channel_level_packet(1, c).msg for c in (1, 2)]
    assert [bytes(mock_gateway.in_buffer).count(q) for q in queries] == [1, 1]
    assert await mock_gateway.answer_preset_queries({1: 1}) == [1]
    assert bytes(mock_gateway.in_buffer) == b""
    # A report of another preset asks for them, as we missed a change
    await mock_gateway.receive(DynetPacket.report_area_preset_packet(1, 4))
    assert [bytes(mock_gateway.in_buffer).count(q) for q in queries] == [1, 1]
    assert _presets(mock_gateway) == [(1, 4)]
    mock_gateway.reset()
    # A report of the same preset does not
    await mock_gateway.receive(DynetPacket.report_area_preset_packet(1, 4))
    assert bytes(mock_gateway.in_buffer) == b""
    _presets(mock_gateway)
    # A preset selected on the bus asks for them
    await mock_gateway.receive(DynetPacket.select_area_preset_packet(1, 1, 0))
    assert [bytes(mock_gateway.in_buffer).count(q) for q in queries] == [1, 1]
    assert _presets(mock_gateway) == [(1, 1)]
    mock_gateway.reset()


@pytest.mark.asyncio
@pytest.mark.parametrize("missed", [None, 4])
async def test_reconnect_keeps_preset_switch_off(mock_gateway, missed):
    """Test a preset switch that was turned off, which is not sent to the bus.

    The area is still in that preset, so its answer after a reconnect must not
    turn the switch on. Only a preset that was missed changes the state.
    """
    await _setup_and_reconnect(mock_gateway)
    assert await mock_gateway.answer_preset_queries({}) == [1, 2]
    switches = mock_gateway.dyn_dev._added_presets[1]
    await mock_gateway.receive(DynetPacket.select_area_preset_packet(1, 1, 0))
    await switches[1].async_turn_off()
    assert _presets(mock_gateway) == [(1, 1)]
    await _reconnect(mock_gateway)
    mock_gateway.update_dev_func.reset_mock()
    assert await mock_gateway.answer_preset_queries({1: missed or 1}) == [1, 2]
    assert not switches[1].is_on
    assert switches[4].is_on == (missed == 4)
    updated = [call.args[0] for call in mock_gateway.update_dev_func.mock_calls]
    assert (switches[4] in updated) == (missed == 4)
    assert _presets(mock_gateway) == []
    # Selecting it again turns the switch on
    await mock_gateway.receive(DynetPacket.select_area_preset_packet(1, 1, 0))
    assert switches[1].is_on
    assert _presets(mock_gateway) == [(1, 1)]


@pytest.mark.asyncio
async def test_reconnect_updates_preset_switch_added_again(mock_gateway):
    """Test that a preset switch that was deleted and added again gets its state."""
    config = {
        dyn_const.CONF_ACTIVE: dyn_const.ACTIVE_INIT,
        dyn_const.CONF_AREA: {
            "1": {dyn_const.CONF_NO_DEFAULT: True, dyn_const.CONF_PRESET: {"1": {}}}
        },
    }
    mock_gateway.configure_dyn_dev(config)
    assert await mock_gateway.async_setup_dyn_dev()
    assert await mock_gateway.answer_preset_queries({1: 1}) == [1]
    assert mock_gateway.dyn_dev.forget_device("dynalite_area_1_preset_1")
    [device] = mock_gateway.configure_dyn_dev(config)
    assert not device.is_on
    await _reconnect(mock_gateway)
    mock_gateway.reset()
    dynalite = mock_gateway.dyn_dev._dynalite
    dynalite.request_area_preset(1, 1, True)
    assert await mock_gateway.answer_preset_queries({1: 1}) == [1]
    assert device.is_on
    _presets(mock_gateway)


@pytest.mark.asyncio
async def test_reset_drops_queued_packets(mock_gateway_with_delay):
    """Test that nothing is written to the closed connection after a reset."""
    mock_gateway = mock_gateway_with_delay
    await _setup_two_areas(mock_gateway)
    dynalite = mock_gateway.dyn_dev._dynalite
    assert dynalite._out_buffer
    await mock_gateway.dyn_dev.async_reset()
    assert dynalite._out_buffer == []
    _presets(mock_gateway)


@pytest.mark.asyncio
async def test_unfinished_dynet2_frame_is_forgotten_on_reconnect(mock_gateway):
    """Test noise that looks like DyNet 2 frames just before the connection drops.

    What was read is handled after the disconnect, and starts to wait again.
    """
    await _setup_and_reconnect(mock_gateway)
    mock_gateway.reset()
    dynalite = mock_gateway.dyn_dev._dynalite
    press = DynetPacket.select_area_preset_packet(1, 1, 0)
    with patch("dynalite_devices_lib.dynalite.CONNECTION_RETRY_DELAY", 0.1):
        dynalite._reader.feed_data(
            bytes(press.msg) + bytes([0xAC, 0x1F] * 3 + [1] * 10)
        )
        dynalite._reader.feed_eof()
        await asyncio.sleep(0.05)
        assert dynalite._dynet2_wait is not None
        async with asyncio.timeout(1):
            while not mock_gateway.dyn_dev.connected:
                await asyncio.sleep(0.01)
    assert dynalite._dynet2_wait is None
    assert _presets(mock_gateway) == [(1, 1)]
    mock_gateway.reset()


@pytest.mark.asyncio
async def test_command_before_reconnect_does_not_hide_the_next_answer(mock_gateway):
    """Test that an answer is only ignored on the connection it was asked on."""
    await _setup_and_reconnect(mock_gateway)
    mock_gateway.dyn_dev.select_preset(1, 1, 0)
    await asyncio.sleep(0.01)
    assert _presets(mock_gateway) == [(1, 1)]
    mock_gateway.reset()
    await _reconnect(mock_gateway)
    assert await mock_gateway.answer_preset_queries({1: 4}) == [1, 2]
    assert mock_gateway.dyn_dev._added_presets[1][4].is_on
    assert _presets(mock_gateway) == []


@pytest.mark.asyncio
async def test_command_before_queued_reconnect_query(mock_gateway_with_delay):
    """Test that the answer is used if the area is asked after the command."""
    mock_gateway = mock_gateway_with_delay
    dynalite = mock_gateway.dyn_dev._dynalite
    dynalite._message_delay = 0
    await _setup_two_areas(mock_gateway)
    await asyncio.sleep(0.05)
    dynalite._message_delay = 60  # hold back the queries
    await _reconnect(mock_gateway)
    mock_gateway.reset()
    mock_gateway.dyn_dev.select_preset(2, 1, 0)
    dynalite._message_delay = 0
    dynalite.write()
    await asyncio.sleep(0.05)
    # The command got lost, so the area is still in preset 4
    assert 2 in await mock_gateway.answer_preset_queries({2: 4})
    assert mock_gateway.dyn_dev._added_presets[2][4].is_on
    assert _presets(mock_gateway) == [(2, 1)]


@pytest.mark.asyncio
@pytest.mark.parametrize(("area", "preset", "fade"), [(300, 1, 0), (1, 1, 1400)])
async def test_command_that_does_not_fit(mock_gateway, area, preset, fade):
    """Test that a command that can't be sent does not block the ones after it."""
    mock_gateway.configure_dyn_dev({dyn_const.CONF_ACTIVE: False}, 0)
    assert await mock_gateway.async_setup_dyn_dev()
    with pytest.raises(ValueError, match="does not fit"):
        mock_gateway.dyn_dev.select_preset(area, preset, fade)
    mock_gateway.dyn_dev.select_preset(1, 4, 0)
    await mock_gateway.check_single_write(
        DynetPacket.select_area_preset_packet(1, 4, 0)
    )
    # Only the second one is announced
    await mock_gateway.check_notifications([preset_notification(1, 4)])
    mock_gateway.update_dev_func.reset_mock()


@pytest.mark.asyncio
async def test_query_that_does_not_fit(mock_gateway, caplog):
    """Test that an area that can't exist does not block setup or other areas."""
    mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: dyn_const.ACTIVE_INIT,
            dyn_const.CONF_AREA: {
                area: {dyn_const.CONF_NO_DEFAULT: True} for area in ("300", "1")
            },
        },
        0,
    )
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_writes([DynetPacket.request_area_preset_packet(1, 1)])
    assert caplog.text.count("Not sending a query") == 1
    await mock_gateway.check_single_update(None)


async def _reconnect_late(mock_gateway, while_disconnected):
    """Reconnect after so long that commands are not wanted any more."""
    with patch("dynalite_devices_lib.dynalite.QUEUED_PACKET_TIMEOUT", -1):
        await _reconnect(mock_gateway, while_disconnected)


@pytest.mark.asyncio
@pytest.mark.parametrize("active", [False, dyn_const.ACTIVE_INIT])
async def test_request_during_long_disconnect_notifies(mock_gateway, active):
    """Test that a preset asked for while disconnected is not forgotten."""
    await _setup_two_areas(mock_gateway, active)
    await mock_gateway.answer_preset_queries({})
    _presets(mock_gateway)
    await _reconnect_late(
        mock_gateway, lambda: mock_gateway.dyn_dev.request_area_preset(1, 1)
    )
    refreshed = [1, 2] if active else []
    assert await mock_gateway.answer_preset_queries({1: 3, 2: 3}) == [1, *refreshed]
    assert _presets(mock_gateway) == [(1, 3)]


@pytest.mark.asyncio
@pytest.mark.parametrize("active", [False, dyn_const.ACTIVE_INIT])
async def test_dropped_command_is_corrected(mock_gateway, active):
    """Test that an area gets its real state back when a command was dropped."""
    await _setup_two_areas(mock_gateway, active)
    await mock_gateway.answer_preset_queries({})
    await mock_gateway.receive(DynetPacket.report_area_preset_packet(1, 4))
    dyn_dev = mock_gateway.dyn_dev
    preset = dyn_dev._added_presets[1]
    assert preset[4].is_on
    _presets(mock_gateway)
    await _reconnect_late(mock_gateway, lambda: dyn_dev.select_preset(1, 1, 0))
    assert preset[1].is_on
    assert _presets(mock_gateway) == [(1, 1)]
    assert await mock_gateway.answer_preset_queries({1: 4, 2: 4}) == (
        [1, 2] if active else [1]
    )
    assert preset[4].is_on
    assert not preset[1].is_on
    assert _presets(mock_gateway) == []
    # Only once
    await _reconnect(mock_gateway)
    assert await mock_gateway.answer_preset_queries({}) == ([1, 2] if active else [])
    _presets(mock_gateway)


@pytest.mark.asyncio
async def test_dropped_level_is_corrected(mock_gateway):
    """Test that a channel gets its real level back when a command was dropped."""
    channels = await _setup_channels(mock_gateway, False)
    await _reconnect_late(
        mock_gateway,
        lambda: mock_gateway.dyn_dev.set_channel_level(1, 1, 1.0, 0),
    )
    assert channels[1].level == 1
    await mock_gateway.check_writes(
        [
            DynetPacket.request_area_preset_packet(1, 1),
            DynetPacket.request_channel_level_packet(1, 1),
            DynetPacket.request_channel_level_packet(1, 2),
        ]
    )
    await mock_gateway.receive(DynetPacket.report_channel_level_packet(1, 1, 0, 0))
    assert channels[1].level == 0
    _presets(mock_gateway)


@pytest.mark.asyncio
async def test_dropped_command_is_corrected_after_two_disconnects(
    mock_gateway_with_delay,
):
    """Test that the correction is not lost when the connection drops again."""
    gateway = mock_gateway_with_delay
    await _setup_two_areas(gateway, False)
    gateway.dyn_dev._dynalite._message_delay = 0.4  # nothing is sent in time

    def select_presets():
        gateway.dyn_dev._dynalite._last_sent = asyncio.get_running_loop().time()
        gateway.dyn_dev.select_preset(1, 1, 0)

    await _reconnect_late(gateway, select_presets)
    assert await gateway.answer_preset_queries({}) == []
    gateway.dyn_dev._dynalite._message_delay = 0
    await _reconnect(gateway)
    # Sent this time, but the answer is lost
    assert await gateway.answer_preset_queries({}) == [1]
    await _reconnect(gateway)
    assert await gateway.answer_preset_queries({1: 4}) == [1]
    await _reconnect(gateway)
    assert await gateway.answer_preset_queries({}) == []
    _presets(gateway)


@pytest.mark.asyncio
async def test_dropped_command_does_not_ask_a_dead_channel_forever(mock_gateway):
    """Test that an area with a channel that never answers is not asked again."""
    channels = await _setup_channels(mock_gateway, False)
    dyn_dev = mock_gateway.dyn_dev
    with patch("dynalite_devices_lib.dynalite.REPORT_TIMEOUT", 0.05):
        await _reconnect_late(
            mock_gateway, lambda: dyn_dev.set_channel_level(1, 1, 1.0, 0)
        )
    await mock_gateway.check_writes(
        [
            DynetPacket.request_area_preset_packet(1, 1),
            DynetPacket.request_channel_level_packet(1, 1),
            DynetPacket.request_channel_level_packet(1, 2),
        ]
    )
    # Channel 2 is missing
    await mock_gateway.receive(DynetPacket.report_channel_level_packet(1, 1, 0, 0))
    assert channels[1].level == 0
    await asyncio.sleep(0.05)
    for _ in range(2):
        await _reconnect(mock_gateway)
        await mock_gateway.check_writes([])
    _presets(mock_gateway)


@pytest.mark.asyncio
async def test_dropped_command_is_corrected_after_long_second_disconnect(mock_gateway):
    """Test that time without a connection doesn't count as time to answer."""
    await _setup_two_areas(mock_gateway, False)
    dyn_dev = mock_gateway.dyn_dev
    with patch("dynalite_devices_lib.dynalite.REPORT_TIMEOUT", 0.4):
        await _reconnect_late(mock_gateway, lambda: dyn_dev.select_preset(1, 1, 0))
        # The connection is lost before the answer, for longer than an answer takes
        assert await mock_gateway.answer_preset_queries({}) == [1]
        with patch("dynalite_devices_lib.dynalite.CONNECTION_RETRY_DELAY", 0.1):
            await mock_gateway.shutdown()
            await asyncio.sleep(0.5)
            await mock_gateway.async_setup_server()
            await asyncio.sleep(0.2)
    assert await mock_gateway.answer_preset_queries({1: 4}) == [1]
    assert dyn_dev._added_presets[1][4].is_on
    _presets(mock_gateway)


@pytest.mark.asyncio
async def test_level_command_replaces_waiting_request(mock_gateway_with_delay):
    """Test that a level asked for before a command doesn't undo it."""
    gateway = mock_gateway_with_delay
    channels = await _setup_channels(gateway, False)
    dyn_dev = gateway.dyn_dev
    dyn_dev._dynalite._last_sent = asyncio.get_running_loop().time()
    dyn_dev.request_channel_level(1, 1)
    dyn_dev.request_channel_level(1, 2)
    dyn_dev.set_channel_level(1, 1, 1.0, 0)
    await asyncio.sleep(0.5)
    await gateway.check_writes(
        [
            DynetPacket.request_channel_level_packet(1, 2),
            DynetPacket.set_channel_level_packet(1, 1, 1.0, 0),
        ]
    )
    assert channels[1].level == 1
    _presets(gateway)


@pytest.mark.asyncio
async def test_same_request_waits_once(mock_gateway):
    """Test that asking again and again while disconnected is sent once."""
    await _setup_channels(mock_gateway, False)
    dyn_dev = mock_gateway.dyn_dev

    def poll():
        for _ in range(10):
            dyn_dev.request_channel_level(1, 2)
            dyn_dev.request_channel_level(1, 1)
            dyn_dev.request_area_preset(1, 1)
            dyn_dev.request_area_preset(2, 1)

    await _reconnect(mock_gateway, poll)
    expected = [
        DynetPacket.request_channel_level_packet(1, 2),
        DynetPacket.request_channel_level_packet(1, 1),
        DynetPacket.request_area_preset_packet(1, 1),
        DynetPacket.request_area_preset_packet(2, 1),
    ]
    await mock_gateway.check_writes(expected)
    # It is not waiting any more
    mock_gateway.reset()
    dyn_dev.request_area_preset(1, 1)
    await mock_gateway.check_writes([expected[2]])
    _presets(mock_gateway)


@pytest.mark.asyncio
async def test_request_after_command_is_sent_after_it(mock_gateway):
    """Test that a waiting request from before a command does not replace a new one."""
    await _setup_two_areas(mock_gateway, False)
    dyn_dev = mock_gateway.dyn_dev

    def request_command_request():
        dyn_dev.request_area_preset(1, 1)
        dyn_dev.request_area_preset(2, 1)
        dyn_dev.select_preset(1, 3, 0)
        dyn_dev.request_area_preset(1, 1)
        dyn_dev.request_area_preset(2, 1)

    await _reconnect(mock_gateway, request_command_request)
    await asyncio.sleep(0.01)
    assert mock_gateway.in_buffer == b"".join(
        packet.msg
        for packet in (
            DynetPacket.request_area_preset_packet(2, 1),
            DynetPacket.select_area_preset_packet(1, 3, 0),
            DynetPacket.request_area_preset_packet(1, 1),
        )
    )
    mock_gateway.reset()
    assert _presets(mock_gateway) == [(1, 3)]
    await mock_gateway.receive(DynetPacket.report_area_preset_packet(1, 3))
    assert _presets(mock_gateway) == [(1, 3)]
