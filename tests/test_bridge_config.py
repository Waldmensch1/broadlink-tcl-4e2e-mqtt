import os
from pathlib import Path
import runpy
import unittest
from unittest.mock import MagicMock, patch


BRIDGE = Path(__file__).resolve().parents[1] / "tcl-klima-mqtt" / "bridge.py"


class BridgeConfigTests(unittest.TestCase):
    def run_bridge(self, environment, run_name=None):
        modules = {
            "broadlink": MagicMock(),
            "paho": MagicMock(),
            "paho.mqtt": MagicMock(),
            "paho.mqtt.client": MagicMock(),
        }
        with patch.dict(os.environ, environment, clear=True), patch.dict("sys.modules", modules):
            return runpy.run_path(str(BRIDGE), run_name=run_name)

    def test_reports_all_missing_values_before_converting_other_settings(self):
        with patch("builtins.print") as log, self.assertRaises(SystemExit) as exc:
            self.run_bridge({"AC_MAC": " ", "MQTT_PORT": "invalid"}, run_name="__main__")

        self.assertEqual(exc.exception.code, 1)
        messages = [call.args[0] for call in log.call_args_list]
        self.assertEqual(len(messages), 5)
        for name in ("AC_IP", "AC_MAC", "MQTT_HOST", "MQTT_BASE_TOPIC"):
            self.assertTrue(any(name in message for message in messages))
        self.assertEqual(messages[0], "[ERROR] Environment variable is missing or empty: AC_IP")
        self.assertEqual(messages[-1], "[ERROR] Set these variables for docker-compose.yml, for example in .env.")

    def test_reports_only_the_missing_setting(self):
        with patch("builtins.print") as log, self.assertRaises(SystemExit):
            self.run_bridge({
                "AC_IP": "192.0.2.1",
                "AC_MAC": "001122334455",
                "MQTT_BASE_TOPIC": "klima",
            })

        messages = [call.args[0] for call in log.call_args_list]
        self.assertEqual(len(messages), 2)
        self.assertIn("MQTT_HOST", messages[0])
        self.assertIn("docker-compose.yml", messages[-1])

    def test_missing_or_empty_base_topic_is_reported(self):
        for topic in (None, "", " "):
            with self.subTest(topic=topic):
                environment = {
                    "AC_IP": "192.0.2.1",
                    "AC_MAC": "001122334455",
                    "MQTT_HOST": "broker",
                }
                if topic is not None:
                    environment["MQTT_BASE_TOPIC"] = topic
                with patch("builtins.print") as log, self.assertRaises(SystemExit) as exc:
                    self.run_bridge(environment, run_name="__main__")

                self.assertEqual(exc.exception.code, 1)
                messages = [call.args[0] for call in log.call_args_list]
                self.assertEqual(len(messages), 2)
                self.assertIn("MQTT_BASE_TOPIC", messages[0])
                self.assertIn("docker-compose.yml", messages[-1])

    def test_configured_values_and_optional_defaults(self):
        config = self.run_bridge({
            "AC_IP": "192.0.2.1",
            "AC_MAC": "001122334455",
            "MQTT_HOST": "broker",
            "MQTT_BASE_TOPIC": "klima",
        })

        self.assertEqual(config["AC_IP"], "192.0.2.1")
        self.assertEqual(config["AC_MAC"], bytearray.fromhex("001122334455"))
        self.assertEqual(config["MQTT_HOST"], "broker")
        self.assertEqual(config["BASE_TOPIC"], "klima")
        self.assertEqual(config["MQTT_PORT"], 1883)
        self.assertEqual(config["MQTT_USER"], "")
        self.assertEqual(config["MQTT_PASS"], "")


if __name__ == "__main__":
    unittest.main()
