"""Tests for the queue of everything that is sent, without a connection."""

import asyncio

import pytest

from dynalite_devices_lib.const import REPORT_TIMEOUT
from dynalite_devices_lib.dynet import DynetPacket
from dynalite_devices_lib.errors import NotConnectedError
from dynalite_devices_lib.scheduler import Answer, Kind, Scheduler

ask_preset = DynetPacket.request_area_preset_packet
ask_level = DynetPacket.request_channel_level_packet
OUTDATED = Answer(is_outdated=True)
REFRESH = Answer(is_refresh=True)


class Bus:
    """What the scheduler sends, and when."""

    def __init__(self, delay=0.2):
        """Initialize a scheduler without a connection."""
        self.sent = []
        self.scheduler = Scheduler(self._send, delay)

    def _send(self, packet):
        """Remember a packet."""
        self.sent.append((asyncio.get_running_loop().time(), packet.raw_msg))

    def packets(self):
        """Return what was sent since the last time."""
        packets = [packet for _, packet in self.sent]
        self.sent = []
        return packets

    def recall(self, area, preset):
        """Recall a preset without waiting for it, and return the packet."""
        packet = DynetPacket.select_area_preset_packet(area, preset, 0)
        self.scheduler.add(packet, Kind.COMMAND, sets=(area, None))
        return packet.raw_msg

    def set_level(self, area, channel, level=1.0):
        """Set a level without waiting for it, and return the packet."""
        packet = DynetPacket.set_channel_level_packet(area, channel, level, 0)
        self.scheduler.add(packet, Kind.COMMAND, sets=(area, channel))
        return packet.raw_msg

    def recall_and_wait(self, area, preset, on_sent=None):
        """Recall a preset in a task that ends when it is sent."""
        packet = DynetPacket.select_area_preset_packet(area, preset, 0)
        return asyncio.create_task(
            self.scheduler.send(
                packet, Kind.COMMAND, sets=(area, None), on_sent=on_sent
            )
        )


def raw(*packets):
    """Return the bytes of packets."""
    return [packet.raw_msg for packet in packets]


@pytest.mark.asyncio
async def test_order_and_pace():
    """Test that the kind decides the order, and the bus the pace."""
    bus = Bus()
    poll = DynetPacket.request_physical_state_packet(0xFD, 1, 0x12)
    bus.scheduler.add(poll, Kind.POLL)
    bus.scheduler.add(ask_level(1, 1), Kind.STATE)
    bus.scheduler.add(ask_preset(1, 1), Kind.REQUEST)
    bus.scheduler.add(ask_preset(2, 1), Kind.STATE)
    # A raw packet is a command, also when it is a query
    commands = [bus.recall(2, 1)]
    bus.scheduler.add(ask_preset(3, 1), Kind.COMMAND)
    commands += [ask_preset(3, 1).raw_msg, bus.recall(1, 4)]
    await asyncio.sleep(5)
    assert bus.sent == []
    bus.scheduler.connected()
    await asyncio.sleep(5)
    times = [time for time, _ in bus.sent]
    gaps = [after - before for before, after in zip(times, times[1:], strict=False)]
    assert gaps == pytest.approx([0.2] * 6, abs=0.001)
    assert bus.packets() == [
        *commands,
        *raw(ask_preset(1, 1), ask_level(1, 1), ask_preset(2, 1), poll),
    ]
    # The bus is free now
    last = bus.recall(1, 1)
    assert bus.packets() == [last]


@pytest.mark.asyncio
async def test_same_query_is_sent_once():
    """Test that queries are merged, at the place of the most urgent one."""
    bus = Bus()
    for _ in range(3):
        bus.scheduler.add(ask_preset(1, 1), Kind.STATE)
        bus.scheduler.add(ask_preset(2, 1), Kind.STATE)
    bus.scheduler.add(ask_preset(2, 1), Kind.REQUEST)
    bus.scheduler.add(ask_preset(2, 1), Kind.STATE)
    # Commands are never merged
    commands = [bus.recall(1, 1), bus.recall(1, 1)]
    bus.scheduler.connected()
    await asyncio.sleep(2)
    assert bus.packets() == [*commands, *raw(ask_preset(2, 1), ask_preset(1, 1))]


@pytest.mark.asyncio
async def test_request_makes_a_refresh_count():
    """Test that an answer is for the application if it asked as well."""
    bus = Bus(0)
    bus.scheduler.add(ask_preset(1, 1), Kind.STATE, is_refresh=True)
    bus.scheduler.add(ask_preset(1, 1), Kind.REQUEST)
    bus.scheduler.add(ask_preset(2, 1), Kind.REQUEST)
    bus.scheduler.add(ask_preset(2, 1), Kind.STATE, is_refresh=True)
    bus.scheduler.add(ask_preset(3, 1), Kind.STATE, is_refresh=True)
    bus.scheduler.connected()
    await asyncio.sleep(0.1)
    assert [bus.scheduler.answered((area, None)) for area in (1, 2, 3, 3)] == [
        Answer(),
        Answer(),
        REFRESH,
        Answer(),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", [Kind.COMMAND, Kind.REQUEST, Kind.STATE])
async def test_answer_from_before_a_command(kind):
    """Test that no query's answer undoes a command, whoever asked."""
    bus = Bus(0)
    bus.scheduler.connected()
    bus.scheduler.add(ask_preset(1, 1), kind)
    bus.scheduler.add(ask_level(1, 2), kind)
    bus.recall(1, 1)
    bus.set_level(1, 2)
    assert bus.scheduler.answered((1, None)) == OUTDATED
    assert bus.scheduler.answered((1, 2)) == OUTDATED
    # Only that one
    assert bus.scheduler.answered((1, None)) == Answer()


@pytest.mark.asyncio
async def test_report_while_a_command_waits():
    """Test the answer to another device, from before a command is sent."""
    bus = Bus()
    bus.scheduler.connected()
    bus.recall(1, 1)
    waiting = bus.recall_and_wait(2, 1)
    await asyncio.sleep(0)
    assert bus.scheduler.answered((1, None)) == OUTDATED
    # The state does not follow this one yet
    assert bus.scheduler.answered((2, None)) == Answer()
    await waiting
    assert bus.scheduler.answered((1, None)) == Answer()


@pytest.mark.asyncio
async def test_answer_to_a_query_after_a_command():
    """Test that a newer query is trusted, and an old one not for ever."""
    bus = Bus(0)
    bus.scheduler.connected()
    bus.scheduler.add(ask_preset(1, 1), Kind.STATE)
    bus.recall(1, 1)
    bus.scheduler.add(ask_preset(1, 1), Kind.STATE)
    assert bus.scheduler.answered((1, None)) == Answer()
    bus.recall(1, 2)
    await asyncio.sleep(REPORT_TIMEOUT)
    assert bus.scheduler.answered((1, None)) == Answer()


@pytest.mark.asyncio
async def test_raw_query_ahead_of_a_command():
    """Test a raw query that is sent when the state already follows a command."""
    bus = Bus()
    bus.scheduler.add(ask_preset(1, 1), Kind.COMMAND)
    command = bus.recall(1, 1)
    bus.scheduler.connected()
    await asyncio.sleep(0.3)
    assert bus.packets() == [ask_preset(1, 1).raw_msg]
    assert bus.scheduler.answered((1, None)) == OUTDATED
    await asyncio.sleep(0.2)
    assert bus.packets() == [command]


@pytest.mark.asyncio
async def test_level_that_a_command_sets_is_not_asked():
    """Test that a channel is not asked in the middle of its fade."""
    bus = Bus()
    waiting = asyncio.create_task(bus.scheduler.send(ask_level(1, 1), Kind.REQUEST))
    await asyncio.sleep(0)
    bus.scheduler.add(ask_level(1, 2), Kind.STATE)
    bus.scheduler.add(ask_level(1, 1), Kind.COMMAND)  # a raw one is left alone
    command = bus.set_level(1, 1)
    bus.scheduler.add(ask_level(1, 1), Kind.STATE)
    await waiting  # it does not have to be sent
    bus.scheduler.connected()
    await asyncio.sleep(2)
    assert bus.packets() == [
        ask_level(1, 1).raw_msg,
        command,
        ask_level(1, 2).raw_msg,
    ]
    # Unless the application wants to know
    bus.scheduler.add(ask_level(1, 1), Kind.STATE, is_refresh=True)
    assert bus.packets() == []
    bus.scheduler.add(ask_level(1, 1), Kind.REQUEST)
    assert bus.packets() == [ask_level(1, 1).raw_msg]


@pytest.mark.asyncio
@pytest.mark.parametrize("is_sent", [True, False])
async def test_level_is_asked_after_a_later_preset(is_sent):
    """Test that a preset that follows a level makes it unknown again."""
    bus = Bus()
    if is_sent:
        bus.scheduler.connected()
    commands = [bus.set_level(1, 1), bus.set_level(2, 1), bus.recall(1, 4)]
    if is_sent:
        await asyncio.sleep(2)
    for area in (1, 2):
        bus.scheduler.add(ask_level(area, 1), Kind.STATE, is_refresh=True)
    if not is_sent:
        bus.scheduler.connected()
    await asyncio.sleep(2)
    assert bus.packets() == [*commands, ask_level(1, 1).raw_msg]


@pytest.mark.asyncio
async def test_request_after_a_level_command():
    """Test that a request is kept if it was made after the command."""
    bus = Bus()
    command = bus.set_level(1, 1)
    bus.scheduler.add(ask_level(1, 1), Kind.REQUEST)
    bus.scheduler.connected()
    await asyncio.sleep(1)
    assert bus.packets() == [command, ask_level(1, 1).raw_msg]


@pytest.mark.asyncio
async def test_waiting_for_a_command():
    """Test that waiting ends when it is sent, and the state follows then."""
    bus = Bus()
    states = []
    first = bus.recall_and_wait(1, 1, lambda: states.append(1))
    second = bus.recall_and_wait(1, 2, lambda: states.append(2))
    bus.scheduler.connected()
    await asyncio.sleep(0.25)
    assert (first.done(), second.done(), states) == (True, False, [1])
    await second
    assert states == [1, 2]


@pytest.mark.asyncio
async def test_state_does_not_go_back():
    """Test a command that waits, followed by one that the state follows at once."""
    bus = Bus()
    states = []
    first = bus.recall_and_wait(1, 1, lambda: states.append(1))
    other = bus.recall_and_wait(2, 1, lambda: states.append(2))
    await asyncio.sleep(0)
    bus.recall(1, 4)
    bus.scheduler.connected()
    await asyncio.gather(first, other)
    assert states == [2]


@pytest.mark.asyncio
async def test_connection_lost_while_waiting():
    """Test that a command is sent after a short disconnect, and else fails."""
    bus = Bus()
    bus.scheduler.connected()
    bus.scheduler.disconnected()
    early = bus.recall_and_wait(1, 1)
    await asyncio.sleep(9)
    late = bus.recall_and_wait(2, 1)
    await asyncio.sleep(0)
    bus.recall(3, 1)  # nobody waits for this one
    await asyncio.sleep(0.9)
    assert not early.done()
    await asyncio.sleep(0.2)
    with pytest.raises(NotConnectedError):
        await early
    await asyncio.sleep(5)
    bus.scheduler.connected()
    await late
    await asyncio.sleep(1)
    assert [packet[1] for packet in bus.packets()] == [2, 3]
    # The area of the one that failed is asked for its state
    assert bus.scheduler.take_dropped_areas() == {1}
    assert bus.scheduler.take_dropped_areas() == set()


@pytest.mark.asyncio
async def test_long_wait_behind_others():
    """Test that a command does not fail while there is a connection."""
    bus = Bus()
    bus.scheduler.connected()
    for _ in range(100):
        bus.recall(1, 1)
    last = bus.recall_and_wait(2, 1)
    await asyncio.sleep(15)
    assert not last.done()
    await last
    assert len(bus.packets()) == 101


@pytest.mark.asyncio
async def test_request_that_waits_too_long():
    """Test that it fails for who waits, and is only sent if others still want it."""
    bus = Bus()
    bus.scheduler.connected()
    bus.scheduler.disconnected()
    bus.scheduler.add(ask_preset(1, 1), Kind.REQUEST)
    tasks = [
        asyncio.create_task(bus.scheduler.send(ask_preset(area, 1), Kind.REQUEST))
        for area in (1, 2)
    ]
    done, _ = await asyncio.wait(tasks, timeout=10.01)
    assert len(done) == 2
    for task in tasks:
        assert isinstance(task.exception(), NotConnectedError)
    bus.scheduler.connected()
    await asyncio.sleep(1)
    assert bus.packets() == [ask_preset(1, 1).raw_msg]


@pytest.mark.asyncio
async def test_cancelled_command_is_not_sent():
    """Test that a command that nobody waits for any more is not sent."""
    bus = Bus()
    cancelled = bus.recall_and_wait(1, 1)
    kept = bus.recall_and_wait(2, 1)
    level = asyncio.create_task(
        bus.scheduler.send(
            DynetPacket.set_channel_level_packet(3, 1, 1, 0),
            Kind.COMMAND,
            sets=(3, 1),
        )
    )
    await asyncio.sleep(0)
    cancelled.cancel()
    level.cancel()
    await asyncio.sleep(0)
    bus.scheduler.add(ask_level(3, 1), Kind.STATE)
    bus.scheduler.connected()
    await kept
    await asyncio.sleep(1)
    assert [packet[1] for packet in bus.packets()] == [2, 3]
    # Also if it is the only one
    last = bus.recall_and_wait(1, 1)
    bus.recall(2, 2)
    await asyncio.sleep(0)
    last.cancel()
    await asyncio.sleep(1)
    assert [packet[1] for packet in bus.packets()] == [2]


@pytest.mark.asyncio
async def test_only_a_cancelled_command_waits():
    """Test that nothing is sent when nothing is wanted any more."""
    bus = Bus()
    task = bus.recall_and_wait(1, 1)
    await asyncio.sleep(0)
    task.cancel()
    await asyncio.sleep(0)
    bus.scheduler.connected()
    await asyncio.sleep(1)
    assert bus.packets() == []


@pytest.mark.asyncio
async def test_reconnect():
    """Test what is still sent after a long disconnect."""
    bus = Bus()
    bus.scheduler.connected()
    poll = DynetPacket.request_physical_state_packet(0xFD, 7, 0x12)
    bus.recall(1, 1)
    bus.scheduler.add(ask_preset(2, 1), Kind.REQUEST)
    bus.scheduler.add(ask_preset(3, 1), Kind.STATE)
    bus.scheduler.add(ask_preset(4, 1), Kind.STATE, is_refresh=True)
    bus.scheduler.add(poll, Kind.POLL)
    bus.scheduler.add(ask_preset(5, 1), Kind.COMMAND)
    bus.scheduler.add(DynetPacket(msg=poll.raw_msg), Kind.COMMAND)
    bus.scheduler.disconnected()
    await asyncio.sleep(11)
    command = bus.recall(6, 1)
    bus.scheduler.connected()
    await asyncio.sleep(2)
    assert bus.packets() == [
        ask_preset(5, 1).raw_msg,
        command,
        *raw(ask_preset(2, 1), ask_preset(3, 1)),
    ]
    assert bus.scheduler.take_dropped_areas() == {1, 4}


@pytest.mark.asyncio
async def test_stop():
    """Test that nothing is sent after closing, and who waits is told."""
    bus = Bus()
    bus.scheduler.connected()
    bus.recall(1, 1)
    waiting = bus.recall_and_wait(1, 2)
    await asyncio.sleep(0)
    bus.scheduler.stop()
    late = bus.recall_and_wait(1, 3)
    bus.recall(1, 4)
    for task in (waiting, late):
        with pytest.raises(NotConnectedError):
            await task
    await asyncio.sleep(1)
    assert bus.packets() == []
    # It can be used again
    bus.scheduler.start()
    bus.scheduler.connected()
    command = bus.recall(1, 1)
    await asyncio.sleep(1)
    assert bus.packets() == [command]


def test_without_an_event_loop():
    """Test that packets can be queued before there is an event loop."""
    bus = Bus(0)
    packet = bus.recall(1, 1)

    async def connect():
        bus.scheduler.connected()

    asyncio.run(connect())
    assert bus.packets() == [packet]


@pytest.mark.asyncio
async def test_packet_that_does_not_fit():
    """Test that it is refused, and does not block the others."""
    bus = Bus(0)
    bus.scheduler.connected()
    with pytest.raises(ValueError, match="does not fit"):
        bus.recall(300, 1)
    with pytest.raises(ValueError, match="does not fit"):
        await bus.scheduler.send(ask_preset(300, 1), Kind.REQUEST)
    assert bus.packets() == []
