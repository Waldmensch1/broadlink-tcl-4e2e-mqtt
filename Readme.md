# TCL Air Conditioner to MQTT Bridge (BroadLink OEM `0x4e2e`)

A lightweight, 100% local, cloud-free Python MQTT bridge for TCL split air conditioners equipped with an integrated BroadLink OEM Wi-Fi module reporting device type `0x4e2e` (`20014`, `TAC_...`).

## Overview

Standard BroadLink AC bridges, such as `broadlinkac2mqtt`, target device type `0x4e2a` (AUX protocol). They fail on TCL units using `0x4e2e` with checksum or invalid packet errors (`0xfffd` / `-3`).

This bridge communicates locally over UDP port `80` using the `python-broadlink` command `0x6a` (UART passthrough) with a 2-byte little-endian length prefix. It translates TCL's proprietary `0xBB` serial frames into MQTT topics and JSON payloads.

## Key Features

- **100% Local and Cloud-Free:** No TCL or BroadLink cloud account is required after initial Wi-Fi provisioning.
- **Full Control:** Power, operating mode (heat, cool, auto, dry, fan), target temperature (`16–31 °C`), fan speed (auto, low, medium, high), vertical swing, turbo and eco modes, LED display toggle, and silent operation (beep disabled by default).
- **Resilient Polling:** Automatic session renewal with 3-attempt retry logic and a `last_seen` heartbeat timestamp.
- **Flexible MQTT Interface:** Supports both partial and full JSON commands as well as individual subtopics.
- **Retained MQTT State:** Publishes both a complete JSON state object and individual state subtopics.
- **Optional Home Assistant Discovery:** Publishes MQTT discovery entries for a climate entity and Eco, Turbo, Display, and Beep switches.
- **Thread-safe UART Access:** Serializes AC communication with a lock because MQTT commands and the polling loop can access the same device.
- **Configurable Runtime:** AC, MQTT, topic, and polling settings are read from environment variables.

## Project Files

| File | Purpose |
| --- | --- |
| `tcl-klima-mqtt/bridge.py` | Main bridge: authenticates with the AC, polls its status, decodes TCL frames, builds control frames, and connects to MQTT. |
| `tcl-klima-mqtt/Dockerfile` | Builds a Python 3.11 Alpine image and installs `broadlink` and `paho-mqtt`. |
| `tcl-klima-mqtt/docker-compose.yml` | Example Docker Compose deployment using host networking. |
| `tcl-klima-mqtt/.env.example` | Template for local Docker Compose settings. |
| `tests/test_tcl.py` | Tests both known UART length-header variants against the AC and prints the first successful decrypted response. |
| `tests/test_tcl_control.py` | Demonstrates status polling and control-frame construction. It prints status and contains a disabled opt-in power-on example. |
| `tests/diff_tcl.py` | Interactive diagnostic that prints the initial 61-byte status frame and highlights bytes that change after remote-control actions. |
| `tests/settings.ini.example` | Template for the diagnostic scripts' shared IP and MAC address. |
| `Readme.md` | Project documentation. |

## Supported Hardware

- **Tested air conditioner:** TCL `TAC-09CHSA/XA21I`
- **Compatible units:** TCL Smart Air split units using the BroadLink OEM Wi-Fi module with device type `0x4e2e` (`20014`) and a device name beginning with `TAC_`.

## Local Wi-Fi Provisioning (Cloud-Free Setup)

To connect the air conditioner to a local 2.4 GHz Wi-Fi network without pairing it to the cloud, keep `is_locked = False`.

### 1. Enable AP mode on the AC

1. Put the AC's Wi-Fi module into provisioning mode. Typically, press the **Display** or **Health/Wi-Fi** button on the remote 6–8 times within a few seconds until `CF` or `AP` appears on the indoor unit display.
2. The unit broadcasts an open Wi-Fi access point named `BroadLinkProv`.

### 2. Connect and provision with Python

1. Connect a Linux, Windows, or macOS machine to the `BroadLinkProv` Wi-Fi network.
2. Install `python-broadlink`:

   ```bash
   pip install broadlink
   ```

3. Run Python and send your 2.4 GHz Wi-Fi credentials (`2` means WPA2):

   ```python
   import broadlink

   broadlink.setup("YOUR_24GHZ_SSID", "YOUR_WIFI_PASSWORD", 2)
   ```

4. The AC connects to the router and obtains an IP address.

### 3. Prepare the network

1. Assign a static IP address (DHCP reservation) to the AC in the router, for example `192.168.178.89`.
2. Verify local discovery and authentication:

   ```python
   import broadlink

   devices = broadlink.discover(timeout=5)
   print(devices)  # Should show devtype 0x4e2e and is_locked = False
   devices[0].auth()
   ```

## Docker Deployment

The following example is suitable for Docker hosts such as Synology Container Manager.

### Configuration

The bridge reads the following environment variables:

| Variable | Default | Description |
| --- | --- | --- |
| `AC_IP` | none | Required IPv4 address of the BroadLink TCL module. |
| `AC_MAC` | none | Required AC MAC address as 12 hexadecimal characters without separators. |
| `MQTT_HOST` | none | Required MQTT broker hostname or IP address. |
| `MQTT_PORT` | `1883` | MQTT broker port. |
| `MQTT_USER` | empty | Optional MQTT username. |
| `MQTT_PASS` | empty | Optional MQTT password. Used only when `MQTT_USER` is set. |
| `MQTT_BASE_TOPIC` | none | Required base topic for state and command messages. |
| `POLL_INTERVAL` | `30` | Seconds between status polls. |
| `HA_DISCOVERY` | `false` | Set to `true` to enable Home Assistant MQTT discovery. |

Set the required variables in the local `.env` file. Docker Compose rejects missing or empty required variables before starting the bridge; when run directly, the bridge logs all missing variables and exits.

### 1. Project structure

Create a directory on the Docker host, for example `/volume1/docker/tcl-klima-mqtt/`, containing:

- `bridge.py`
- `Dockerfile`
- `docker-compose.yml`
- `.env.example`
- `.env` (created from `.env.example`)

The repository stores these deployment files under `tcl-klima-mqtt/`.

### 2. Dockerfile

```dockerfile
FROM python:3.11-alpine

WORKDIR /app
RUN pip install --no-cache-dir broadlink paho-mqtt

COPY bridge.py .

CMD ["python", "-u", "bridge.py"]
```

### 3. Docker Compose configuration

Copy `.env.example` to `.env` beside `docker-compose.yml`, then edit it to match the network and MQTT broker:

```bash
cp .env.example .env
```

The `.env` file is excluded from Git. Set `AC_MAC` to the AC's actual MAC address as 12 hexadecimal characters. Shell environment variables take precedence over values in `.env`.

> **Note:** Keep `POLL_INTERVAL` at `30` seconds to avoid overloading the low-power OEM Wi-Fi module in the indoor unit.

> **Note:** `network_mode: host` enables direct UDP communication with the BroadLink module without NAT issues.

### 4. Build and start

Using the Docker CLI:

```bash
docker compose up -d --build
```

Or in Synology Container Manager:

1. Go to **Project** → **Create**.
2. Set the project name to `tcl-klima-mqtt` and select the folder `/docker/tcl-klima-mqtt`.
3. Choose **Use existing docker-compose.yml**, then select **Next** → **Done**.

### Home Assistant compatibility

The bridge supports Home Assistant through MQTT discovery, which is **disabled by default**.

1. Configure the [MQTT integration](https://www.home-assistant.io/integrations/mqtt/) in Home Assistant to use the same broker as the bridge. Enable MQTT discovery and use the default `homeassistant` discovery prefix.
2. Set `HA_DISCOVERY=true` in `tcl-klima-mqtt/.env`.
3. From the `tcl-klima-mqtt` directory, rebuild and recreate the container:

   ```bash
   docker compose up -d --build
   ```

4. In Home Assistant, open **Settings → Devices & services → MQTT** to find the discovered TCL Air Conditioner device.

The device provides a climate entity for power, mode, target and current temperature, fan, and swing, plus separate Eco, Turbo, Display, and Beep switches. The Beep switch reflects the last bridge command, not the AC's reported status.

Discovery messages are retained and republished on MQTT reconnect. Turning discovery off stops publishing them but does not remove previously retained entries. To remove them, delete the MQTT device in Home Assistant and clear its retained discovery topics on the broker if necessary. The bridge does not publish an availability status, so retained state may be stale while it is offline.

## MQTT Topics and Payloads

The examples below assume:

```text
MQTT_BASE_TOPIC=stadtweg/heizung/klima-kz
```

### Status topics

Status topics are published and retained.

- `<base>/state`: Full JSON state

  ```json
  {
    "power": "ON",
    "mode": "heat",
    "target_temp": 25,
    "current_temp": 21.5,
    "fan": "high",
    "swing": "OFF",
    "turbo": false,
    "eco": false,
    "display": true,
    "beep": false,
    "last_seen": "2026-12-22 17:15:00"
  }
  ```

- Individual state subtopics:
  - `.../power`: `ON` or `OFF`
  - `.../mode`: `auto`, `cool`, `heat`, `dry`, or `fan`
  - `.../target_temp`: `16–31`
  - `.../current_temp`: Internal intake temperature in °C
  - `.../fan`: `auto`, `low`, `medium`, or `high`
  - `.../swing`: `ON` or `OFF`
  - `.../turbo`: `True` or `False`
  - `.../eco`: `True` or `False`
  - `.../display`: `True` or `False`
  - `.../beep`: `True` or `False`
  - `.../last_seen`: `YYYY-MM-DD HH:MM:SS`

### Command topics

The bridge subscribes to the following command topics.

- Combined or partial JSON:

  ```text
  stadtweg/heizung/klima-kz/set
  ```

  ```json
  {"power": "ON", "mode": "heat", "target_temp": 26, "fan": "high", "eco": true}
  ```

- Individual command subtopics:
  - `.../power/set`: `ON` or `OFF`
  - `.../mode/set`: `heat`, `cool`, `auto`, `dry`, or `fan`
  - `.../target_temp/set`: `16–31`
  - `.../fan/set`: `auto`, `low`, `medium`, or `high`
  - `.../swing/set`: `ON`, `OFF`, `true`, or `false`
  - `.../turbo/set`: `true` or `false`
  - `.../eco/set`: `true` or `false`
  - `.../display/set`: `true` or `false`
  - `.../beep/set`: `true` or `false`

Unknown or unsupported values fall back to the bridge's existing safe mappings. The target temperature is clamped to `16–31 °C`. MQTT commands that pass a JSON object may contain only the fields that should change.

When a command is sent, the bridge:

1. Copies the current state and applies the requested changes.
2. Builds and sends a 38-byte TCL control frame.
3. Waits 0.5 seconds.
4. Polls once to obtain the updated status.
5. Publishes the resulting retained MQTT state.

If a status value is unchanged, the full state is still published on every poll. Status polling does not update the in-memory `beep` value because the bridge does not decode beep state from the status frame; it preserves the last command value.

## Diagnostic and Test Scripts

These scripts are intentionally separate from the main bridge. Copy `tests/settings.ini.example` to `tests/settings.ini`, then set `ip` and `mac` to the AC's IP address and its 12 hexadecimal MAC characters without separators. The local settings file is excluded from Git. All three scripts read it regardless of the working directory. The bridge uses the Docker Compose environment variables described above instead.

Run them from the project environment, for example:

```bash
.venv/bin/python tests/test_tcl.py
.venv/bin/python tests/test_tcl_control.py
.venv/bin/python tests/diff_tcl.py
```

### `test_tcl.py`

Authenticates with the AC and compares two UART envelope variants:

- One-byte length header followed by a 16-byte padded frame.
- Two-byte little-endian length header followed by AES-block padding.

It prints BroadLink error codes and the decrypted response, then stops at the first successful variant.

### `test_tcl_control.py`

Polls and decodes the current status, including power, mode, target temperature, indoor temperature, fan, and display. It also includes a control-frame builder for power, mode, temperature, fan, display, and beep.

The live power-on example is commented out. Uncommenting it changes the AC state, so it should be used only when local control is intended.

### `diff_tcl.py`

Captures an initial 61-byte status frame, waits for manual remote-control input, then polls again and prints the exact byte differences. This is useful for mapping additional TCL features or validating protocol assumptions.

## Protocol Notes (`0x4e2e` UART Framing)

- **BroadLink transport:** Command `0x6a`, payload prefixed with a 2-byte little-endian UART frame length, zero-padded to 16-byte AES block boundaries.
- **Status poll frame (8 bytes):** `BB 00 01 04 02 01 00 BD`
- **Status response frame (61 bytes):** Starts with `BB 01 00 04 ...` and ends with a 1-byte XOR checksum over bytes `0..59`.
  - `byte[7]`: Power (`0x10`), display (`0x20`), eco (`0x40`), turbo (`0x80`), and mode (`0x0F`: `0 = auto`, `1 = cool`, `2 = fan`, `3 = dry`, `4 = heat`)
  - `byte[8]`: Target temperature (`16 + (byte[8] & 0x0F)`) and fan mode (`(byte[8] >> 4) & 0x07`: `0 = auto`, `1 = low`, `2 = medium`, `3 = high`)
  - `byte[10]`: Vertical swing (`0x40`)
  - `byte[17]`: Internal intake temperature (`byte[17] * 0.5 - 37.0`)
- **Control set frame (38 bytes):** Starts with `BB 00 01 03 20 03 01 ...` and ends with a 1-byte XOR checksum over bytes `0..36`.
  - `byte[7]`: Eco (`0x80`)