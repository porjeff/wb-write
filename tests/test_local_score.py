"""本地预筛模型回归。"""
import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import local_score  # noqa: E402


class LocalScoreTest(unittest.TestCase):
    def test_model_bounds_and_evaluation(self):
        model = local_score.load_model()
        self.assertGreaterEqual(len(model["features"]), 10)
        ev = model["evaluation"]
        self.assertGreater(ev["top1_of_3"]["top1_hit"], ev["random_baseline_top1"])
        self.assertLess(ev["loo_mse"], 0.3)

    def test_score_is_deterministic_and_bounded(self):
        text = "路边有一块篦子。水从窄缝下去。清早有人扫走落叶。"
        model = local_score.load_model()
        a = local_score.score(text, model)
        b = local_score.score(text, model)
        self.assertEqual(a, b)
        self.assertGreaterEqual(a, 0.0)
        self.assertLessEqual(a, 1.0)


if __name__ == "__main__":
    unittest.main()
