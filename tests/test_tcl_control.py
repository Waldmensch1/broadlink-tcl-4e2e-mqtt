import broadlink
import time

IP = "192.168.178.89"
MAC = bytearray.fromhex("xxxxxxxxxxxx")
DEVTYPE = 0x4E2E

device = broadlink.gendevice(DEVTYPE, (IP, 80), MAC)
device.auth()

def calc_xor(data: bytes) -> int:
    checksum = 0
    for b in data:
        checksum ^= b
    return checksum

def send_tcl_uart(uart_bytes: bytes) -> bytes:
    # 2-Byte Little-Endian Länge voranstellen + auf 16-Byte AES-Block auffüllen
    payload = len(uart_bytes).to_bytes(2, 'little') + uart_bytes
    pad_len = (16 - (len(payload) % 16)) % 16
    payload += b'\x00' * pad_len

    response = device.send_packet(0x6a, payload)
    err = int.from_bytes(response[0x22:0x24], 'little', signed=True)
    if err != 0:
        raise RuntimeError(f"BroadLink Fehlercode: {err}")

    decrypted = device.decrypt(response[0x38:])
    msg_len = int.from_bytes(decrypted[0:2], 'little')
    return decrypted[2:2 + msg_len]

def parse_status(pkt: bytes):
    if len(pkt) < 61 or pkt[0] != 0xBB:
        print("Unerwartetes Paket:", pkt.hex(' '))
        return

    # Byte 7: Power (Bit 4 = 0x10), Display (Bit 6 = 0x40), Mode (Bits 0-3)
    power = bool(pkt[7] & 0x10)
    display = bool(pkt[7] & 0x40)
    mode_code = pkt[7] & 0x0F
    modes = {1: "cool", 2: "dry", 3: "fan", 4: "heat", 8: "auto"}
    mode = modes.get(mode_code, f"unknown({mode_code})")

    # Byte 8: Soll-Temperatur (16 + untere 4 Bits), Lüfterstufe (Bits 4-6)
    target_temp = 16 + (pkt[8] & 0x0F)
    fan_code = (pkt[8] >> 4) & 0x07
    fans = {0: "auto", 2: "low", 3: "medium", 5: "high"}
    fan = fans.get(fan_code, f"unknown({fan_code})")

    # Raumtemperatur (TCL Standardformel über Byte 19 & 20)
    raw_temp = ((pkt[19] << 8) | pkt[20])
    indoor_temp = round((raw_temp - 374) / 32.0, 1) if raw_temp > 374 else pkt[19]

    print(f"Power: {'EIN' if power else 'AUS'} | Modus: {mode} | Soll: {target_temp}°C | Raum: ~{indoor_temp}°C (raw: {pkt[19]:02x} {pkt[20]:02x}) | Lüfter: {fan} | Display: {'AN' if display else 'AUS'}")

def build_set_packet(power: bool, mode: str, temp: int, fan: str, display: bool = True, beep: bool = True) -> bytes:
    # 38-Byte TCL Steuerpaket (Header + 34 Datenbytes + Checksumme)
    pkt = bytearray(38)
    pkt[0:7] = bytes([0xBB, 0x00, 0x01, 0x03, 0x20, 0x03, 0x01])

    # Byte 7: Beep (0x20), Display (0x40), Power (0x04 im Set-Paket)
    b7 = 0x00
    if beep:
        b7 |= 0x20
    if display:
        b7 |= 0x40
    if power:
        b7 |= 0x04
    pkt[7] = b7

    # Byte 8: Modus im Set-Paket (Cool=0x03, Dry=0x02, Fan=0x07, Heat=0x01, Auto=0x08)
    mode_map = {"heat": 0x01, "dry": 0x02, "cool": 0x03, "fan": 0x07, "auto": 0x08}
    pkt[8] = mode_map.get(mode, 0x08)

    # Byte 9: Soll-Temperatur als (31 - temp) in den unteren 4 Bits
    clamped_temp = max(16, min(31, int(temp)))
    pkt[9] = (31 - clamped_temp) & 0x0F

    # Byte 10: Lüfter (Auto=0x00, Low=0x02, Med=0x03, High=0x05)
    fan_map = {"auto": 0x00, "low": 0x02, "medium": 0x03, "high": 0x05}
    pkt[10] = fan_map.get(fan, 0x00)

    # Checksumme über Bytes 0..36
    pkt[37] = calc_xor(pkt[:37])
    return bytes(pkt)

# 1. Aktuellen Status abfragen
poll_pkt = bytes([0xBB, 0x00, 0x01, 0x04, 0x02, 0x01, 0x00, 0xBD])
print("1. Lese aktuellen Status:")
status = send_tcl_uart(poll_pkt)
parse_status(status)

# Optional: Zum Testen die nächsten Zeilen einkommentieren (schaltet Anlage kurz ein!)
# print("\n2. Sende Einschalt-Befehl (22°C, Auto)...")
# cmd = build_set_packet(power=True, mode="auto", temp=22, fan="auto")
# send_tcl_uart(cmd)
# time.sleep(2)
# parse_status(send_tcl_uart(poll_pkt))
