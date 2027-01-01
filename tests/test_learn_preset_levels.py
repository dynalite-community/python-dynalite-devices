"""Tests for learning the channels' preset levels from the load controllers.

"Request preset level" (0x91) asks a channel for its level in a preset, and the
answer is "report preset level" (0x92):
1c <area> <channel-1> 91 <preset-1> 00 <join> <checksum>
1c <area> <channel-1> 92 <preset-1> <level> <join> <checksum>
with the level inverted as in channel level reports (0x01 100 %, 0xFF 0 %).
"""

import asyncio

import pytest

from dynalite_devices_lib.config import DynaliteConfig
import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.dynalite import Dynalite
from dynalite_devices_lib.dynet import DynetPacket
from dynalite_devices_lib.network_config import NetworkConfig

from .test_base_link_area import BLA, start
from .test_compatibility import ignore_callbacks
from .test_preset_levels import channel_level, config_with, levels, select

# Area 2 has a light, a switch and a light with its own level for preset 1, and
# preset 12. Area 3 has a channel linked to BLA, which has preset 10. Area 7 is
# a time cover.
AREAS = {
    "a2": {
        dyn_const.CONF_PRESET: {"1": {}, "4": {}, "12": {}},
        dyn_const.CONF_CHANNEL: {
            "1": {},
            "2": {dyn_const.CONF_CHANNEL_TYPE: "switch"},
            "3": levels(p1=0.3),
        },
    },
    "a3": {dyn_const.CONF_CHANNEL: {"1": {dyn_const.CONF_BASE_LINK_AREA: BLA}}},
    f"a{BLA}": {dyn_const.CONF_PRESET: {"10": {}}},
    "a7": {
        dyn_const.CONF_TEMPLATE: dyn_const.CONF_TIME_COVER,
        dyn_const.CONF_CHANNEL_COVER: 1,
        dyn_const.CONF_CHANNEL: {"1": {}},
    },
}

LEARNED = [(2, 1), (2, 2), (2, 3), (3, 1)]


def learn_config(learn=True, defaults=False, active=dyn_const.ACTIVE_OFF, **areas):
    """Return the areas, with learn_preset_levels set."""
    config = config_with(active, defaults, **(areas or AREAS))
    config[dyn_const.CONF_LEARN_PRESET_LEVELS] = learn
    return config


def ask(area, channel, preset):
    """Return the query for the level of a channel in a preset, as hex."""
    return DynetPacket.request_preset_level_packet(area, channel, preset).msg.hex()


async def sent_within(gateway, seconds):
    """Return the packets that reached the gateway within a time, as hex."""
    await asyncio.sleep(seconds)
    data = bytes(gateway.in_buffer)
    gateway.reset()
    return [data[i : i + 8].hex() for i in range(0, len(data), 8)]


async def answer(gateway, area, channel, preset, level):
    """Receive the level of a channel in a preset."""
    await gateway.receive(
        DynetPacket.report_preset_level_packet(area, channel, preset, level)
    )


def test_packet_bytes():
    """Test the bytes, as seen on a real bus."""
    assert ask(2, 2, 1) == "1c0201910000ff51"
    assert ask(2, 8, 4) == "1c0207910300ff48"
    event = Dynalite.event_from_packet(
        DynetPacket(msg=list(bytes.fromhex("1c020192014eff01")))
    )
    assert event.event_type == dyn_const.EVENT_PRESET_LEVEL
    assert event.data == {
        dyn_const.CONF_AREA: 2,
        dyn_const.CONF_CHANNEL: 2,
        dyn_const.CONF_PRESET: 2,
        dyn_const.CONF_LEVEL: (255 - 0x4E) / 254,
    }
    for raw, level in (("01", 1.0), ("ff", 0.0), ("00", 1.0)):
        message = [0x1C, 2, 1, 0x92, 0, int(raw, 16), 0xFF]
        message.append(DynetPacket.calc_sum(message))
        event = Dynalite.event_from_packet(DynetPacket(msg=message))
        assert event.data[dyn_const.CONF_LEVEL] == level


@pytest.mark.asyncio
async def test_off_by_default(mock_gateway):
    """Test that nothing is asked without the setting."""
    config = config_with(**AREAS)
    assert dyn_const.CONF_LEARN_PRESET_LEVELS not in config
    await start(mock_gateway, config)
    assert await sent_within(mock_gateway, 5) == []


@pytest.mark.asyncio
async def test_asks_preset_1_of_each_channel(mock_gateway_with_delay):
    """Test that each light and switch channel is asked for preset 1 only.

    The time cover's channel is not asked. Nothing more is sent without an answer,
    as some load controllers never answer.
    """
    mock_gateway = mock_gateway_with_delay
    await start(mock_gateway, learn_config())
    # one packet every 0.2 seconds
    assert await sent_within(mock_gateway, 0.25) == [ask(2, 1, 1)]
    assert await sent_within(mock_gateway, 0.2) == [ask(2, 2, 1)]
    assert await sent_within(mock_gateway, 10) == [
        ask(area, channel, 1) for area, channel in LEARNED[2:]
    ]


@pytest.mark.asyncio
async def test_answer_asks_the_other_presets(mock_gateway):
    """Test that a channel that answers is asked for presets 2-8 and its area's.

    A linked channel is asked for the presets of its base link area as well.
    """
    await start(mock_gateway, learn_config())
    await sent_within(mock_gateway, 10)
    await answer(mock_gateway, 2, 1, 1, 1.0)
    await answer(mock_gateway, 3, 1, 1, 1.0)
    assert await sent_within(mock_gateway, 10) == [
        *(ask(2, 1, preset) for preset in (2, 3, 4, 5, 6, 7, 8, 12)),
        *(ask(3, 1, preset) for preset in (2, 3, 4, 5, 6, 7, 8, 10)),
    ]
    # Another answer for preset 1 asks nothing again
    await answer(mock_gateway, 2, 1, 1, 1.0)
    assert await sent_within(mock_gateway, 10) == []
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_learning_waits_for_other_queries(mock_gateway):
    """Test that the queries at startup go first."""
    area = {dyn_const.CONF_CHANNEL: {"1": {}}}
    await start(mock_gateway, learn_config(active=dyn_const.ACTIVE_INIT, a2=area))
    assert await sent_within(mock_gateway, 10) == [
        DynetPacket.request_area_preset_packet(2, 1).msg.hex(),
        DynetPacket.request_channel_level_packet(2, 1).msg.hex(),
        ask(2, 1, 1),
    ]
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
@pytest.mark.parametrize("defaults", [True, False])
async def test_learned_levels_are_used(mock_gateway, defaults):
    """Test that a learned level comes after the channel's own, before the factory's.

    Also for presets beyond 8, which have no factory level.
    """
    devices = await start(mock_gateway, learn_config(defaults=defaults))
    await sent_within(mock_gateway, 10)
    for channel in (1, 2, 3):
        await answer(mock_gateway, 2, channel, 1, 0.5)
    await answer(mock_gateway, 2, 1, 12, 0.25)
    await select(mock_gateway, 2, 1)
    assert channel_level(mock_gateway, 2, 1) == pytest.approx(0.5, abs=0.004)
    assert devices["2_channel_2"].is_on
    assert channel_level(mock_gateway, 2, 3) == 0.3
    await select(mock_gateway, 2, 12)
    assert channel_level(mock_gateway, 2, 1) == pytest.approx(0.25, abs=0.004)
    # Not learned: the factory level, if on
    await select(mock_gateway, 2, 2)
    assert channel_level(mock_gateway, 2, 1) == (
        0.7 if defaults else pytest.approx(0.25, abs=0.004)
    )
    await sent_within(mock_gateway, 10)
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_reconfigure_asks_only_new_channels(mock_gateway):
    """Test that a channel is learned once, and a new one when it is added."""
    area = {dyn_const.CONF_CHANNEL: {"1": {}}}
    await start(mock_gateway, learn_config(a2=area))
    assert await sent_within(mock_gateway, 10) == [ask(2, 1, 1)]
    area = {dyn_const.CONF_CHANNEL: {"1": {}, "2": {}}}
    mock_gateway.dyn_dev.configure(learn_config(a2=area))
    assert await sent_within(mock_gateway, 10) == [ask(2, 2, 1)]
    ignore_callbacks(mock_gateway)


def test_config():
    """Test the setting in the dict and typed configurations, off by default."""
    assert DynaliteConfig({}).learn_preset_levels is False
    setting = {dyn_const.CONF_LEARN_PRESET_LEVELS: True}
    assert DynaliteConfig(setting).learn_preset_levels is True
    assert NetworkConfig().learn_preset_levels is False
    for value in (True, False):
        network = NetworkConfig(learn_preset_levels=value)
        assert DynaliteConfig.from_network(network, {}).learn_preset_levels is value


@pytest.mark.parametrize("value", ["true", 1, None])
def test_config_invalid(value):
    """Test that the setting is a boolean."""
    with pytest.raises(ValueError):
        DynaliteConfig({dyn_const.CONF_LEARN_PRESET_LEVELS: value})
