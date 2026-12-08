import os
from pathlib import Path
import subprocess
import sys
import unittest


class InterfaceTest(unittest.TestCase):
    def test_main_window_refreshes_all_sections(self):
        root = Path(__file__).resolve().parents[1]
        env = os.environ | {"QT_QPA_PLATFORM": "offscreen"}
        result = subprocess.run(
            [sys.executable, str(root / "main.py"), "--check-startup"],
            cwd=root, env=env, capture_output=True, text=True, errors="replace", timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
