"""Tests for the check of what discovery can still find."""

import pytest

from dynalite_devices_lib.network_config import (
    AreaConfig,
    ChannelConfig,
    NetworkConfig,
    TimedCoverConfig,
)

from .test_reconcile import COVER, LAMP, ROOM, App


def can_discover(app, area, item):
    """Return what the network says for a channel and a preset."""
    network = app.dyn.network
    return (
        network.can_discover_channel(area, item),
        network.can_discover_preset(area, item),
    )


@pytest.mark.parametrize(
    ("areas", "autodiscover", "expected"),
    [
        pytest.param({}, False, False, id="off"),
        pytest.param({}, True, True, id="on, area not configured"),
        pytest.param({"1": LAMP}, True, True, id="on, configured area"),
        pytest.param({"1": LAMP}, False, False, id="off, configured area"),
        pytest.param({"1": ROOM}, True, False, id="on, room template"),
        pytest.param({"1": COVER}, True, False, id="on, cover template"),
        pytest.param({"1": ROOM}, False, False, id="off, template"),
        pytest.param({"2": ROOM}, True, True, id="template in another area"),
    ],
)
def test_never_seen(areas, autodiscover, expected):
    """Test the answer for items never seen, and that bus traffic agrees with it."""
    app = App()
    app.configure(areas, autodiscover=autodiscover)
    assert can_discover(app, 1, 7) == (expected, expected)
    # Nothing was sent to ask
    app.dyn._dynalite.assert_not_called()
    assert not app.dyn._dynalite.method_calls
    # What the bus brings appears exactly when the check said so
    assert app.channel(1, 7) == (["1_channel_7"] if expected else [])
    assert app.preset(1, 7) == (["1_preset_7"] if expected else [])


def test_configured_items_in_a_template_area():
    """Test that a template hides what is discovered, not what is configured."""
    app = App()
    added, _, _ = app.configure(
        {"1": {**ROOM, "channel": {"3": {}}}}, autodiscover=True
    )
    # The configured channel is there, but discovery could not add it
    assert "1_channel_3" in added
    assert can_discover(app, 1, 3) == (False, False)
    # Nor one that is not configured
    assert can_discover(app, 1, 5) == (False, False)
    assert app.channel(1, 5) == []


def test_template_added_later():
    """Test that a discovered channel goes when its area gets a template."""
    app = App()
    app.configure(autodiscover=True)
    assert app.channel(1, 5) == ["1_channel_5"]
    assert can_discover(app, 1, 5) == (True, True)
    assert app.configure({"1": ROOM}, autodiscover=True)[2] == ["1_channel_5"]
    assert can_discover(app, 1, 5) == (False, False)
    # And comes back without it
    assert app.configure({"1": {}}, autodiscover=True)[0] == ["1_channel_5"]
    assert can_discover(app, 1, 5) == (True, True)


def test_autodiscover_turned_off():
    """Test that discovery finds nothing new once it is turned off.

    What it found before stays, as the README says.
    """
    app = App()
    app.configure(autodiscover=True)
    assert app.channel(1, 5) == ["1_channel_5"]
    app.configure(autodiscover=False)
    assert can_discover(app, 1, 5) == (False, False)
    assert can_discover(app, 1, 6) == (False, False)
    assert list(app.dyn.network.areas[1].channels) == [5]
    assert app.channel(1, 6) == []


def test_removed_channel_found_again():
    """Test that a channel removed from the configuration comes back as the check says."""
    app = App(handles_removal=False)
    app.configure({"1": LAMP}, autodiscover=True)
    app.configure({"1": {}}, autodiscover=True)
    assert can_discover(app, 1, 1) == (True, True)
    app.channel(1, 1)
    assert list(app.dyn.network.areas[1].channels) == [1]


def test_removed_channel_not_found_again_in_template_area():
    """Test the same in an area that got a template: it stays out."""
    app = App(handles_removal=False)
    app.configure({"1": LAMP}, autodiscover=True)
    app.configure({"1": ROOM}, autodiscover=True)
    assert can_discover(app, 1, 1) == (False, False)
    app.channel(1, 1)
    assert 1 not in app.dyn.network.areas[1].channels


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        pytest.param(NetworkConfig(), False, id="off"),
        pytest.param(NetworkConfig(discover=True), True, id="on"),
        pytest.param(
            NetworkConfig(
                discover=True,
                areas={1: AreaConfig(channels={3: ChannelConfig(name="Lamp")})},
            ),
            True,
            id="on, configured area",
        ),
        pytest.param(
            NetworkConfig(
                discover=True, areas={1: AreaConfig(cover=TimedCoverConfig())}
            ),
            False,
            id="on, cover",
        ),
    ],
)
def test_typed_config(config, expected):
    """Test the answer after a typed configuration."""
    app = App()
    app.dyn.network.configure(config)
    assert can_discover(app, 1, 7) == (expected, expected)
    assert app.channel(1, 7) == (["1_channel_7"] if expected else [])
