"""An event loop whose clock only moves when there is nothing left to do.

A sleep ends as soon as everything that was due before it has run, so tests that
depend on time are fast, and a busy computer does not change what they see. The
sockets are real. Data over the loopback interface usually arrives at once, but not
always, so it is given a moment before the clock moves.
"""

import asyncio
from collections.abc import Callable
import selectors
from typing import Any

# How long to wait for the sockets, in real seconds, before the clock moves
GRACE = 0.005
# A real clock never stands still, and waiting for a rounding error relies on that
TICK = 1e-6


class VirtualClockSelector(selectors.DefaultSelector):
    """Move the clock instead of waiting."""

    def __init__(self) -> None:
        """Initialize the clock."""
        super().__init__()
        self.now = 1000.0

    def select(self, timeout: float | None = None) -> list[Any]:
        """Return the sockets that are ready, or move the clock by the timeout."""
        self.now += TICK
        if timeout is None or timeout <= 0:
            return super().select(timeout)
        if ready := super().select(GRACE):
            return ready
        self.now += timeout
        return []


class VirtualClockEventLoop(asyncio.SelectorEventLoop):
    """An event loop with its own clock."""

    def __init__(self) -> None:
        """Initialize the loop."""
        self._virtual_clock = VirtualClockSelector()
        super().__init__(self._virtual_clock)

    def time(self) -> float:
        """Return the time on the loop's clock."""
        return self._virtual_clock.now

    async def run_in_executor(  # type: ignore[override]
        self, executor: Any, func: Callable[..., Any], *args: Any
    ) -> Any:
        """Run in the loop itself, as the clock does not wait for a thread."""
        return func(*args)
