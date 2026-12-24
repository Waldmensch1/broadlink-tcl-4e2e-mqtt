import broadlink

from settings import load_settings

IP, MAC = load_settings()
DEVTYPE = 0x4E2E

# Gerät instanziieren und authentifizieren
device = broadlink.gendevice(DEVTYPE, (IP, 80), MAC)
device.auth()
print("Authentication successful! Session key received.")

# TCL UART Poll-Paket (8 Bytes)
tcl_poll = bytes([0xBB, 0x00, 0x01, 0x04, 0x02, 0x01, 0x00, 0xBD])

# Variante A: BroadLink 0x6a Passthrough mit 1-Byte Längen-Header (häufig bei OEM-Modulen)
payload_v1 = bytes([len(tcl_poll)]) + tcl_poll
# Auf 16-Byte AES-Blockgrenze auffüllen
payload_v1 = payload_v1.ljust(16, b'\x00')

# Variante B: BroadLink 0x6a Passthrough mit 2-Byte Little-Endian Längen-Header
payload_v2 = len(tcl_poll).to_bytes(2, 'little') + tcl_poll
payload_v2 = payload_v2.ljust(16, b'\x00')

for name, payload in [("Variant A (1-byte length)", payload_v1), ("Variant B (2-byte length)", payload_v2)]:
    print(f"\nTesting {name}: {payload.hex(' ')}")
    try:
        response = device.send_packet(0x6a, payload)
        err = int.from_bytes(response[0x22:0x24], 'little', signed=True)
        print(f"Error code: {err}")
        if err == 0:
            decrypted = device.decrypt(response[0x38:])
            print(f"Success! Decrypted response ({len(decrypted)} bytes):")
            print(decrypted.hex(' '))
            break
    except Exception as e:
        print(f"Exception: {e}")
