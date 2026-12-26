"""Class to represent an event on the Dynet network."""

import json
from typing import Any


class DynetEvent:
    """Class to represent an event on the Dynet network."""

    def __init__(self, event_type: str, data: dict[str, Any] | None = None) -> None:
        """Initialize the event."""
        self.event_type = event_type.upper() if event_type else None
        self.data = data
        # Whether this answers a query that the library sent after a reconnect.
        # Nobody did anything then, so only the state is updated.
        self.is_refresh = False

    def __repr__(self):
        """Print the event."""
        return json.dumps(self.__dict__)
