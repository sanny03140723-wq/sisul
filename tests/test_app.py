import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from opinion.service import facility_results, load_settings


class ServiceTests(unittest.TestCase):
    def test_names_and_selection(self):
        self.assertEqual(facility_results("고척돔")[0]["id"], "gocheok-dome")
        self.assertEqual(len(facility_results("")), 32)
        self.assertEqual(facility_results("존재하지않는시설"), [])

    def test_settings_read_only_known_keys_and_keep_existing_values(self):
        with TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text('NAVER_CLIENT_ID="abc"\nexport NAVER_CLIENT_SECRET=xyz\nPATH=/evil\n', encoding="utf-8")
            with patch.dict(os.environ, {"NAVER_CLIENT_ID": "kept"}, clear=True):
                load_settings(env)
                self.assertEqual(os.environ["NAVER_CLIENT_ID"], "kept")
                self.assertEqual(os.environ["NAVER_CLIENT_SECRET"], "xyz")
                self.assertNotIn("PATH", os.environ)
