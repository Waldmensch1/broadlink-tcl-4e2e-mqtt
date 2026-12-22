import broadlink

IP = "192.168.178.89"
MAC = bytearray.fromhex("xxxxxxxxxxxx")
DEVTYPE = 0x4E2E

device = broadlink.gendevice(DEVTYPE, (IP, 80), MAC)
device.auth()

poll_pkt = bytes([0xBB, 0x00, 0x01, 0x04, 0x02, 0x01, 0x00, 0xBD])

def get_status() -> bytes:
    payload = len(poll_pkt).to_bytes(2, 'little') + poll_pkt
    payload = payload.ljust(16, b'\x00')
    response = device.send_packet(0x6a, payload)
    decrypted = device.decrypt(response[0x38:])
    msg_len = int.from_bytes(decrypted[0:2], 'little')
    return decrypted[2:2 + msg_len]

prev = get_status()
print("Start-Paket (61 Bytes):")
for i, b in enumerate(prev):
    print(f"[{i:02d}]: 0x{b:02x} ({b:3d})", end="  ")
    if (i + 1) % 6 == 0:
        print()
print("\n")

while True:
    input("Ändere jetzt EINE Sache per Fernbedienung (z.B. EIN, Temp, Modus, Lüfter) und drücke ENTER (Strg+C zum Beenden)...")
    curr = get_status()
    diffs = []
    for i in range(min(len(prev), len(curr))):
        if prev[i] != curr[i]:
            diffs.append(f"Byte[{i:02d}]: 0x{prev[i]:02x} ({prev[i]}) -> 0x{curr[i]:02x} ({curr[i]})")
    if diffs:
        print("Geänderte Bytes:")
        for d in diffs:
            print("  ", d)
    else:
        print("Keine Änderung erkannt.")
    prev = curr
