"""Put this folder on the import path so `python3 -m unittest tests.test_x` finds `helpers` as discover does."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
