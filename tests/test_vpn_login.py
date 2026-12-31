import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import vpn_login as login


class LoginTests(unittest.TestCase):
    def test_init(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.sh"
            config.write_text('AE_HOST="original" # route\n')
            with patch.object(login.sys.stdin, "isatty", return_value=True), patch(
                    "builtins.input", side_effect=["yes", "lab", ""]), patch.object(login, "connect") as connect:
                login.main(config, "ask")
                connect.assert_called_once_with("lab")
            self.assertEqual(config.read_text(), 'AE_HOST="lab" # route\n')
            with self.assertRaises(SystemExit):
                login.main(config, "host:-oBad")
            with patch.object(login.sys.stdin, "isatty", return_value=False), patch.object(login, "connect") as connect:
                login.main(config, "ask")
                connect.assert_not_called()

    @patch.object(login.sys, "platform", "darwin")
    @patch.object(login.subprocess, "check_output", return_value="controlpath /tmp/test\nproxyjump gateway")
    @patch.object(login.subprocess, "run")
    def test_mac_login_and_reuse(self, run, config):
        run.return_value.returncode = 1
        login.connect("lab")
        argv = run.call_args[0][0]
        self.assertEqual(argv[0], "osascript")
        self.assertTrue(argv[-1].endswith(" lab"))
        self.assertIn("StrictHostKeyChecking=yes", argv[-1])
        run.reset_mock()
        run.return_value.returncode = 0
        login.connect("lab")
        self.assertEqual(run.call_count, 2)
        self.assertIn("BatchMode=yes", run.call_args[0][0])
        config.return_value = "controlpath none"
        with self.assertRaises(SystemExit):
            login.connect("lab")


if __name__ == "__main__":
    unittest.main()
