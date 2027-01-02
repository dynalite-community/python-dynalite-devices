# python-dynalite-devices
A library that uses pydynalite and creates devices

## Panel temperature sensors

Panels that measure temperature (e.g. Antumbra) can be read with the
`temperature` config key. Each configured panel becomes a device with
`category == "sensor"`, polled by the library:

```python
config = {
    "host": "10.0.0.200",
    "temperature": {
        "device_code": 0xFD,  # optional, default 0xFD (Antumbra)
        "state_type": 0x12,  # optional, default 0x12
        "panel": {
            "26": {"name": "Living room"},  # name is optional, default "Panel 26"
            "27": {"device_code": 0x80},  # per-panel override of the defaults
        },
    },
}
```

`panel` may also be a plain list of boxes, e.g. `[26, 27]`. Bytes may be given
as ints or as strings (`"253"`, `"0xFD"`).

Each device has `temperature` (°C as a float, or `None` before the first reply),
`available`, `name`, `unique_id` (`dynalite_device_<device code hex>_<box>_temperature`),
`box`, `device_code` and `state_type`. The library asks one panel at a time
(`5C <device_code> <box> B7 <state_type> 00 00 <chk>`), round-robin, at least 3
seconds between requests and each panel at most once a minute, while connected.
A panel becomes unavailable after 3 unanswered requests in a row, and available
again on its next valid reply. Changes are reported through `update_device_func`.

## Area setpoint

An area can have a temperature setpoint (user preference `0x0D`), for panels that
show and change one. It is off unless set per area:

```python
config = {
    "area": {
        "193": {
            "setpoint": True,
            "setpoint_join": 0xFE,  # optional, default 0xFF
        },
    },
}
```

With the typed configuration, it is `AreaConfig(setpoint=True, setpoint_join=0xFE)`.

The setpoint follows `1C <area> 0D 48 <whole> <hundredths> <join>` (set, such as a
press on a panel) and `1C <area> 0D 4A ...` (report) on the bus, whatever their join.
Bit 7 of `<whole>` is the sign. `area.set_setpoint(24.5)` sends the first with the
configured join, also when the area has that setpoint already, so that a panel that
lost it shows it again. The library never asks for it, so it adds no traffic of its
own, and `area.setpoint` is `None` until the bus or `set_setpoint` gives it. It adds
no devices: use it from `network.areas` (below).

## What a device belongs to

Each device says what it belongs to, so an application can group and name
devices without parsing `unique_id` or `name`:

| Property | Value |
|---|---|
| `parent` | The `Area` or `Panel` (from `dynalite_devices_lib.network`) that the device belongs to |
| `item_name` | The name within the parent, such as `Channel 3` or `Temperature`. `None` for a room switch or time cover, which stands for its whole area |

An `Area` has a `number` and a `name`. A `Panel` is a physical panel, with a
`device_code`, `box` and `name`. Devices with the same parent share the same
object, and its name follows the configuration. `unique_id` and `name` are
unchanged.

## Areas, presets, channels, covers and panels

`DynaliteDevices.network` describes the Dynet network itself, instead of the
devices made from it. It uses the same connection and configuration, and is the
start of the API planned in
[#33](https://github.com/dynalite-community/python-dynalite-devices/issues/33).
It may still change in any release until Home Assistant uses it:

```python
area = devices.network.areas[12]
area.presets[3].name  # "Dim"
area.current_preset  # Preset, or None if not known yet
await area.recall_preset(3)  # with the configured fade
await area.recall_preset(3, fade=2)  # in 2 seconds
unsubscribe = area.subscribe(on_change)  # when current_preset or setpoint changes
area.setpoint  # in degrees Celsius, or None (see "Area setpoint")
await area.set_setpoint(24.5)  # only if the area has a setpoint

channel = area.channels[3]
channel.level  # 0.0 to 1.0, or None if not known yet
await channel.set_level(0.5)  # with the configured fade
await channel.set_level(0.5, fade=2)  # in 2 seconds, up to 5.1
unsubscribe = channel.subscribe(on_change)  # when level changes

cover = area.cover  # TimedCover, or None if the area is not a time cover
cover.position  # 0.0 (closed) to 1.0, or None if not known yet
cover.tilt  # 0.0 to 1.0, or None without tilt
cover.motion  # Motion.OPENING, CLOSING or STOPPED
await cover.open()  # or close() or stop()
await cover.set_position(0.8)  # returns when it is there. Also set_tilt()
unsubscribe = cover.subscribe(on_change)  # when any of these change

panel = devices.network.panels[0xFD, 5]  # by device code and box
panel.temperature  # in degrees Celsius, or None if not known yet
panel.responding  # False after 3 unanswered requests in a row
unsubscribe = panel.subscribe(on_change)  # when either changes
```

`areas`, `presets` and `channels` hold what is configured or was discovered.
Unlike the devices, commands return when the packet is sent, and the state changes
then. They raise `NotConnectedError` when there is no connection to the gateway. If
the connection is lost while a command waits for its turn, it is still sent if the
connection is back within 10 seconds of giving the command. Otherwise the command
raises that error too, and nothing changes. No error only means that the packet was
sent, as the gateway does not confirm commands. Recalling a preset changes
`level` only for the channels whose level in that preset is known (see "Preset
levels"): the levels in a preset are stored in the Dynalite devices.

A cover does not report its position, so the library estimates it from how long
the cover moves. An application that keeps the position over a restart can give it
back with `cover.restore(position, tilt)`, which moves nothing.

`panels` holds the panels configured for panel temperatures, polled as described
above.

To ask for a state, also of an area that is not configured:

```python
await devices.network.request_preset(12)
await devices.network.request_level(12, 3)
```

These return when the question is sent, and raise like commands do. The answer
arrives through the subscriptions, if the area answers.

## What is sent first

The bus takes a packet every 0.2 seconds, so packets wait for their turn:

1. Commands, in the order they were given. A raw packet from `write_packet` counts
   as a command.
2. Requests from the application, such as `request_area_preset`.
3. The library's own questions, after connecting or a new configuration.
4. Panel temperatures.

So a command does not wait for all the questions after a start. A question that is
already waiting is not asked twice. An answer that may be from before a command is
ignored, so that it does not undo the command.

After a reconnect, commands of the devices and raw commands that are more than 10
seconds old are dropped, and their areas are asked for their real state.

## Changing the configuration

Call `DynaliteDevices.configure()` again to apply a new configuration without
reconnecting. New devices go to `new_device_func`, and devices that look different
(a new name, for example) to `update_device_func`. With `active` set to `init` or
`on`, only new areas and channels are asked for their state.

Pass `remove_device_func` to also be told about devices that are gone:

```python
devices = DynaliteDevices(new, update, notify, remove_device_func=remove)
```

It gets a list of the devices that are no longer configured. A device that has to
be replaced, such as a channel that changes from a light to a switch, is in there
too. The new one, with the same `unique_id`, goes to `new_device_func` right after.

Without `remove_device_func`, those devices are kept. They are unavailable until
they are configured again, and never replaced.

Devices found by autodiscovery stay, even when it is turned off later, until they
are forgotten or the library is restarted.

To know whether bus traffic for a channel or preset would make it appear, also one
that was never seen, ask the network. It answers for the configuration applied
last, and sends nothing:

```python
devices.network.can_discover_channel(12, 3)  # -> bool
devices.network.can_discover_preset(12, 4)  # -> bool
```

That is true with `autodiscover` on, unless the area has a template (a room or a
time cover), which hides what is discovered in it. Configured channels and presets
are there anyway, also in an area with a template. So an application that keeps
entities over a restart can keep one that is configured or can be discovered, and
remove the rest. Autodiscovery only adds channels and presets.

### Typed configuration

`devices.network.configure()` takes a typed configuration, and says what changed:

```python
from dynalite_devices_lib.network_config import (
    AreaConfig,
    ChannelConfig,
    NetworkConfig,
)

config = NetworkConfig(
    areas={12: AreaConfig(name="Kids room", channels={3: ChannelConfig(name="Lamp")})},
)
changes = devices.network.configure(config)
changes.added  # the new areas, presets, channels, covers and panels
changes.updated  # the ones with other settings
changes.removed
```

It replaces what `DynaliteDevices.configure()` set, apart from the address and name
of the gateway. `devices.network.subscribe_changes(callback)` passes on the same
changes, and also what autodiscovery finds and what is forgotten.

Not everything in the dict configuration has a typed setting: there are no channel
types, cover classes, templates other than the time cover, default presets or the
area-level preset `level` (`ChannelConfig.preset_levels` is there). So the devices made from a typed configuration are only lights, preset
switches and shutters. Only use it in an application that decides those things
itself, from `network.areas`.

### Following the whole network

```python
network = devices.network
network.connected  # whether there is a connection to the gateway
unsubscribe = network.subscribe_connection(on_connection)  # True or False
unsubscribe = network.subscribe_presets(on_preset)  # PresetRecalled(area=12, preset=3)
```

`subscribe_presets` passes on every preset that is recalled or reported, also when
the area was already at that preset or is not configured. `reported` is true when
the area only answered what its preset is, so nobody recalled it then. The
answers to the library's own questions after a reconnect are left out. To follow the
current preset of one area, use `area.subscribe`, which does get a change found that
way.

## Base link areas

A load controller can give a channel a base link area. A preset sent to that area
reaches the channel as if it were sent to the channel's own area, and the bus
carries nothing for the channel's area. Tell the library with `base_link_area` on
the channel (1-255):

```python
config = {
    "area": {
        "2": {"channel": {"1": {"base_link_area": 97}, "2": {"base_link_area": 97}}}
    }
}
# or typed: AreaConfig(channels={1: ChannelConfig(base_link_area=97), ...})
```

When a preset is selected in area 97, every area whose configured channels all have
base link area 97 takes it as well: its preset switches, room switch, cover and
`current_preset` follow, and it gets its own `PRESET` notification with
`"source_area": 97` (`PresetRecalled.source_area` in `subscribe_presets`). An area
that has only some of its channels linked gets no notification, and shows no preset
while its channels are in different ones (see "Presets of channels"). A reported preset of
area 97 is not passed on, as it is only the answer of one of its own channels.

A time cover's channels are usually not in the configuration, so set its base link
area on the area instead, next to `channelcover`:

```python
config = {
    "area": {"3": {"template": "timecover", "channelcover": 2, "base_link_area": 97}}
}
# or typed: AreaConfig(cover=TimedCoverConfig(channel=2, base_link_area=97))
```

The cover then follows the open, close and stop presets of area 97 as moves, with
the same `PRESET` notification, and no channel entity is added. The area setting is
only read for a time cover.

A channel level or stop sent to area 97 also reaches the channel with the same number
in each linked area, as the load controller treats it as sent to its own area. Some
controllers move all shutters this way instead of with a preset. A linked light or
switch channel takes the level, and a linked time cover moves toward it (closes on 0,
opens on more than its position) when it is for its `channelcover`, and stops on a
stop. Channel level reports of area 97 are not passed on, and nothing more is sent.

## Presets of channels

A load controller keeps the current preset of each channel, not of the area. So an
area with channels shows a preset (its preset switches, room switch and
`current_preset`) only when all its channels whose preset is known are in it, and
none when they are in different ones, for example after a preset of a base link
area that only some of them have. A channel's preset is known from a selected
preset that reaches it, or from its answer to "request preset", which names the
channel. An area without channels, and a time cover, show the last preset on the
bus, as before. Notifications stay per area, as the bus messages are.

## Area 0

Area 0 is all areas: a preset selected there reaches every channel, base link
area or not. So every configured area takes it the same way, with
`"source_area": 0`, after the notification for area 0 itself. Turn this off with
`"handle_area_zero": False` at the top of the configuration
(`NetworkConfig(handle_area_zero=False)`); area 0 is then just another area, as
before. With `active: on`, every configured channel is asked for its level after
such a preset, one query at a time like all the others.

## Preset levels

A load controller stores a level for each channel in each preset, and a selected
preset moves the channel to it. Tell the library with `preset_levels` on the
channel, a level from 0.0 to 1.0 for each preset:

```python
config = {"area": {"2": {"channel": {"1": {"preset_levels": {"1": 0.8, "4": 0}}}}}}
# or typed: ChannelConfig(preset_levels={1: 0.8, 4: 0})
```

When a preset is selected, every channel it reaches (those of its area, those with
it as their base link area, and every channel for area 0) goes to its level in it,
as if the channel had reported it: the light or switch and `channel.level` follow.
A channel whose level is not known, or that is a time cover's channel, is left
alone. A reported preset sets no levels, as it only answers a query. With
`active: on`, the channels are still asked for their levels after the preset.

A channel without its own level in presets 1-8 takes the factory one: 100 % in
preset 1, 70 % in 2, 40 % in 3, 0 % in 4, 80 % in 5, 60 % in 6, 50 % in 7 and 20 %
in 8. Higher presets have no factory level. Turn this off with
`"default_preset_levels": False` at the top of the configuration
(`NetworkConfig(default_preset_levels=False)`); then only the configured levels are
used, as before. A light takes the level, and a switch is on at any level above 0.

With `"learn_preset_levels": True` (`NetworkConfig(learn_preset_levels=True)`),
the library asks each light and switch channel for the levels its load controller
stores ("request preset level", 0x91), once, after all other queries. A channel is
asked for preset 1 first, and only if it answers for presets 2-8 and the presets
of its area and base link area: some load controllers (older relay firmware)
never answer, and then they cost one query each. This is off by default, as it
adds bus traffic: up to one query per channel, then about 8 more per channel that
answers, one every 0.2 seconds. A learned level comes after the channel's own and
before the factory one. Levels that a channel reports on its own (0x92) are kept
too.

When a channel is told to go to a preset, its own level comes first, then the
preset's own `level`, then the learned or factory level.

## Forgetting a device

`DynaliteDevices.forget_device(unique_id)` drops a device from the library, for
an application that deleted it on its side. The next `configure()` that still
includes it, or autodiscovery, creates a new device object and passes it to
`new_device_func` again. Nothing is sent to the bus. It returns whether a device
was forgotten.

Settings that the last `configure()` did not include (a removed area or
channel, or one found by autodiscovery) are forgotten with the device, so a
later `configure()` does not bring it back. A preset or channel that a room
switch or time cover still uses is not forgotten; forget the room switch or
time cover first.

## Releasing

Releases are published to [PyPI](https://pypi.org/project/dynalite-devices/)
by the `Release` workflow (`.github/workflows/release.yml`), using PyPI trusted
publishing, so no API token is stored anywhere. PyPI trusts this repository's
`release.yml` workflow running in the `pypi` environment. If you rename
either, update the trusted publisher on PyPI to match.

1. **Bump the version** in `dynalite_devices_lib/__version__.py`, in a pull
   request titled `Release X.Y.Z`. Merge it once CI passes.
2. **Publish a GitHub release** from `master`. The tag must be `v` followed by
   the exact version, for example `v0.1.53`:

   ```sh
   gh release create v0.1.53 --target master --title "0.1.53" --generate-notes
   ```

   The workflow checks that the tag matches the version, runs the tests,
   builds the sdist and wheel, publishes them to PyPI and attaches them to
   the GitHub release. If any step fails, nothing is published. Fix the
   problem, then delete the release and its tag and create them again.
3. **Check the result:** `pip install dynalite-devices==0.1.53` in a clean
   virtual environment.

PyPI never accepts the same version twice, so a broken release is fixed by
releasing a new version, not by replacing files.
