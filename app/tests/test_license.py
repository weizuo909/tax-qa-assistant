# -*- coding: utf-8 -*-
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import launcher  # noqa: E402


class LicenseTests(unittest.TestCase):
    def setUp(self):
        key_env = patch.dict(os.environ, {"TDK_LICENSE_KEY": "unit-test-fixture"})
        key_env.start()
        self.addCleanup(key_env.stop)

    def test_license_is_not_plain_json(self):
        blob = launcher.encode_license(["aabbccddeeff"])
        self.assertTrue(blob.startswith(b"\x89TDK\x01"))
        with self.assertRaises(Exception):
            json.loads(blob.decode("utf-8"))

    def test_license_matches_same_mac_only(self):
        blob = launcher.encode_license(["aabbccddeeff"])
        with patch("license_core.machine_macs", return_value=["aabbccddeeff"]):
            self.assertTrue(launcher.license_is_valid(blob))
        with patch("license_core.machine_macs", return_value=["112233445566"]):
            self.assertFalse(launcher.license_is_valid(blob))

    def test_copied_license_file_is_rejected(self):
        blob = launcher.encode_license(["010203040506"])
        with patch("license_core.machine_macs", return_value=["0a0b0c0d0e0f"]):
            self.assertFalse(launcher.license_is_valid(blob))

    def test_save_identity_does_not_require_password(self):
        tmp = Path(__file__).resolve().parent / "_tmp_profile"
        tmp.mkdir(exist_ok=True)
        old_ident = launcher.IDENTITY_PATH
        old_machine = launcher.MACHINE_DIR
        old_state = launcher.STATE_PATH
        old_data = launcher.DATA_DIR
        launcher.MACHINE_DIR = tmp
        launcher.IDENTITY_PATH = tmp / "profile.json"
        launcher.DATA_DIR = tmp
        launcher.STATE_PATH = tmp / "state.json"
        launcher.STATE_PATH.write_text("{}", encoding="utf-8")
        try:
            launcher.save_identity("测试用户")
            self.assertEqual(launcher.current_user_name(), "测试用户")
            self.assertNotIn("password", launcher.IDENTITY_PATH.read_text(encoding="utf-8"))
        finally:
            launcher.IDENTITY_PATH = old_ident
            launcher.MACHINE_DIR = old_machine
            launcher.STATE_PATH = old_state
            launcher.DATA_DIR = old_data
            for item in tmp.iterdir():
                item.unlink()
            tmp.rmdir()


if __name__ == "__main__":
    unittest.main()
