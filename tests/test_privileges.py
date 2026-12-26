import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import serial_device_manager.privileged_helper as helper


class PrivilegedHelperTest(unittest.TestCase):
    def test_write_rules_and_reload_uses_fixed_rule_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            rule_file = Path(directory) / "99-serial-device-manager.rules"
            with patch.object(helper, "RULE_FILE", rule_file), patch.object(helper.subprocess, "run") as run:
                helper.write_rules_and_reload("# test rule\n")

            self.assertEqual(rule_file.read_text(encoding="utf-8"), "# test rule\n")
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args_list[0].args[0], ["udevadm", "control", "--reload-rules"])
            self.assertEqual(run.call_args_list[1].args[0], ["udevadm", "trigger", "--subsystem-match=tty"])


if __name__ == "__main__":
    unittest.main()
