"""Errors that an application can handle."""


class NotConnectedError(ConnectionError):
    """Something was not sent, because there is no connection to the gateway."""
