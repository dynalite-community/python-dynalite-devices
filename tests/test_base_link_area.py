"""Tests for presets that reach an area through its channels' base link area.

A load controller moves a channel on a preset of its base link area as on one of
its own area, and the bus carries nothing for the channel's area.
"""

import pytest

from dynalite_devices_lib.config import DynaliteConfig
import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.dynalite_devices import DynaliteNotification
from dynalite_devices_lib.dynet import DynetPacket
from dynalite_devices_lib.network import PresetRecalled
from dynalite_devices_lib.network_config import AreaConfig, ChannelConfig, NetworkConfig

from .common import packet_notification, preset_notification
from .test_compatibility import ignore_callbacks, sent

BLA = 97


def linked(bla=BLA):
    """Return the settings of a channel with a base link area."""
    return {dyn_const.CONF_BASE_LINK_AREA: bla}


def config_with(active=dyn_const.ACTIVE_OFF, **areas):
    """Return a configuration with the given areas, and no default presets."""
    return {
        dyn_const.CONF_ACTIVE: active,
        dyn_const.CONF_AREA: {
            area.removeprefix("a"): {dyn_const.CONF_NO_DEFAULT: True, **settings}
            for area, settings in areas.items()
        },
    }


# Area 2 is all linked, area 3 only partly, area 5 to another base link area, and
# area 6 has no channels.
LINKED_AREAS = {
    "a2": {
        dyn_const.CONF_TEMPLATE: dyn_const.CONF_ROOM,
        dyn_const.CONF_CHANNEL: {"1": linked(), "2": linked()},
    },
    "a3": {
        dyn_const.CONF_PRESET: {"1": {}, "4": {}},
        dyn_const.CONF_CHANNEL: {"1": linked(), "2": {}},
    },
    "a5": {
        dyn_const.CONF_PRESET: {"1": {}, "4": {}},
        dyn_const.CONF_CHANNEL: {"1": linked(96)},
    },
    "a6": {dyn_const.CONF_PRESET: {"1": {}, "4": {}}},
}


async def start(gateway, config):
    """Configure and connect, and return the devices by their unique ID."""
    gateway.new_dev_func.reset_mock()
    gateway.dyn_dev.configure(config)
    devices = gateway.new_dev_func.mock_calls[0][1][0]
    assert await gateway.async_setup_dyn_dev()
    await gateway.check_single_update(None)
    return {
        device.unique_id.removeprefix("dynalite_area_"): device for device in devices
    }


def linked_notification(area, preset, source_area=BLA):
    """Create a notification for a preset that reached an area from another one."""
    return DynaliteNotification(
        dyn_const.NOTIFICATION_PRESET,
        {
            dyn_const.CONF_AREA: area,
            dyn_const.CONF_PRESET: preset,
            dyn_const.CONF_SOURCE_AREA: source_area,
        },
    )


def current_preset(gateway, area):
    """Return the number of the current preset of an area, or None."""
    preset = gateway.dyn_dev.network.areas[area].current_preset
    return preset and preset.number


async def turn_on(gateway, *areas):
    """Select preset 1 in the areas, and forget what that caused."""
    for area in areas:
        await gateway.receive(DynetPacket.select_area_preset_packet(area, 1, 0))
    ignore_callbacks(gateway)


@pytest.mark.asyncio
async def test_preset_reaches_linked_area(mock_gateway):
    """Test that only an area whose channels are all linked takes the preset.

    In the partly linked area, the channels are now in different presets, so it
    shows none, and gets no notification.
    """
    config = config_with(**LINKED_AREAS)
    config[dyn_const.CONF_DEFAULT_PRESET_LEVELS] = True
    devices = await start(mock_gateway, config)
    room = devices["2_room_switch"]
    await turn_on(mock_gateway, 2, 3, 5, 6)
    assert room.is_on
    recalled = []
    mock_gateway.dyn_dev.network.subscribe_presets(recalled.append)
    packet = DynetPacket.select_area_preset_packet(BLA, 4, 0)
    await mock_gateway.receive(packet)
    assert not room.is_on
    assert current_preset(mock_gateway, 2) == 4
    assert current_preset(mock_gateway, 3) is None
    assert not devices["3_preset_1"].is_on
    assert not devices["3_preset_4"].is_on
    for area in (5, 6):
        assert current_preset(mock_gateway, area) == 1
        assert devices[f"{area}_preset_1"].is_on
        assert not devices[f"{area}_preset_4"].is_on
    # The linked channels, also the one of area 3, go to the factory level of 4
    linked_channels = ["2_channel_1", "2_channel_2", "3_channel_1"]
    await mock_gateway.check_updates(
        [room, devices["3_preset_1"], *(devices[c] for c in linked_channels)], True
    )
    await mock_gateway.check_notifications(
        [
            packet_notification(packet.raw_msg),
            preset_notification(BLA, 4),
            linked_notification(2, 4),
        ]
    )
    assert recalled == [
        PresetRecalled(area=BLA, preset=4),
        PresetRecalled(area=2, preset=4, source_area=BLA),
    ]


@pytest.mark.asyncio
async def test_own_command_reaches_linked_area(mock_gateway):
    """Test that a preset the library sends to a base link area counts too."""
    devices = await start(mock_gateway, config_with(**LINKED_AREAS))
    await turn_on(mock_gateway, 2)
    mock_gateway.dyn_dev.select_preset(BLA, 4, 0)
    assert await sent(mock_gateway) == [
        DynetPacket.select_area_preset_packet(BLA, 4, 0).msg.hex()
    ]
    assert not devices["2_room_switch"].is_on
    await mock_gateway.check_notifications(
        [preset_notification(BLA, 4), linked_notification(2, 4)]
    )
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_report_does_not_reach_linked_area(mock_gateway):
    """Test that a reported preset of a base link area moves nothing else.

    It is only the answer of a channel of that area.
    """
    devices = await start(mock_gateway, config_with(**LINKED_AREAS))
    await turn_on(mock_gateway, 2)
    packet = DynetPacket.report_area_preset_packet(BLA, 4)
    await mock_gateway.receive(packet)
    assert devices["2_room_switch"].is_on
    assert current_preset(mock_gateway, 2) == 1
    await mock_gateway.check_notifications(
        [packet_notification(packet.raw_msg), preset_notification(BLA, 4)]
    )
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_no_base_link_area_no_change(mock_gateway):
    """Test that without the setting, a preset of another area changes nothing."""
    area = {
        dyn_const.CONF_TEMPLATE: dyn_const.CONF_ROOM,
        dyn_const.CONF_CHANNEL: {"1": {}, "2": {}},
    }
    devices = await start(mock_gateway, config_with(a2=area))
    await turn_on(mock_gateway, 2)
    packet = DynetPacket.select_area_preset_packet(BLA, 4, 0)
    await mock_gateway.receive(packet)
    assert devices["2_room_switch"].is_on
    await mock_gateway.check_notifications(
        [packet_notification(packet.raw_msg), preset_notification(BLA, 4)]
    )


@pytest.mark.asyncio
async def test_active_on_asks_linked_channels(mock_gateway):
    """Test that with active on, a linked area's channels are asked as for its own.

    The partly linked area is not asked.
    """
    await start(mock_gateway, config_with(dyn_const.ACTIVE_ON, **LINKED_AREAS))
    await sent(mock_gateway)  # the queries at startup
    ignore_callbacks(mock_gateway)
    await mock_gateway.receive(DynetPacket.select_area_preset_packet(BLA, 4, 0))
    assert await sent(mock_gateway) == [
        DynetPacket.request_channel_level_packet(2, channel).msg.hex()
        for channel in (1, 2)
    ]
    ignore_callbacks(mock_gateway)


@pytest.mark.parametrize(
    ("value", "result"),
    [(97, 97), ("97", 97), ("0x61", 97), (97.0, 97), (255, 255), (1, 1)],
)
def test_base_link_area_config(value, result):
    """Test the values a base link area can have."""
    channel = DynaliteConfig.configure_channel(1, linked(value), 0)
    assert channel[dyn_const.CONF_BASE_LINK_AREA] == result


def test_base_link_area_config_default():
    """Test that a channel has no base link area unless it is set."""
    assert dyn_const.CONF_BASE_LINK_AREA not in DynaliteConfig.configure_channel(
        1, {}, 0
    )
    channel = DynaliteConfig.configure_channel(1, linked(None), 0)
    assert dyn_const.CONF_BASE_LINK_AREA not in channel


@pytest.mark.parametrize("value", [0, 256, -1, "x", 97.5])
def test_base_link_area_config_invalid(value):
    """Test that area 0, which is all areas, and non-areas are refused."""
    with pytest.raises(ValueError):
        DynaliteConfig({dyn_const.CONF_AREA: {"2": {"channel": {"1": linked(value)}}}})


@pytest.mark.parametrize("value", [0, 256])
def test_typed_base_link_area_invalid(value):
    """Test that the typed configuration refuses the same values."""
    with pytest.raises(ValueError):
        ChannelConfig(base_link_area=value)


def test_typed_base_link_area():
    """Test that the typed configuration sets the same base link area."""
    network = NetworkConfig(
        areas={
            2: AreaConfig(
                channels={1: ChannelConfig(base_link_area=BLA), 2: ChannelConfig()}
            )
        }
    )
    channels = DynaliteConfig.from_network(network, {}).area[2][dyn_const.CONF_CHANNEL]
    assert channels[1][dyn_const.CONF_BASE_LINK_AREA] == BLA
    assert dyn_const.CONF_BASE_LINK_AREA not in channels[2]
