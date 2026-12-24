import json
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

    def test_discovery_is_disabled_by_default(self):
        config = self.run_bridge({
            "AC_IP": "192.0.2.1",
            "AC_MAC": "001122334455",
            "MQTT_HOST": "broker",
            "MQTT_BASE_TOPIC": "klima",
        })
        client = MagicMock()

        config["on_connect"](client, None, None, 0)

        client.subscribe.assert_called_once_with("klima/#")
        client.publish.assert_not_called()

    def test_discovery_publishes_climate_and_switches_on_connect(self):
        config = self.run_bridge({
            "AC_IP": "192.0.2.1",
            "AC_MAC": "001122334455",
            "MQTT_HOST": "broker",
            "MQTT_BASE_TOPIC": "klima",
            "HA_DISCOVERY": "true",
        })
        config["mqtt"].MQTT_ERR_SUCCESS = 0
        client = MagicMock()
        client.publish.return_value.rc = 0

        config["on_connect"](client, None, None, 0)

        calls = list(client.publish.call_args_list)
        self.assertEqual(len(calls), 5)
        published = {}
        for call in calls:
            topic, payload = call.args
            self.assertTrue(call.kwargs["retain"])
            published[topic] = json.loads(payload)
        device_id = "tcl_ac_001122334455"
        climate = published[f"homeassistant/climate/{device_id}_climate/config"]
        self.assertEqual(climate["mode_state_topic"], "klima/state")
        self.assertEqual(climate["mode_command_topic"], "klima/set")
        self.assertEqual(climate["power_command_topic"], "klima/power/set")
        self.assertEqual(climate["temperature_state_topic"], "klima/target_temp")
        self.assertEqual(climate["temperature_command_topic"], "klima/target_temp/set")
        self.assertEqual(climate["current_temperature_topic"], "klima/current_temp")
        self.assertEqual(climate["fan_mode_command_topic"], "klima/fan/set")
        self.assertEqual(climate["swing_mode_command_topic"], "klima/swing/set")
        self.assertEqual(climate["modes"], ["off", "auto", "cool", "heat", "dry", "fan_only"])
        self.assertEqual((climate["min_temp"], climate["max_temp"], climate["temp_step"]), (16, 31, 1))
        for feature in ("eco", "turbo", "display", "beep"):
            switch = published[f"homeassistant/switch/{device_id}_{feature}/config"]
            self.assertEqual(switch["device"], climate["device"])
            self.assertEqual(switch["command_topic"], f"klima/{feature}/set")
            self.assertEqual(switch["state_topic"], f"klima/{feature}")
            self.assertEqual((switch["state_on"], switch["state_off"]), ("True", "False"))
            self.assertEqual((switch["payload_on"], switch["payload_off"]), ("ON", "OFF"))

        config["on_connect"](client, None, None, 0)
        self.assertEqual(client.publish.call_args_list[5:], calls)

    def test_discovery_is_not_published_after_failed_connection(self):
        config = self.run_bridge({
            "AC_IP": "192.0.2.1",
            "AC_MAC": "001122334455",
            "MQTT_HOST": "broker",
            "MQTT_BASE_TOPIC": "klima",
            "HA_DISCOVERY": "true",
        })
        client = MagicMock()

        with patch("builtins.print") as log:
            config["on_connect"](client, None, None, 5)

        client.subscribe.assert_not_called()
        client.publish.assert_not_called()
        self.assertIn("connection failed", log.call_args.args[0])

    def test_discovery_publish_failures_are_logged(self):
        config = self.run_bridge({
            "AC_IP": "192.0.2.1",
            "AC_MAC": "001122334455",
            "MQTT_HOST": "broker",
            "MQTT_BASE_TOPIC": "klima",
            "HA_DISCOVERY": "true",
        })
        config["mqtt"].MQTT_ERR_SUCCESS = 0
        client = MagicMock()
        client.publish.return_value.rc = 4

        with patch("builtins.print") as log:
            config["on_connect"](client, None, None, 0)

        self.assertEqual(client.publish.call_count, 5)
        self.assertTrue(any("Could not publish Home Assistant discovery" in call.args[0] for call in log.call_args_list))

    def test_invalid_discovery_flag_is_rejected(self):
        with patch("builtins.print") as log, self.assertRaises(SystemExit) as exc:
            self.run_bridge({
                "AC_IP": "192.0.2.1",
                "AC_MAC": "001122334455",
                "MQTT_HOST": "broker",
                "MQTT_BASE_TOPIC": "klima",
                "HA_DISCOVERY": "enabled",
            })

        self.assertEqual(exc.exception.code, 1)
        self.assertIn("HA_DISCOVERY", log.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
