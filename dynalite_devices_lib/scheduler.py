"""Decide what is sent to the bus and when, and which answers are still true.

The bus only takes a packet every 0.2 seconds, so everything that is sent shares
one queue. What a packet is for decides its place in it, and what happens to it
while there is no connection. This knows nothing about sockets.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import IntEnum
from itertools import count
import time

from .const import LOGGER, QUEUED_PACKET_TIMEOUT, REPORT_TIMEOUT
from .dynet import DynetPacket
from .errors import NotConnectedError
from .opcodes import OpcodeType

# A state on the bus: the preset of an area, or the level of a channel in it
type StateKey = tuple[int, int | None]


class Kind(IntEnum):
    """What a packet is for. The ones with a lower number are sent first."""

    # Changes something. These never overtake each other, and one that waited too
    # long for a connection is dropped: a light or lock that reacts minutes after
    # someone asked is worse than not at all. Raw packets count as commands.
    COMMAND = 0
    # Asks for a state for the application, which still wants a late answer
    REQUEST = 1
    # Asks for a state because the library wants to know it
    STATE = 2
    # Asks for a value that is asked for again and again
    POLL = 3
    # Asks for something that hardly ever changes, when nothing else waits
    LEARN = 4


@dataclass(eq=False, kw_only=True)
class _Item:
    """A packet that waits to be sent."""

    packet: DynetPacket
    kind: Kind
    queued_at: float
    # Counts up, to tell what was asked for before a command
    number: int = 0
    # What it asks for, if it is a query for a state
    asks: StateKey | None = None
    # What it changes, if it is a command that the library follows
    sets: StateKey | None = None
    # Whether it asks again after a reconnect. Nobody did anything then.
    is_refresh: bool = False
    # Called when it is sent, unless a newer command already changed the state
    on_sent: Callable[[], None] | None = None
    # Who waits until it is sent, and since when
    waiters: list[tuple[asyncio.Future[None], float]] = field(default_factory=list)
    # Whether it is also for someone who does not wait. The state follows such a
    # command as soon as it is given.
    is_unattended: bool = True

    @property
    def is_wanted(self) -> bool:
        """Return whether anyone still wants it, as a waiter can be cancelled."""
        return self.is_unattended or any(
            not waiter.done() for waiter, _ in self.waiters
        )

    def succeed(self) -> None:
        """Tell the waiters that they can go on."""
        for waiter, _ in self.waiters:
            if not waiter.done():
                waiter.set_result(None)


@dataclass(frozen=True, kw_only=True)
class _SentQuery:
    """A query that can still be answered."""

    deadline: float
    is_refresh: bool


@dataclass(frozen=True, kw_only=True)
class Answer:
    """What a report on the bus means, given what was sent."""

    # It may be from before a command, so it must not undo that
    is_outdated: bool = False
    # Only the library asked, after a reconnect
    is_refresh: bool = False


def _now() -> float:
    """Return the time of the event loop, or the same clock without a loop."""
    try:
        return asyncio.get_running_loop().time()
    except RuntimeError:
        return time.monotonic()


def _asked_state(packet: DynetPacket) -> StateKey | None:
    """Return which state a packet asks for, if any."""
    if packet.command == OpcodeType.REQUEST_PRESET.value:
        return (packet.area, None)
    if packet.command == OpcodeType.REQUEST_CHANNEL_LEVEL.value:
        return (packet.area, packet.data[0] + 1)
    return None


class Scheduler:
    """The queue of everything that has to be sent."""

    def __init__(self, send: Callable[[DynetPacket], None], delay: float) -> None:
        """Initialize with a function that sends, and the time between packets."""
        self._send = send
        self.delay = delay  # public for testing
        self._queue: list[_Item] = []
        self._numbers = count(1)
        self._connected = False
        self._stopped = False
        # Whether a connection was lost since the start
        self._was_lost = False
        self._last_sent: float | None = None
        self._send_timer: asyncio.TimerHandle | None = None
        self._expiry_timer: asyncio.TimerHandle | None = None
        # The queries that were not answered yet on this connection
        self._sent: dict[StateKey, list[_SentQuery]] = {}
        # The ones that may be answered with a state from before a command
        self._outdated: set[StateKey] = set()
        # Channels whose level was set on this connection
        self._levels_set: set[StateKey] = set()
        # Areas whose state may not be what the application thinks
        self._dropped_areas: set[int] = set()

    # What the connection tells

    def start(self) -> None:
        """Get ready for a first connection. What is waiting is kept."""
        self._stopped = False
        self._was_lost = False
        self._forget_connection()

    def connected(self) -> None:
        """Start sending. After a reconnect, drop what is not wanted any more."""
        if self._was_lost:
            self._expire()
            self._drop_stale()
            self._forget_connection()
        self._connected = True
        self._cancel_expiry()
        if self._last_sent is None:
            self._last_sent = _now()
        self._pump()

    def disconnected(self) -> None:
        """Hold everything until the next connection."""
        self._connected = False
        self._was_lost = True
        self._cancel_send()
        # The poller starts again with the next connection
        self._queue = [item for item in self._queue if item.kind is not Kind.POLL]
        # The answers got lost with the connection, so ask those areas again. One
        # that had the time to answer never will, so don't keep asking it. What
        # was read already is still handled, so don't forget the queries yet.
        now = _now()
        self._dropped_areas.update(
            area
            for (area, _), queries in self._sent.items()
            if any(query.is_refresh and now < query.deadline for query in queries)
        )
        self._schedule_expiry()

    def stop(self) -> None:
        """Drop everything, and also what is added from now on."""
        self._stopped = True
        self._connected = False
        self._cancel_send()
        self._cancel_expiry()
        queue, self._queue = self._queue, []
        for item in queue:
            self._fail(item)

    def answered(self, key: StateKey) -> Answer:
        """Return how to take the report of a state.

        An answer does not say which query it is for, and any of them can get
        lost. So if the application asked as well, the first answer is for the
        application, and the library's own query is what may stay unanswered.
        """
        now = _now()
        queries = [q for q in self._sent.pop(key, []) if now < q.deadline]
        # The state can already follow a command that still has to be sent
        is_ahead = any(item.is_unattended and item.sets == key for item in self._queue)
        if not queries:
            self._outdated.discard(key)
            return Answer(is_outdated=is_ahead)
        index = next((i for i, q in enumerate(queries) if not q.is_refresh), 0)
        query = queries.pop(index)
        is_outdated = is_ahead or key in self._outdated
        if queries:
            self._sent[key] = queries
        else:
            self._outdated.discard(key)
        return Answer(is_outdated=is_outdated, is_refresh=query.is_refresh)

    def take_dropped_areas(self) -> set[int]:
        """Return the areas to ask for their state, since the last time."""
        areas, self._dropped_areas = self._dropped_areas, set()
        return areas

    # What has to be sent

    def add(
        self,
        packet: DynetPacket,
        kind: Kind,
        *,
        sets: StateKey | None = None,
        is_refresh: bool = False,
    ) -> None:
        """Send a packet when it is its turn, without waiting for that.

        Raise ValueError if the values do not fit in a packet.
        """
        self._add(
            _Item(
                packet=packet,
                kind=kind,
                queued_at=_now(),
                asks=_asked_state(packet),
                sets=sets,
                is_refresh=is_refresh,
            )
        )

    async def send(
        self,
        packet: DynetPacket,
        kind: Kind,
        *,
        sets: StateKey | None = None,
        on_sent: Callable[[], None] | None = None,
    ) -> None:
        """Send a packet when it is its turn, and return once it is sent.

        Raise NotConnectedError if the connection is lost and the packet could
        not be sent within 10 seconds, or if the connection is closed. If this is
        cancelled before that, the packet is not sent.

        Raise ValueError if the values do not fit in a packet.
        """
        now = _now()
        waiter: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._add(
            _Item(
                packet=packet,
                kind=kind,
                queued_at=now,
                asks=_asked_state(packet),
                sets=sets,
                on_sent=on_sent,
                waiters=[(waiter, now)],
                is_unattended=False,
            )
        )
        await waiter

    def _add(self, item: _Item) -> None:
        """Put a packet in its place in the queue."""
        try:
            bytes(item.packet.raw_msg)
        except ValueError as err:
            # It would block everything after it
            raise ValueError(
                f"Packet {item.packet.raw_msg} has a value that does not fit"
            ) from err
        if self._stopped:
            self._fail(item)
            return
        item.number = next(self._numbers)
        if item.kind is Kind.STATE and self._is_level_known(item):
            return
        if item.kind is not Kind.COMMAND and self._merge(item):
            LOGGER.debug("Not sending a query that is waiting already: %s", item.packet)
            return
        position = sum(other.kind <= item.kind for other in self._queue)
        self._queue.insert(position, item)
        if item.sets and item.is_unattended:
            self._state_set(item.sets, item.number)
        if item.waiters and not self._connected:
            self._schedule_expiry()
        self._pump()

    def _merge(self, item: _Item) -> bool:
        """Return whether a query that waits already can serve for a new one.

        Commands go first, so its answer can't be from before a command that was
        given in between.
        """
        for other in self._queue:
            if (
                other.kind is Kind.COMMAND
                or other.packet.raw_msg != item.packet.raw_msg
            ):
                continue
            if item.kind < other.kind:
                self._queue.remove(other)  # the new one is sent earlier
                return False
            other.number = item.number
            other.waiters += item.waiters
            other.is_unattended |= item.is_unattended
            other.is_refresh &= item.is_refresh
            return True
        return False

    def _is_level_known(self, item: _Item) -> bool:
        """Return whether a channel need not be asked, as a command sets its level.

        The answer could be a level that is halfway the fade. A preset that is
        selected after the level changes it again, so then it has to be asked.
        """
        key = item.asks
        if key is None or key[1] is None:
            return False
        for other in reversed(self._queue):
            if other.is_wanted and other.sets in (key, (key[0], None)):
                return other.sets == key
        return item.is_refresh and key in self._levels_set

    def _state_set(self, key: StateKey, number: int) -> None:
        """Don't let anything that was asked before a command undo it.

        The gateway does not send our own commands back to us, so nothing would
        correct the state afterwards.
        """
        if key in self._sent:
            self._outdated.add(key)
        if key[1] is None:
            return
        # The level is known now, so there is no need to ask for it. A raw query
        # is left alone, as nothing is known about what it is for.
        for item in list(self._queue):
            if (
                item.asks == key
                and item.kind is not Kind.COMMAND
                and item.number < number
            ):
                self._queue.remove(item)
                item.succeed()

    # Sending

    def _pump(self) -> None:
        """Send the next packet, now or as soon as the bus can take it."""
        if not self._connected or self._send_timer is not None or not self._queue:
            return
        assert self._last_sent is not None
        wait = self._last_sent + self.delay - _now()
        if wait > 0:
            self._schedule_send(wait)
        else:
            self._send_next()

    def _schedule_send(self, wait: float) -> None:
        """Send the next packet after a while."""
        loop = asyncio.get_running_loop()
        self._send_timer = loop.call_later(wait, self._send_next)

    def _send_next(self) -> None:
        """Send the first packet that is still wanted."""
        self._send_timer = None
        self._queue = [item for item in self._queue if item.is_wanted]
        if not self._queue:
            return
        item = self._queue.pop(0)
        self._send(item.packet)
        self._last_sent = _now()
        if self._queue:
            self._schedule_send(self.delay)
        # Whether the state already follows a newer command
        is_overtaken = any(
            other.is_unattended and other.sets in (item.sets, item.asks)
            for other in self._queue
            if other.sets is not None
        )
        if item.asks is not None:
            self._sent.setdefault(item.asks, []).append(
                _SentQuery(
                    deadline=self._last_sent + REPORT_TIMEOUT,
                    is_refresh=item.is_refresh,
                )
            )
            if is_overtaken:
                self._outdated.add(item.asks)
            else:
                # Its answer is newer than any command so far, and must be used
                self._outdated.discard(item.asks)
        if item.sets is not None:
            self._state_set(item.sets, item.number)
            if item.sets[1] is None:
                self._levels_set = {
                    key for key in self._levels_set if key[0] != item.sets[0]
                }
            else:
                self._levels_set.add(item.sets)
        if item.on_sent is not None and not is_overtaken:
            item.on_sent()
        item.succeed()

    def _cancel_send(self) -> None:
        """Don't send the next packet yet."""
        if self._send_timer is not None:
            self._send_timer.cancel()
            self._send_timer = None

    # Without a connection

    def _forget_connection(self) -> None:
        """Forget what was sent on the last connection, which can't be answered."""
        self._sent = {}
        self._outdated = set()
        self._levels_set = set()

    def _schedule_expiry(self) -> None:
        """Wake up when someone has waited too long for a connection."""
        self._cancel_expiry()
        since = [since for item in self._queue for _, since in item.waiters]
        if since:
            wait = min(since) + QUEUED_PACKET_TIMEOUT - _now()
            self._expiry_timer = asyncio.get_running_loop().call_later(
                max(wait, 0), self._expire_and_reschedule
            )

    def _cancel_expiry(self) -> None:
        """Let everyone wait."""
        if self._expiry_timer is not None:
            self._expiry_timer.cancel()
            self._expiry_timer = None

    def _expire_and_reschedule(self) -> None:
        """Handle that the first one has waited too long."""
        self._expiry_timer = None
        self._expire()
        self._schedule_expiry()

    def _expire(self) -> None:
        """Tell the ones that waited too long that it was not sent."""
        # A timer can be a moment early
        cutoff = _now() - QUEUED_PACKET_TIMEOUT + 0.001
        for item in list(self._queue):
            late = [waiter for waiter in item.waiters if waiter[1] <= cutoff]
            for waiter, _ in late:
                self._fail_waiter(waiter)
            item.waiters = [waiter for waiter in item.waiters if waiter not in late]
            if late and not item.is_unattended and not item.waiters:
                self._drop(item)

    def _drop_stale(self) -> None:
        """Drop what should not be sent any more after a reconnect.

        That is a command that was given too long ago, and the queries that
        followed an earlier reconnect, because everything is asked again now.
        """
        cutoff = _now() - QUEUED_PACKET_TIMEOUT
        dropped = 0
        for item in list(self._queue):
            if item.is_refresh:
                self._drop(item)
            elif (
                item.kind is Kind.COMMAND
                and item.asks is None  # a raw query does no harm when it is late
                and item.queued_at < cutoff
            ):
                self._drop(item)
                dropped += 1
        if dropped:
            LOGGER.warning(
                "Dropped %d Dynet packet(s) queued more than %s seconds ago "
                "while disconnected",
                dropped,
                QUEUED_PACKET_TIMEOUT,
            )

    def _drop(self, item: _Item) -> None:
        """Don't send a packet, and ask for the state of its area instead."""
        self._queue.remove(item)
        if not item.packet.is_device_packet:
            self._dropped_areas.add(item.packet.area)

    def _fail(self, item: _Item) -> None:
        """Tell everyone who waits for a packet that it is not sent."""
        for waiter, _ in item.waiters:
            self._fail_waiter(waiter)

    @staticmethod
    def _fail_waiter(waiter: asyncio.Future[None]) -> None:
        """Tell someone who waits that it is not sent."""
        if not waiter.done():
            waiter.set_exception(
                NotConnectedError("Not sent, as there is no connection to the gateway")
            )
