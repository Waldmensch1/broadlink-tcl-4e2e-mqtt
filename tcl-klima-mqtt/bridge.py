import os
import time
import json
import threading
from datetime import datetime
import broadlink
import paho.mqtt.client as mqtt

required_variables = ("AC_IP", "AC_MAC", "MQTT_HOST", "MQTT_BASE_TOPIC")
missing_variables = [name for name in required_variables if not os.getenv(name, "").strip()]
if missing_variables:
    for name in missing_variables:
        print(f"[ERROR] Environment variable is missing or empty: {name}", flush=True)
    print("[ERROR] Set these variables for docker-compose.yml, for example in .env.", flush=True)
    raise SystemExit(1)

AC_IP = os.environ["AC_IP"]
AC_MAC = bytearray.fromhex(os.environ["AC_MAC"])
AC_DEVTYPE = 0x4E2E

MQTT_HOST = os.environ["MQTT_HOST"]
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_USER = os.getenv("MQTT_USER", "")
MQTT_PASS = os.getenv("MQTT_PASS", "")
BASE_TOPIC = os.environ["MQTT_BASE_TOPIC"]
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "30"))
discovery_setting = os.getenv("HA_DISCOVERY", "false").strip().lower()
if discovery_setting not in ("true", "false"):
    print("[ERROR] HA_DISCOVERY must be true or false.", flush=True)
    raise SystemExit(1)
HA_DISCOVERY = discovery_setting == "true"

POLL_PKT = bytes([0xBB, 0x00, 0x01, 0x04, 0x02, 0x01, 0x00, 0xBD])

lock = threading.Lock()
device = None
current_state = {
    "power": "OFF",
    "mode": "heat",
    "target_temp": 25,
    "current_temp": 0.0,
    "fan": "high",
    "swing": "OFF",
    "turbo": False,
    "eco": False,
    "display": True,
    "beep": False,
}

def calc_xor(data: bytes) -> int:
    cs = 0
    for b in data:
        cs ^= b
    return cs

def connect_ac():
    global device
    dev = broadlink.gendevice(AC_DEVTYPE, (AC_IP, 80), AC_MAC)
    dev.timeout = 5
    dev.auth()
    device = dev
    print(f"[AC] Connected and authenticated with {AC_IP}", flush=True)

def send_uart(uart_bytes: bytes) -> bytes:
    global device
    with lock:
        payload = len(uart_bytes).to_bytes(2, "little") + uart_bytes
        pad_len = (16 - (len(payload) % 16)) % 16
        payload += b"\x00" * pad_len

        last_err = None
        for attempt in range(3):
            try:
                if device is None:
                    connect_ac()
                resp = device.send_packet(0x6A, payload)
                err = int.from_bytes(resp[0x22:0x24], "little", signed=True)
                if err != 0:
                    device = None
                    raise RuntimeError(f"BroadLink error code: {err}")
                dec = device.decrypt(resp[0x38:])
                msg_len = int.from_bytes(dec[0:2], "little")
                return dec[2 : 2 + msg_len]
            except Exception as e:
                last_err = e
                if attempt >= 1:
                    device = None
                time.sleep(0.3)

        raise RuntimeError(f"Communication failed after 3 attempts: {last_err}")

def parse_status(pkt: bytes) -> dict:
    if len(pkt) < 61 or pkt[0] != 0xBB:
        raise ValueError(f"Invalid TCL packet: {pkt.hex(' ')}")

    power = "ON" if (pkt[7] & 0x10) else "OFF"
    display = bool(pkt[7] & 0x20)
    eco = bool(pkt[7] & 0x40)
    turbo = bool(pkt[7] & 0x80)

    mode_map = {0: "auto", 1: "cool", 2: "fan", 3: "dry", 4: "heat"}
    mode = mode_map.get(pkt[7] & 0x0F, "auto")

    target_temp = 16 + (pkt[8] & 0x0F)

    fan_bits = (pkt[8] >> 4) & 0x07
    fan_map = {0: "auto", 1: "low", 2: "medium", 3: "high"}
    fan = fan_map.get(fan_bits, "auto")

    swing = "ON" if (pkt[10] & 0x40) else "OFF"
    current_temp = round(pkt[17] * 0.5 - 37.0, 1)

    return {
        "power": power,
        "mode": mode,
        "target_temp": target_temp,
        "current_temp": current_temp,
        "fan": fan,
        "swing": swing,
        "turbo": turbo,
        "eco": eco,
        "display": display,
        "beep": current_state.get("beep", False),
    }

def build_set_packet(state: dict) -> bytes:
    pkt = bytearray(38)
    pkt[0:7] = bytes([0xBB, 0x00, 0x01, 0x03, 0x20, 0x03, 0x01])

    # Byte 7: Eco (0x80), Display (0x40), Beep (0x20), Power (0x04)
    b7 = 0x00
    if bool(state.get("eco", False)):
        b7 |= 0x80
    if state.get("display", True):
        b7 |= 0x40
    if state.get("beep", False):
        b7 |= 0x20
    if state.get("power") == "ON":
        b7 |= 0x04
    pkt[7] = b7

    # Byte 8: Modus
    mode_map = {"heat": 0x01, "dry": 0x02, "cool": 0x03, "fan": 0x07, "auto": 0x08}
    pkt[8] = mode_map.get(state.get("mode", "heat"), 0x01)

    # Byte 9: Soll-Temperatur (31 - temp)
    temp = max(16, min(31, int(state.get("target_temp", 25))))
    pkt[9] = (31 - temp) & 0x0F

    # Byte 10: Lüfterstufe + vertikaler Swing (0x08 = Vertikal ON, 0x00 = OFF)
    fan_map = {"auto": 0x00, "low": 0x02, "medium": 0x03, "high": 0x05}
    b10 = fan_map.get(state.get("fan", "high"), 0x05)
    if str(state.get("swing", "OFF")).upper() in ("ON", "TRUE", "1"):
        b10 |= 0x08
    pkt[10] = b10

    # Byte 11: Turbo-Bit
    if bool(state.get("turbo", False)):
        pkt[11] = 0x40

    pkt[37] = calc_xor(pkt[:37])
    return bytes(pkt)

def publish_state(client: mqtt.Client, state: dict):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    payload_state = state.copy()
    payload_state["last_seen"] = now_str
    client.publish(f"{BASE_TOPIC}/state", json.dumps(payload_state), retain=True)
    for k, v in payload_state.items():
        client.publish(f"{BASE_TOPIC}/{k}", str(v), retain=True)

def parse_bool(val) -> bool:
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() in ("true", "1", "on", "yes")

def publish_home_assistant_discovery(client: mqtt.Client):
    device_id = f"tcl_ac_{AC_MAC.hex()}"
    device_info = {
        "identifiers": [device_id],
        "name": "TCL Air Conditioner",
        "manufacturer": "TCL",
        "model": "BroadLink 0x4e2e",
    }
    climate = {
        "name": None,
        "unique_id": f"{device_id}_climate",
        "device": device_info,
        "modes": ["off", "auto", "cool", "heat", "dry", "fan_only"],
        "mode_state_topic": f"{BASE_TOPIC}/state",
        "mode_state_template": (
            "{{ 'off' if value_json.power == 'OFF' else "
            "'fan_only' if value_json.mode == 'fan' else value_json.mode }}"
        ),
        "mode_command_topic": f"{BASE_TOPIC}/set",
        "mode_command_template": (
            '{% if value == "off" %}{"power":"OFF"}{% else %}'
            '{"power":"ON","mode":"{{ "fan" if value == "fan_only" else value }}"}{% endif %}'
        ),
        "power_command_topic": f"{BASE_TOPIC}/power/set",
        "temperature_state_topic": f"{BASE_TOPIC}/target_temp",
        "temperature_command_topic": f"{BASE_TOPIC}/target_temp/set",
        "current_temperature_topic": f"{BASE_TOPIC}/current_temp",
        "temperature_unit": "C",
        "min_temp": 16,
        "max_temp": 31,
        "temp_step": 1,
        "fan_modes": ["auto", "low", "medium", "high"],
        "fan_mode_state_topic": f"{BASE_TOPIC}/fan",
        "fan_mode_command_topic": f"{BASE_TOPIC}/fan/set",
        "swing_modes": ["off", "on"],
        "swing_mode_state_topic": f"{BASE_TOPIC}/swing",
        "swing_mode_state_template": "{{ value | lower }}",
        "swing_mode_command_topic": f"{BASE_TOPIC}/swing/set",
    }
    entries = [(f"homeassistant/climate/{device_id}_climate/config", climate)]
    for feature in ("eco", "turbo", "display", "beep"):
        unique_id = f"{device_id}_{feature}"
        entries.append((f"homeassistant/switch/{unique_id}/config", {
            "name": feature.capitalize(),
            "unique_id": unique_id,
            "device": device_info,
            "command_topic": f"{BASE_TOPIC}/{feature}/set",
            "state_topic": f"{BASE_TOPIC}/{feature}",
            "payload_on": "ON",
            "payload_off": "OFF",
            "state_on": "True",
            "state_off": "False",
        }))

    for topic, payload in entries:
        result = client.publish(topic, json.dumps(payload), retain=True)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            print(f"[ERROR] Could not publish Home Assistant discovery to {topic}: {result.rc}", flush=True)

def on_connect(client, userdata, flags, reason_code, properties=None):
    if reason_code != 0:
        print(f"[ERROR] MQTT connection failed (rc={reason_code})", flush=True)
        return
    print(f"[MQTT] Connected to broker (rc={reason_code})", flush=True)
    client.subscribe(f"{BASE_TOPIC}/#")
    if HA_DISCOVERY:
        publish_home_assistant_discovery(client)

def on_message(client, userdata, msg):
    global current_state
    topic = msg.topic
    if not topic.endswith("/set"):
        return

    payload = msg.payload.decode("utf-8").strip()
    print(f"[MQTT] Command received: {topic} -> {payload}", flush=True)

    new_state = current_state.copy()
    try:
        if topic == f"{BASE_TOPIC}/set":
            data = json.loads(payload)
            if "power" in data:
                new_state["power"] = str(data["power"]).upper()
            if "mode" in data:
                new_state["mode"] = str(data["mode"]).lower()
            if "target_temp" in data:
                new_state["target_temp"] = int(float(data["target_temp"]))
            if "fan" in data:
                new_state["fan"] = str(data["fan"]).lower()
            if "swing" in data:
                new_state["swing"] = "ON" if parse_bool(data["swing"]) else "OFF"
            if "turbo" in data:
                new_state["turbo"] = parse_bool(data["turbo"])
            if "eco" in data:
                new_state["eco"] = parse_bool(data["eco"])
            if "display" in data:
                new_state["display"] = parse_bool(data["display"])
            if "beep" in data:
                new_state["beep"] = parse_bool(data["beep"])
        elif topic == f"{BASE_TOPIC}/power/set":
            new_state["power"] = payload.upper()
        elif topic == f"{BASE_TOPIC}/mode/set":
            new_state["mode"] = payload.lower()
        elif topic == f"{BASE_TOPIC}/target_temp/set":
            new_state["target_temp"] = int(float(payload))
        elif topic == f"{BASE_TOPIC}/fan/set":
            new_state["fan"] = payload.lower()
        elif topic == f"{BASE_TOPIC}/swing/set":
            new_state["swing"] = "ON" if parse_bool(payload) else "OFF"
        elif topic == f"{BASE_TOPIC}/turbo/set":
            new_state["turbo"] = parse_bool(payload)
        elif topic == f"{BASE_TOPIC}/eco/set":
            new_state["eco"] = parse_bool(payload)
        elif topic == f"{BASE_TOPIC}/display/set":
            new_state["display"] = parse_bool(payload)
        elif topic == f"{BASE_TOPIC}/beep/set":
            new_state["beep"] = parse_bool(payload)

        cmd_pkt = build_set_packet(new_state)
        print(f"[AC] Sending UART command: {cmd_pkt.hex(' ')}", flush=True)
        send_uart(cmd_pkt)
        time.sleep(0.5)
        raw = send_uart(POLL_PKT)
        current_state = parse_status(raw)
        current_state["beep"] = new_state["beep"]
        publish_state(client, current_state)
        print(f"[AC] New status after command: {current_state}", flush=True)
    except Exception as e:
        print(f"[ERROR] Could not execute command: {e}", flush=True)

def main():
    print("[START] Starting TCL climate MQTT bridge...", flush=True)
    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:
        client = mqtt.Client()

    if MQTT_USER:
        client.username_pw_set(MQTT_USER, MQTT_PASS)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(MQTT_HOST, MQTT_PORT, 60)
    client.loop_start()

    while True:
        try:
            raw = send_uart(POLL_PKT)
            st = parse_status(raw)
            if st != current_state:
                current_state.update(st)
                print(f"[AC] Status updated: {current_state}", flush=True)
            publish_state(client, current_state)
        except Exception as e:
            print(f"[WARNING] Polling error: {e}", flush=True)
        time.sleep(POLL_INTERVAL)

if __name__ == "__main__":
    main()
