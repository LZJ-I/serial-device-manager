import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from serial_device_manager.rules import (
    identify_port,
    load_mappings,
    make_mapping,
    render_rules,
    save_mappings,
    validate_device_name,
)
import serial_device_manager.rules as rules_module


class RulesTest(unittest.TestCase):
    def test_serial_identity_is_stable(self) -> None:
        properties = {
            "ID_VENDOR_ID": "303a",
            "ID_MODEL_ID": "1001",
            "ID_SERIAL_SHORT": "ABC123",
            "ID_USB_INTERFACE_NUM": "00",
        }
        identity = identify_port(properties)
        self.assertTrue(identity.key)
        self.assertIn('ENV{ID_SERIAL_SHORT}=="ABC123"', identity.match)
        self.assertEqual(identity.reason, "设备序列号")

    def test_path_identity_is_used_without_serial(self) -> None:
        identity = identify_port({"ID_PATH": "pci-0000:00:14.0-usb-0:2:1.0"})
        self.assertTrue(identity.key)
        self.assertIn("ID_PATH", identity.match)
        self.assertEqual(identity.reason, "物理 USB 插口")

    def test_empty_identity_is_rejected(self) -> None:
        identity = identify_port({"ID_VENDOR_ID": "303a", "ID_MODEL_ID": "1001"})
        self.assertEqual(identity.key, "")
        self.assertIsNone(identity.match)

    def test_device_name_validation(self) -> None:
        self.assertIsNone(validate_device_name("esp32-office"))
        self.assertIsNotNone(validate_device_name("../ttyUSB0"))
        self.assertIsNotNone(validate_device_name("1-board"))

    def test_render_rules(self) -> None:
        identity = identify_port(
            {
                "ID_VENDOR_ID": "0403",
                "ID_MODEL_ID": "6001",
                "ID_SERIAL_SHORT": "A\\B\"C",
            }
        )
        mappings = {identity.key: make_mapping(identity, "ftdi-lab", "/dev/ttyUSB0", "FTDI Lab")}
        rules = render_rules(mappings)
        self.assertIn("SYMLINK+=\"ftdi-lab\"", rules)
        self.assertIn("FTDI Lab", rules)
        self.assertIn("A\\\\B\\\"C", rules)

    def test_render_rules_skips_invalid_config_entries(self) -> None:
        rules = render_rules(
            {
                "bad-alias": {
                    "alias": "../escape",
                    "match": 'SUBSYSTEM=="tty"',
                },
                "bad-match": {
                    "alias": "safe-name",
                    "match": 'SUBSYSTEM=="tty"\nRUN+="bad"',
                },
            }
        )
        self.assertNotIn("escape", rules)
        self.assertNotIn("RUN", rules)

    def test_mapping_round_trip(self) -> None:
        identity = identify_port({"ID_PATH": "pci-0-usb-1"})
        mappings = {identity.key: make_mapping(identity, "board-one", "/dev/ttyACM0", "Board")}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mappings.json"
            save_mappings(mappings, path)
            self.assertEqual(load_mappings(path), mappings)
            self.assertEqual(json.loads(path.read_text())[identity.key]["alias"], "board-one")

    def test_legacy_config_is_read_when_new_config_is_missing(self) -> None:
        identity = identify_port({"ID_PATH": "pci-0-usb-2"})
        mappings = {identity.key: make_mapping(identity, "board-two", "/dev/ttyACM1", "Board")}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            new_path = root / "serial-device-manager" / "mappings.json"
            old_path = root / "serial-alias-manager" / "mappings.json"
            save_mappings(mappings, old_path)
            with patch.object(rules_module, "CONFIG_FILE", new_path), patch.object(
                rules_module, "LEGACY_CONFIG_FILE", old_path
            ):
                self.assertEqual(load_mappings(new_path), mappings)


if __name__ == "__main__":
    unittest.main()
