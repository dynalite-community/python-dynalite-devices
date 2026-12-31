"""Tests for the temperature setpoint of an area."""

import pytest

from dynalite_devices_lib.config import DynaliteConfig
import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.dynet import DynetPacket
from dynalite_devices_lib.network import NotConnectedError
from dynalite_devices_lib.network_config import AreaConfig, NetworkConfig

SETPOINT = 0x0D
ROOM_TEMPERATURE = 0x0C


def frame(area, preference, opcode, whole, hundredths, join):
    """Return a whole logical packet, with its checksum."""
    msg = [0x1C, area, preference, opcode, whole, hundredths, join]
    return bytes([*msg, DynetPacket.calc_sum(msg)])


def office(active=False, **settings):
    """Return a configuration with one area, 193, with one channel."""
    return {
        dyn_const.CONF_ACTIVE: active,
        dyn_const.CONF_AREA: {
            "193": {
                dyn_const.CONF_NO_DEFAULT: True,
                dyn_const.CONF_CHANNEL: {"1": {}},
                **settings,
            }
        },
    }


async def start(gateway, config):
    """Configure and connect, and return area 193 and its devices."""
    devices = gateway.configure_dyn_dev(config, 1)
    assert await gateway.async_setup_dyn_dev()
    await gateway.check_single_update(None)
    return gateway.dyn_dev.network.areas[193], devices


async def receive(gateway, message):
    """Receive a packet from the bus, and ignore the raw packet notification."""
    await gateway.receive_message(message)
    gateway.notification_func.reset_mock()


@pytest.mark.parametrize(
    ("setpoint", "whole", "hundredths"),
    [
        (24, 24, 0),
        (24.5, 24, 50),
        (23.45, 23, 45),
        (22.004, 22, 0),
        (127.99, 127, 99),
        (-12.25, 0x8C, 25),
        (-0.001, 0, 0),  # rounds to 0, which has no sign
    ],
)
def test_packet(setpoint, whole, hundredths):
    """Test the encoding of a setpoint, also with its join."""
    packet = DynetPacket.set_user_preference_temperature_packet(
        193, SETPOINT, setpoint, 0xFE
    )
    assert bytes(packet.msg) == frame(193, SETPOINT, 0x48, whole, hundredths, 0xFE)


def test_packet_from_research():
    """Test the frame that the AC panel bridges send today, display 24 in area 193."""
    packet = DynetPacket.set_user_preference_temperature_packet(193, SETPOINT, 24, 0xFE)
    assert packet.msg.hex(" ") == "1c c1 0d 48 18 00 fe b8"


def test_other_packets_keep_join_ff():
    """Test that packets without a join still end in 0xFF."""
    assert DynetPacket.set_channel_level_packet(12, 1, 1, 0).raw_msg[6] == 0xFF
    assert DynetPacket(area=12, command=0, data=[0, 0, 0]).raw_msg[6] == 0xFF


def test_dict_config():
    """Test the setting in the dict configuration."""
    areas = DynaliteConfig(
        {
            dyn_const.CONF_AREA: {
                "190": {dyn_const.CONF_NAME: "Office", dyn_const.CONF_SETPOINT: True},
                "191": {
                    dyn_const.CONF_SETPOINT: True,
                    dyn_const.CONF_SETPOINT_JOIN: "0xFE",
                },
                "192": {dyn_const.CONF_SETPOINT: True, "setpoint_join": 254},
                "193": {dyn_const.CONF_NAME: "Office"},
                "194": {dyn_const.CONF_SETPOINT: False, "setpoint_join": 254},
            }
        }
    ).area
    assert [
        (areas[area].get("setpoint"), areas[area].get("setpoint_join"))
        for area in range(190, 195)
    ] == [(True, 0xFF), (True, 0xFE), (True, 0xFE), (None, None), (None, None)]
    # The other settings are as they were
    assert {
        key: value for key, value in areas[190].items() if "setpoint" not in key
    } == areas[193]
    with pytest.raises(ValueError, match="setpoint_join must be 0-255"):
        DynaliteConfig(
            {
                dyn_const.CONF_AREA: {
                    "190": {"setpoint": True, "setpoint_join": 256},
                }
            }
        )


def test_typed_config():
    """Test the setting in the typed configuration and its dict form."""
    assert (AreaConfig().setpoint, AreaConfig().setpoint_join) == (False, 0xFF)
    with pytest.raises(ValueError, match="A join is 0-255"):
        AreaConfig(setpoint=True, setpoint_join=256)
    with pytest.raises(ValueError, match="A join is 0-255"):
        AreaConfig(setpoint_join=-1)
    areas = DynaliteConfig.from_network(
        NetworkConfig(
            areas={
                190: AreaConfig(setpoint=True, setpoint_join=0xFE),
                191: AreaConfig(setpoint_join=0xFE),
            }
        ),
        {},
    ).area
    assert (areas[190]["setpoint"], areas[190]["setpoint_join"]) == (True, 0xFE)
    assert "setpoint" not in areas[191] and "setpoint_join" not in areas[191]


@pytest.mark.asyncio
async def test_setpoint_from_bus(mock_gateway):
    """Test that the setpoint follows the panels and reports, and is announced."""
    area, _ = await start(mock_gateway, office(setpoint=True))
    assert area.has_setpoint
    assert area.setpoint is None
    seen = []
    unsubscribe = area.subscribe(lambda: seen.append(area.setpoint))
    # A press on a panel, with join FE
    await receive(mock_gateway, frame(193, SETPOINT, 0x48, 24, 50, 0xFE))
    assert area.setpoint == 24.5
    # The same again is no change
    await receive(mock_gateway, frame(193, SETPOINT, 0x48, 24, 50, 0xFF))
    # A report of the setpoint
    await receive(mock_gateway, frame(193, SETPOINT, 0x4A, 0x81, 25, 0xFF))
    assert area.setpoint == -1.25
    # Not the setpoint, an invalid one, or another area
    await receive(mock_gateway, frame(193, ROOM_TEMPERATURE, 0x4A, 26, 0, 0xFF))
    await receive(mock_gateway, frame(193, SETPOINT, 0x48, 26, 100, 0xFF))
    await receive(mock_gateway, frame(194, SETPOINT, 0x48, 26, 0, 0xFF))
    assert area.setpoint == -1.25
    assert seen == [24.5, -1.25]
    assert 194 not in mock_gateway.dyn_dev.network.areas
    unsubscribe()


@pytest.mark.asyncio
async def test_set_setpoint(mock_gateway):
    """Test setting the setpoint with the configured join, also to the same value."""
    area, _ = await start(mock_gateway, office(setpoint=True, setpoint_join=0xFE))
    seen = []
    area.subscribe(lambda: seen.append(area.setpoint))
    await area.set_setpoint(23.45)
    assert area.setpoint == 23.45
    await mock_gateway.check_single_write(
        DynetPacket(msg=list(frame(193, SETPOINT, 0x48, 23, 45, 0xFE)))
    )
    # Sent again, as a panel may have lost it, but no change
    await area.set_setpoint(23.45)
    await mock_gateway.check_single_write(
        DynetPacket(msg=list(frame(193, SETPOINT, 0x48, 23, 45, 0xFE)))
    )
    assert seen == [23.45]
    for value in (128, -128, float("nan")):
        with pytest.raises(ValueError, match="is not between"):
            await area.set_setpoint(value)
    await mock_gateway.check_writes([])


@pytest.mark.asyncio
async def test_set_setpoint_default_join(mock_gateway):
    """Test that the join is FF unless configured."""
    area, _ = await start(mock_gateway, office(setpoint=True))
    await area.set_setpoint(-5)
    await mock_gateway.check_single_write(
        DynetPacket(msg=list(frame(193, SETPOINT, 0x48, 0x85, 0, 0xFF)))
    )
    assert area.setpoint == -5


@pytest.mark.asyncio
async def test_not_connected(mock_gateway):
    """Test that a setpoint is not set without a connection."""
    mock_gateway.configure_dyn_dev(office(setpoint=True), 1)
    area = mock_gateway.dyn_dev.network.areas[193]
    with pytest.raises(NotConnectedError):
        await area.set_setpoint(24)
    assert area.setpoint is None


@pytest.mark.asyncio
async def test_without_setpoint(mock_gateway):
    """Test that an area without the setting has no setpoint and sends nothing."""
    area, _ = await start(mock_gateway, office())
    assert not area.has_setpoint
    seen = []
    area.subscribe(lambda: seen.append(area.setpoint))
    await receive(mock_gateway, frame(193, SETPOINT, 0x48, 24, 0, 0xFE))
    assert area.setpoint is None
    with pytest.raises(ValueError, match="has no setpoint"):
        await area.set_setpoint(24)
    await mock_gateway.check_writes([])
    assert seen == []


@pytest.mark.asyncio
async def test_same_devices_and_queries(mock_gateway):
    """Test that the setting adds no devices and no queries."""
    devices = mock_gateway.configure_dyn_dev(office(active=True, setpoint=True), 1)
    assert [device.unique_id for device in devices] == ["dynalite_area_193_channel_1"]
    assert await mock_gateway.async_setup_dyn_dev()
    await mock_gateway.check_single_update(None)
    await mock_gateway.check_writes(
        [
            DynetPacket.request_area_preset_packet(193, 1),
            DynetPacket.request_channel_level_packet(193, 1),
        ]
    )
    # Turning it off and on again changes no device
    mock_gateway.configure_dyn_dev(office(active=True), 0)
    mock_gateway.configure_dyn_dev(office(active=True, setpoint=True), 0)
    await mock_gateway.check_writes([])


@pytest.mark.asyncio
async def test_changes(mock_gateway):
    """Test that the setting counts as a change of the area."""
    network = mock_gateway.dyn_dev.network
    network.configure(NetworkConfig(areas={193: AreaConfig()}))
    area = network.areas[193]
    changes = network.configure(
        NetworkConfig(areas={193: AreaConfig(setpoint=True, setpoint_join=0xFE)})
    )
    assert changes.updated == (area,)
    assert area.has_setpoint
    changes = network.configure(
        NetworkConfig(areas={193: AreaConfig(setpoint=True, setpoint_join=0xFF)})
    )
    assert changes.updated == (area,)
    assert (
        network.configure(NetworkConfig(areas={193: AreaConfig(setpoint=True)}))
        == type(changes)()
    )
    changes = network.configure(NetworkConfig(areas={193: AreaConfig()}))
    assert changes.updated == (area,)
    assert not area.has_setpoint
