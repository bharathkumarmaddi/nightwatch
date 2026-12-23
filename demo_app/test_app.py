import re
import unittest
from pathlib import Path

from app import greeting

PIN = re.compile(r"^[A-Za-z0-9_.\-]+==[0-9][A-Za-z0-9.\-]*$")


class AppTest(unittest.TestCase):
    def test_greeting(self):
        self.assertEqual(greeting(" Ada "), "Hello, Ada!")
        self.assertEqual(greeting(""), "Hello, there!")

    def test_requirements_are_pinned(self):
        lines = [row.strip() for row in (Path(__file__).parent / "requirements.txt").read_text().splitlines() if row.strip()]
        self.assertEqual(len(lines), 7)
        for line in lines:
            self.assertRegex(line, PIN)


if __name__ == "__main__":
    unittest.main()
