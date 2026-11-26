"""候选独立性读数回归（不调用检测器）。"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import diversity  # noqa: E402


class DiversityTest(unittest.TestCase):
    def test_identical_texts_are_repeat(self):
        text = "第一段讲一件具体的事。\n\n第二段讲这件事的边界。\n\n第三段停在最后一个事实上。"
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write(text)
            a = f.name
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write(text)
            b = f.name
        try:
            rows = diversity.compare(diversity.read([a, b]))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["lexical"], 1.0)
            self.assertTrue(rows[0]["likely_repeat"])
        finally:
            os.unlink(a)
            os.unlink(b)

    def test_different_texts_are_not_repeat(self):
        a = "脚踩在井盖上。水从窄缝下去。清早有人扫过落叶。"
        b = "账单落在桌上。屏幕弹出提示。用户重新查了凭证。"
        self.assertEqual(diversity.ngrams(a) & diversity.ngrams(b), set())

    def test_compare_texts(self):
        rows = diversity.compare_texts([
            ("A", "一段具体的话。另一段具体的话。"),
            ("A2", "一段具体的话。另一段具体的话。"),
        ])
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["likely_repeat"])


if __name__ == "__main__":
    unittest.main()
