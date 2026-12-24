import importlib.util
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import MagicMock, patch


TESTS_DIR = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("diagnostic_settings", TESTS_DIR / "settings.py")
settings = importlib.util.module_from_spec(spec)
spec.loader.exec_module(settings)


class AuthenticationReached(Exception):
    pass


class DiagnosticSettingsTests(unittest.TestCase):
    def test_scripts_use_shared_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.ini"
            path.write_text("[device]\nip = 192.0.2.42\nmac = 001122334455\n", encoding="utf-8")
            for script in ("test_tcl.py", "test_tcl_control.py", "diff_tcl.py"):
                with self.subTest(script=script):
                    broadlink = MagicMock()
                    broadlink.gendevice.return_value.auth.side_effect = AuthenticationReached
                    with patch.object(settings, "SETTINGS_PATH", path), patch.dict(
                        "sys.modules", {"settings": settings, "broadlink": broadlink}
                    ), self.assertRaises(AuthenticationReached):
                        runpy.run_path(str(TESTS_DIR / script), run_name="__main__")

                    broadlink.gendevice.assert_called_once_with(
                        0x4E2E, ("192.0.2.42", 80), bytearray.fromhex("001122334455")
                    )

    def test_invalid_mac_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.ini"
            for mac in ("", "001122", "001122zz4455", "00:11:22:33:44:55"):
                with self.subTest(mac=mac):
                    path.write_text(f"[device]\nip = 192.0.2.42\nmac = {mac}\n", encoding="utf-8")
                    with patch.object(settings, "SETTINGS_PATH", path), self.assertRaisesRegex(
                        ValueError, "MAC address in settings.ini"
                    ):
                        settings.load_settings()


if __name__ == "__main__":
    unittest.main()
