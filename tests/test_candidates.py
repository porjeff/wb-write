"""多候选指令生成回归。"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import candidates  # noqa: E402


class CandidatesTest(unittest.TestCase):
    def test_direction_count_and_content(self):
        with tempfile.TemporaryDirectory() as d:
            rc = candidates.main([
                "--topic", "旧手机恢复出厂设置后为什么还能找回照片",
                "--genre", "explainer", "--n", "5", "--out-dir", d,
            ])
            self.assertEqual(rc, 0)
            names = sorted(os.listdir(d))
            self.assertEqual(names, [f"candidate-{i}.md" for i in range(1, 6)])
            with open(os.path.join(d, names[0]), encoding="utf-8") as f:
                first = f.read()
            self.assertIn("旧手机恢复出厂设置", first)
            self.assertIn("结构方向", first)


if __name__ == "__main__":
    unittest.main()
