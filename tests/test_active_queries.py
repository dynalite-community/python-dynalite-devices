"""Tests for when active on asks for the levels of an area's channels."""

import pytest

import dynalite_devices_lib.const as dyn_const
from dynalite_devices_lib.dynet import DynetPacket
from dynalite_devices_lib.opcodes import OpcodeType

from .test_compatibility import ignore_callbacks, sent, start

LEVEL_QUERIES = ["1c0c00610000ff78", "1c0c01610000ff77"]


def active_config(active):
    """Return area 12 with two channels and a query channel of 1."""
    return {
        dyn_const.CONF_ACTIVE: active,
        dyn_const.CONF_AREA: {
            "12": {
                dyn_const.CONF_NO_DEFAULT: True,
                dyn_const.CONF_CHANNEL: {"1": {}, "2": {}},
            }
        },
    }


@pytest.mark.asyncio
async def test_startup_asks_each_level_once(mock_gateway):
    """Test that the answer to the startup query does not ask for levels again."""
    await start(mock_gateway, active_config(dyn_const.ACTIVE_ON), 2)
    assert sorted(await sent(mock_gateway)) == sorted(
        ["1c0c00630000ff76", *LEVEL_QUERIES]
    )
    await mock_gateway.receive(DynetPacket.report_area_preset_packet(12, 1))
    assert await sent(mock_gateway) == []
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
async def test_preset_request_does_not_ask_levels(mock_gateway):
    """Test that asking an area for its preset does not ask for its levels."""
    await start(mock_gateway, active_config(dyn_const.ACTIVE_ON), 2)
    await sent(mock_gateway)  # the queries at startup
    await mock_gateway.receive(DynetPacket.report_area_preset_packet(12, 1))
    mock_gateway.dyn_dev.request_area_preset(12, 1)
    assert await sent(mock_gateway) == ["1c0c00630000ff76"]
    await mock_gateway.receive(DynetPacket.report_area_preset_packet(12, 4))
    assert await sent(mock_gateway) == []
    assert mock_gateway.dyn_dev._added_presets[12][4].is_on
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "select",
    [
        DynetPacket.select_area_preset_packet(12, 4, 0),
        DynetPacket(area=12, command=OpcodeType.LINEAR_PRESET.value, data=[3, 0, 0]),
    ],
    ids=["preset", "linear"],
)
async def test_bus_select_asks_levels_once(mock_gateway, select):
    """Test that a preset selected on the bus asks for each level once."""
    await start(mock_gateway, active_config(dyn_const.ACTIVE_ON), 2)
    await sent(mock_gateway)  # the queries at startup
    await mock_gateway.receive(select)
    assert await sent(mock_gateway) == LEVEL_QUERIES
    ignore_callbacks(mock_gateway)


@pytest.mark.asyncio
@pytest.mark.parametrize("active", [False, dyn_const.ACTIVE_INIT])
async def test_no_level_queries_unless_active_on(mock_gateway, active):
    """Test that without active on, no preset asks for levels."""
    await start(mock_gateway, active_config(active), 2)
    await sent(mock_gateway)  # the queries at startup, if any
    await mock_gateway.receive(DynetPacket.select_area_preset_packet(12, 4, 0))
    await mock_gateway.receive(DynetPacket.report_area_preset_packet(12, 1))
    mock_gateway.dyn_dev.select_preset(12, 1, 0)
    assert await sent(mock_gateway) == ["1c0c00000000ffd9"]
    ignore_callbacks(mock_gateway)
