"""Run older assertion scripts in isolated processes during unittest discovery.

They patch module globals and consume argv, so importing them directly contaminates
other tests and can accidentally launch live USB/network operations.
"""
import os
from pathlib import Path
import subprocess
import sys
import unittest


def load_script_tests(path):
    def run():
        env = dict(os.environ, SDL_VIDEODRIVER='dummy', SDL_AUDIODRIVER='dummy',
                   PYGAME_HIDE_SUPPORT_PROMPT='1')
        result = subprocess.run([sys.executable, str(Path(path).resolve())],
                                cwd=Path(path).resolve().parents[1], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, timeout=90)
        if result.returncode == 77:
            raise unittest.SkipTest(result.stdout.strip().splitlines()[-1])
        if result.returncode:
            raise AssertionError(result.stdout)
    return unittest.TestSuite([unittest.FunctionTestCase(run, description=Path(path).name)])
