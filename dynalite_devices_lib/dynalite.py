"""
Manage a Dynalite connection.

@ Author      : Troy Kelly
@ Date        : 3 Dec 2018
@ Description : Philips Dynalite Library - Unofficial interface for Philips Dynalite over RS485

@ Notes:        Requires a RS485 to IP gateway (Do not use the Dynalite one - use something cheaper)
"""

import asyncio
from collections.abc import Awaitable, Callable
import logging
import socket

from .const import (
    CONF_ACTION,
    CONF_ACTION_CMD,
    CONF_ACTION_REPORT,
    CONF_AREA,
    CONF_CHANNEL,
    CONF_PREFERENCE,
    CONF_PRESET,
    CONF_TRGT_LEVEL,
    CONF_VALUE,
    CONNECTION_RETRY_DELAY,
    CONNECTION_TIMEOUT,
    DYNET2_FRAME_TIMEOUT,
    DYNET2_MAX_LENGTH,
    EVENT_CHANNEL,
    EVENT_CONNECTED,
    EVENT_DISCONNECTED,
    EVENT_PACKET,
    EVENT_PRESET,
    EVENT_USER_PREFERENCE,
    KEEPALIVE_COUNT,
    KEEPALIVE_IDLE,
    KEEPALIVE_INTERVAL,
    LOGGER,
    MESSAGE_DELAY,
    UNACKED_TIMEOUT,
    USER_PREFERENCE_SETPOINT,
)
from .dynet import (
    DYNET2_SYNC,
    DynetPacket,
    PacketError,
    dynet2_checksum,
    dynet2_length,
)
from .event import DynetEvent
from .inbound import DynetInbound
from .opcodes import SyncType
from .scheduler import Kind, Scheduler


class Dynalite:
    """Class to represent the interaction with Dynalite."""

    def __init__(self, broadcast_func: Callable[[DynetEvent], None]) -> None:
        """Initialize the class."""
        self._loop: asyncio.AbstractEventLoop | None = None
        self._broadcast_func = broadcast_func
        self._in_buffer: list[int] = []
        self.scheduler = Scheduler(self._send, MESSAGE_DELAY)
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._resetting = False
        self._reader_future: Awaitable[None] | None = None
        # Set while waiting for the rest of a DyNet 2 frame
        self._dynet2_wait: asyncio.TimerHandle | None = None

    async def connect_internal(self, host: str, port: int) -> bool:
        """Create the actual connection to Dynet."""
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(host, port), CONNECTION_TIMEOUT
            )
            self._enable_keepalive()
            return True
        except (TimeoutError, ValueError, OSError) as err:
            LOGGER.warning("Could not connect to Dynet (%s)", err)
            return False

    def _enable_keepalive(self) -> None:
        """Turn on TCP keepalive so a silently dead connection gets noticed.

        Without it, a gateway that loses power or drops off the network
        leaves the read waiting forever on a quiet bus. Once the probes go
        unanswered the read fails and the reader loop reconnects.
        """
        assert self._writer
        sock = self._writer.get_extra_info("socket")
        if sock is None:
            return
        # TCP_KEEPIDLE is TCP_KEEPALIVE on macOS
        idle_option = getattr(
            socket, "TCP_KEEPIDLE", getattr(socket, "TCP_KEEPALIVE", None)
        )
        options = [
            (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1),
            (socket.IPPROTO_TCP, idle_option, KEEPALIVE_IDLE),
            (
                socket.IPPROTO_TCP,
                getattr(socket, "TCP_KEEPINTVL", None),
                KEEPALIVE_INTERVAL,
            ),
            (socket.IPPROTO_TCP, getattr(socket, "TCP_KEEPCNT", None), KEEPALIVE_COUNT),
            # Probes stop while sent data is unacknowledged, and the kernel can
            # retry that for 15 minutes or more. This option is in milliseconds.
            (
                socket.IPPROTO_TCP,
                getattr(socket, "TCP_USER_TIMEOUT", None),
                UNACKED_TIMEOUT * 1000,
            ),
        ]
        for level, option, value in options:
            if option is None:
                continue
            try:
                sock.setsockopt(level, option, value)
            except OSError as err:
                LOGGER.debug("Could not set socket option %s (%s)", option, err)

    async def connect(self, host: str, port: int) -> bool:
        """Connect to Dynet."""
        LOGGER.debug("Connecting to Dynet on %s:%s", host, port)
        self._loop = asyncio.get_running_loop()
        self._resetting = False
        self.scheduler.start()
        result = await self.connect_internal(host, port)
        if result and not self._resetting:
            self._reader_future = self._loop.create_task(self.reader_loop(host, port))
            self.broadcast(DynetEvent(event_type=EVENT_CONNECTED))
        return result

    async def reader_loop(self, host: str, port: int) -> None:
        """Loop to read from the stream reader and reconnect if necessary."""
        self.scheduler.connected()
        while True:
            try:
                assert self._reader
                data = await self._reader.read(100)
                if len(data) > 0:
                    self.receive(data)
                    continue
            except OSError as err:
                LOGGER.debug("Error reading from Dynet (%s)", err)
            # we got disconnected or EOF
            self._cancel_dynet2_wait()
            if self._writer:
                self._writer.close()
            if self._resetting:
                self._reader = None
                return  # stop loop
            self._reader = None
            self._writer = None
            self.scheduler.disconnected()
            self.broadcast(DynetEvent(event_type=EVENT_DISCONNECTED))
            await asyncio.sleep(CONNECTION_RETRY_DELAY)  # Don't overload the network
            while not await self.connect_internal(host, port):
                if self._resetting:
                    self._reader = None
                    return  # stop loop
                # Don't overload the network
                await asyncio.sleep(CONNECTION_RETRY_DELAY)
            if self._resetting:
                # Reset was called while reconnecting, when there was no
                # writer for it to close
                assert self._writer
                self._writer.close()
                self._reader = None
                return  # stop loop
            self._cancel_dynet2_wait()
            # A new connection starts a new stream, so a partial packet left
            # over from the old one can never be completed
            if self._in_buffer:
                LOGGER.debug(
                    "Discarding partial packet from the old connection: %s",
                    self._in_buffer,
                )
                self._in_buffer = []
            # What was given while disconnected goes first
            self.scheduler.connected()
            self.broadcast(DynetEvent(event_type=EVENT_CONNECTED))

    def broadcast(self, event: DynetEvent) -> None:
        """Broadcast an event to all listeners - queue."""
        assert self._loop
        self._loop.call_soon(self._broadcast_func, event)

    def set_channel_level(
        self, area: int, channel: int, level: float, fade: float
    ) -> None:
        """Set the level of a channel. The state follows at once."""
        self.scheduler.add(
            DynetPacket.set_channel_level_packet(area, channel, level, fade),
            Kind.COMMAND,
            sets=(area, channel),
        )
        self._broadcast_level(area, channel, level)

    async def send_channel_level(
        self, area: int, channel: int, level: float, fade: float
    ) -> None:
        """Set the level of a channel, and return once it is sent.

        The state follows when it is sent. See Scheduler.send for the errors.
        """
        await self.scheduler.send(
            DynetPacket.set_channel_level_packet(area, channel, level, fade),
            Kind.COMMAND,
            sets=(area, channel),
            on_sent=lambda: self._broadcast_level(area, channel, level),
        )

    def _broadcast_level(self, area: int, channel: int, level: float) -> None:
        """Pass on the level that a command gives a channel."""
        broadcast_data = {
            CONF_AREA: area,
            CONF_CHANNEL: channel,
            CONF_TRGT_LEVEL: int(255 - 254.0 * level),
            CONF_ACTION: CONF_ACTION_CMD,
        }
        self.broadcast(DynetEvent(event_type=EVENT_CHANNEL, data=broadcast_data))

    def select_preset(self, area: int, preset: int, fade: float) -> None:
        """Select a preset in an area. The state follows at once."""
        self.scheduler.add(
            DynetPacket.select_area_preset_packet(area, preset, fade),
            Kind.COMMAND,
            sets=(area, None),
        )
        self._broadcast_preset(area, preset)

    async def send_preset(self, area: int, preset: int, fade: float) -> None:
        """Select a preset in an area, and return once it is sent.

        The state follows when it is sent. See Scheduler.send for the errors.
        """
        await self.scheduler.send(
            DynetPacket.select_area_preset_packet(area, preset, fade),
            Kind.COMMAND,
            sets=(area, None),
            on_sent=lambda: self._broadcast_preset(area, preset),
        )

    def _broadcast_preset(self, area: int, preset: int) -> None:
        """Pass on the preset that a command selects."""
        broadcast_data = {
            CONF_AREA: area,
            CONF_PRESET: preset,
        }
        self.broadcast(DynetEvent(event_type=EVENT_PRESET, data=broadcast_data))

    async def send_setpoint(self, area: int, setpoint: float, join: int) -> None:
        """Set the setpoint of an area, and return once it is sent.

        It is sent also when the area has it already, as the panels may have
        lost it. The state follows when it is sent. See Scheduler.send for the
        errors.
        """
        packet = DynetPacket.set_user_preference_temperature_packet(
            area, USER_PREFERENCE_SETPOINT, setpoint, join
        )
        await self.scheduler.send(
            packet,
            Kind.COMMAND,
            on_sent=lambda: self.broadcast(
                DynetEvent(
                    event_type=EVENT_USER_PREFERENCE,
                    data={
                        CONF_AREA: area,
                        CONF_PREFERENCE: USER_PREFERENCE_SETPOINT,
                        CONF_VALUE: packet.data[1:3],
                    },
                )
            ),
        )

    def request_channel_level(
        self,
        area: int,
        channel: int,
        kind: Kind = Kind.REQUEST,
        is_refresh: bool = False,
    ) -> None:
        """Request a level for a specific channel."""
        packet = DynetPacket.request_channel_level_packet(area, channel)
        self._add_query(packet, kind, is_refresh)

    def request_area_preset(
        self,
        area: int,
        query_channel: int,
        kind: Kind = Kind.REQUEST,
        is_refresh: bool = False,
    ) -> None:
        """Request current preset of an area."""
        packet = DynetPacket.request_area_preset_packet(area, query_channel)
        self._add_query(packet, kind, is_refresh)

    def request_preset_level(self, area: int, channel: int, preset: int) -> None:
        """Ask for the level of a channel in a preset, after everything else."""
        packet = DynetPacket.request_preset_level_packet(area, channel, preset)
        self._add_query(packet, Kind.LEARN)

    async def send_request(self, packet: DynetPacket) -> None:
        """Request a state for the application, and return once it is sent."""
        await self.scheduler.send(packet, Kind.REQUEST)

    def request_physical_state(
        self, device_code: int, box: int, state_type: int
    ) -> None:
        """Request a physical state (e.g. temperature) of a device."""
        packet = DynetPacket.request_physical_state_packet(device_code, box, state_type)
        self._add_query(packet, Kind.POLL)

    def _add_query(
        self, packet: DynetPacket, kind: Kind, is_refresh: bool = False
    ) -> None:
        """Queue a query, or skip it if it does not fit in a packet.

        The library sends queries on its own for everything in the config, so one
        for an area or channel that can't exist must not stop the setup.
        """
        try:
            self.scheduler.add(packet, kind, is_refresh=is_refresh)
        except ValueError as err:
            LOGGER.warning("Not sending a query: %s", err)

    def write(self, packet: DynetPacket) -> None:
        """Queue a raw packet.

        It counts as a command, also if it is a query, so that a sequence of raw
        packets keeps its order. Raise ValueError if a value does not fit.
        """
        self.scheduler.add(packet, Kind.COMMAND)

    def _send(self, packet: DynetPacket) -> None:
        """Write a packet to the connection. Only for the scheduler."""
        assert self._writer
        msg = packet.msg
        self._writer.write(msg)
        LOGGER.debug("Dynet Sent: %s", [int(byte) for byte in msg])

    def _broadcast_packet(self, msg: list[int]) -> None:
        """Pass on a raw packet."""
        self.broadcast(DynetEvent(event_type=EVENT_PACKET, data={EVENT_PACKET: msg}))

    def _skip_byte(self) -> None:
        """Drop the first byte in the buffer, which doesn't start a packet."""
        LOGGER.debug(
            "Unable to process packet %s - moving one byte forward",
            ":".join(f"{c:02x}" for c in self._in_buffer[:8]),
        )
        del self._in_buffer[0]

    def _wait_for_dynet2_frame(self) -> None:
        """Wait for the rest of a DyNet 2 frame, but not for long.

        A stray 0xAC looks like the start of a frame. On a quiet bus the bytes
        it claims may not arrive for a long time, and any packet behind it,
        such as a button press, would be held up until they do.
        """
        if self._dynet2_wait is None:
            assert self._loop
            self._dynet2_wait = self._loop.call_later(
                DYNET2_FRAME_TIMEOUT, self._dynet2_wait_expired
            )

    def _cancel_dynet2_wait(self) -> None:
        """Stop waiting for the rest of a DyNet 2 frame."""
        if self._dynet2_wait is not None:
            self._dynet2_wait.cancel()
            self._dynet2_wait = None

    def _dynet2_wait_expired(self) -> None:
        """Treat an unfinished DyNet 2 frame as noise and carry on after it."""
        self._dynet2_wait = None
        self._skip_byte()
        self.receive()

    def next_packet(self) -> DynetPacket | None:
        """Get a valid packet from in_buffer.

        Bytes that don't start a packet with a valid checksum are skipped one
        at a time, so noise can't hide the packet after it. DyNet 2 frames are
        stepped over whole, so their contents can't be mistaken for packets.
        """
        packet = None
        while len(self._in_buffer) >= 8 and packet is None:
            first_byte = self._in_buffer[0]
            if first_byte == DYNET2_SYNC:
                length = dynet2_length(self._in_buffer[1])
                if length <= DYNET2_MAX_LENGTH:
                    if len(self._in_buffer) < length:
                        self._wait_for_dynet2_frame()
                        return None
                    self._cancel_dynet2_wait()
                    frame = self._in_buffer[:length]
                    if frame[-2:] == dynet2_checksum(frame[:-2]):
                        LOGGER.debug("Ignoring DyNet 2 frame: %s", frame)
                        del self._in_buffer[:length]
                        continue
            elif first_byte == SyncType.DEBUG_MSG.value:
                debug_msg = self._in_buffer[:8]
                if debug_msg[7] == DynetPacket.calc_sum(debug_msg):
                    LOGGER.debug(
                        "Dynet DEBUG message %s",
                        "".join(chr(c) for c in debug_msg[1:7]),
                    )
                    self._broadcast_packet(debug_msg)
                    del self._in_buffer[:8]
                    continue
            elif SyncType.has_value(first_byte):
                try:
                    packet = DynetPacket(msg=self._in_buffer[:8])
                except PacketError as err:
                    level = (
                        logging.WARNING
                        if first_byte == SyncType.LOGICAL.value
                        else logging.DEBUG
                    )
                    LOGGER.log(level, "%s", err)
            if packet is None:
                self._skip_byte()
                continue
            self._broadcast_packet(self._in_buffer[:8])
            del self._in_buffer[:8]
        return packet

    @staticmethod
    def event_from_packet(packet: DynetPacket) -> DynetEvent | None:
        """Create an event from a valid packet."""
        if packet.is_device_packet:
            device_event = DynetInbound.device_packet(packet)
            if device_event is None:
                LOGGER.debug("Unhandled Dynet DEVICE Inbound: %s", packet)
            return device_event
        if packet.opcode_type is not None:
            inbound_handler = DynetInbound()
            if hasattr(inbound_handler, packet.opcode_type.lower()):
                event = getattr(inbound_handler, packet.opcode_type.lower())(packet)
                return event
            LOGGER.debug("Unhandled Dynet Inbound (%s): %s", packet.opcode_type, packet)
        else:
            LOGGER.debug("Unhandled Dynet Inbound: %s", packet)
        return None

    def receive(self, data: bytes | None = None) -> None:
        """Handle data that was received."""
        if data is not None:
            for byte in data:
                self._in_buffer.append(int(byte))
        if len(self._in_buffer) < 8:
            LOGGER.debug(
                "Received %d bytes, not enough to process: %s",
                len(self._in_buffer),
                self._in_buffer,
            )
        packet = self.next_packet()
        if not packet:
            return
        LOGGER.debug("Have packet: %s", packet)
        event = self.event_from_packet(packet)
        if event:
            self._handle_report(event)
        # If there is still buffer to process - start again
        if len(self._in_buffer) >= 8:
            assert self._loop
            self._loop.call_soon(self.receive)

    def _handle_report(self, event: DynetEvent) -> None:
        """Pass on an event, unless it is an answer that is out of date."""
        if event.data and event.data.get(CONF_ACTION) == CONF_ACTION_REPORT:
            answer = self.scheduler.answered(
                (event.data[CONF_AREA], event.data.get(CONF_CHANNEL))
            )
            if answer.is_outdated:
                LOGGER.debug("Ignoring a state from before a command: %s", event)
                return
            event.is_refresh = answer.is_refresh
        self.broadcast(event)

    async def async_reset(self) -> None:
        """Close sockets and timers."""
        self._resetting = True
        self.scheduler.stop()
        # Close the connection so a reader blocked on a quiet bus wakes up
        if self._writer:
            self._writer.close()
        # Wait for reader to also close
        if self._reader_future:
            await self._reader_future
