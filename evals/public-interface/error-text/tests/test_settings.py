import json
import os
import tempfile
import unittest

from app.settings import load


class LoadTest(unittest.TestCase):
    def test_a_missing_setting_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "settings.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"host": "localhost"}, handle)
            with self.assertRaises(ValueError):
                load(path)
