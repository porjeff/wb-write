"""多稿比选的输入解析与哈希回归（不调用检测器）。"""
import hashlib
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import screen  # noqa: E402


class ScreenTest(unittest.TestCase):
    def test_sha256_text_uses_stripped_text(self):
        text = "  同一篇稿子\n"
        expected = hashlib.sha256("同一篇稿子".encode("utf-8")).hexdigest()
        self.assertEqual(screen.sha256_text(text), expected)

    def test_parse_variants(self):
        text = "=== A ===\n甲稿。\n\n=== B ===\n乙稿。\n"
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
            f.write(text)
            path = f.name
        try:
            got = screen.parse_variants(path)
            self.assertEqual([name for name, _ in got], ["A", "B"])
            self.assertEqual(got[0][1], "甲稿。")
            self.assertEqual(got[1][1], "乙稿。")
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
