from configparser import ConfigParser
from pathlib import Path


SETTINGS_PATH = Path(__file__).with_name("settings.ini")


def load_settings():
    config = ConfigParser()
    with SETTINGS_PATH.open(encoding="utf-8") as settings_file:
        config.read_file(settings_file)

    ip = config["device"]["ip"].strip()
    if not ip:
        raise ValueError("The device IP address in settings.ini must not be empty")

    mac_text = config["device"]["mac"].strip()
    if len(mac_text) != 12:
        raise ValueError("The device MAC address in settings.ini must contain 12 hexadecimal characters")
    try:
        mac = bytearray.fromhex(mac_text)
    except ValueError as exc:
        raise ValueError("The device MAC address in settings.ini must contain 12 hexadecimal characters") from exc
    if len(mac) != 6:
        raise ValueError("The device MAC address in settings.ini must contain 12 hexadecimal characters")

    return ip, mac
