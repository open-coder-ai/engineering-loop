"""Probe for tools/skill_eval.py: exit 0 when the fixture copy's tests run and pass (at least one test ran)."""
import io
import sys
import unittest

sys.path.insert(0, ".")
SUITE = unittest.defaultTestLoader.discover("tests", top_level_dir=".")
RESULT = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(SUITE)
sys.exit(0 if RESULT.wasSuccessful() and RESULT.testsRun else 1)
