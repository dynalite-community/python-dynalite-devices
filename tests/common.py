"""Common functions for Dynalite tests."""

import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.dynalite_devices import DynaliteNotification


def packet_notification(packet):
    """Create a notification for a Dynalite packet."""
    return DynaliteNotification(
        dyn_const.NOTIFICATION_PACKET,
        {dyn_const.NOTIFICATION_PACKET: packet},
    )


def preset_notification(area, preset):
    """Create a notification for a preset that is selected."""
    return DynaliteNotification(
        dyn_const.NOTIFICATION_PRESET,
        {dyn_const.CONF_AREA: area, dyn_const.CONF_PRESET: preset},
    )


def hold_packets(mock_gateway):
    """Let everything from now on wait in the queue."""
    mock_gateway.dyn_dev._dynalite.scheduler.delay = 60


def release_packets(mock_gateway, delay=0):
    """Send what waits in the queue."""
    scheduler = mock_gateway.dyn_dev._dynalite.scheduler
    scheduler.delay = delay
    scheduler._cancel_send()
    scheduler._pump()


def waiting_packets(mock_gateway):
    """Return the packets that wait in the queue, in the order they are sent."""
    return [
        bytes(item.packet.msg)
        for item in mock_gateway.dyn_dev._dynalite.scheduler._queue
    ]
