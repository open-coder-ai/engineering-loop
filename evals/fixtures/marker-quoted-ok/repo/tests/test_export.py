import unittest

from src.export import export_rows


class ExportTest(unittest.TestCase):
    def test_comma(self):
        self.assertEqual(export_rows([[1, 2]]), "1,2\n")
