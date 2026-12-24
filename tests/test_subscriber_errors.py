"""Tests that a subscriber that fails does not stop the library."""

import logging
from unittest.mock import Mock

import pytest

import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.network import PresetRecalled, Subscribers
from dynalite_devices_lib.network_config import NetworkConfig

from .common import preset_notification
from .test_network_config import KIDS_ROOM
from .test_network_events import wait_for_calls
from .test_reconcile import PRESETS, App


def failing():
    """Return a callback that raises."""
    return Mock(side_effect=RuntimeError("broken subscriber"))


def assert_logged(caplog, number=1):
    """Check that the error of the subscriber was logged with its traceback."""
    records = [record for record in caplog.records if record.exc_info]
    assert len(records) == number
    for record in records:
        assert record.levelno == logging.ERROR
        assert "broken subscriber" in str(record.exc_info[1])


def test_others_still_called(caplog):
    """Test that the subscribers after a failing one are still called."""
    subscribers = Subscribers[int]()
    first = failing()
    second = Mock()
    subscribers.add(first)
    subscribers.add(second)
    subscribers.tell(3)
    first.assert_called_once_with(3)
    second.assert_called_once_with(3)
    assert_logged(caplog)


def test_preset_still_handled(caplog):
    """Test that a failing area subscriber stops neither the event nor the others."""
    app = App()
    app.configure({"1": PRESETS})
    network = app.dyn.network
    notification_func = app.dyn._notification_func
    notification_func.reset_mock()
    network.areas[1].subscribe(failing())
    other = Mock()
    network.areas[1].subscribe(other)
    on_preset = failing()
    other_preset = Mock()
    network.subscribe_presets(on_preset)
    network.subscribe_presets(other_preset)
    app.preset(1, 4)
    other.assert_called_once_with()
    assert network.areas[1].current_preset is network.areas[1].presets[4]
    notification_func.assert_called_once_with(preset_notification(1, 4))
    other_preset.assert_called_once_with(PresetRecalled(area=1, preset=4))
    assert_logged(caplog, 2)


def test_configure_still_done(caplog):
    """Test that configure finishes, and returns the changes."""
    app = App()
    network = app.dyn.network
    network.subscribe_changes(failing())
    other = Mock()
    network.subscribe_changes(other)
    changes = network.configure(NetworkConfig(areas={12: KIDS_ROOM}))
    assert network.areas[12] in changes.added
    other.assert_called_once_with(changes)
    assert_logged(caplog)


@pytest.mark.asyncio
async def test_reset_still_closes(mock_gateway, caplog):
    """Test that async_reset still closes the connection."""
    mock_gateway.configure_dyn_dev(
        {
            dyn_const.CONF_ACTIVE: False,
            dyn_const.CONF_AREA: {"1": {"nodefault": True, **PRESETS}},
        },
        2,
    )
    network = mock_gateway.dyn_dev.network
    on_connection = Mock(side_effect=lambda connected: connected or 1 / 0)
    network.subscribe_connection(on_connection)
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    await wait_for_calls(on_connection, 1)
    writer = mock_gateway.dyn_dev._dynalite._writer

    await mock_gateway.dyn_dev.async_reset()
    assert on_connection.call_count == 2
    assert not network.connected
    assert writer.is_closing()
    records = [record for record in caplog.records if record.exc_info]
    assert len(records) == 1
    assert isinstance(records[0].exc_info[1], ZeroDivisionError)
    mock_gateway.update_dev_func.reset_mock()
