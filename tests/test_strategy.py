"""策略卡离线回归。

覆盖：所有文体×材料组合都能出卡、材料真实性改变过检预期、
无材料直接阻断、纯议论不给轮数、基线从规则库读取。
"""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import strategy  # noqa: E402


class PlanTest(unittest.TestCase):
    def test_every_combination_has_structure(self):
        for g in strategy.GENRES:
            for m in strategy.MATERIALS:
                p = strategy.plan(g, m, "题目", 800, "")
                self.assertTrue(p["structure"], (g, m))
                self.assertIn("pass_expectation", p)

    def test_narrative_none_is_usable(self):
        # 2026-11-25：取消文体判死刑。没材料也给结构，只出材料提示。
        p = strategy.plan("narrative", "none", "题目", 800, "")
        self.assertEqual(p["pass_expectation"], "材料待补")
        self.assertTrue(p["blocked"])
        self.assertTrue(p["structure"])
        self.assertNotIn("不可用", p["structure"])

    def test_fabricated_is_usable(self):
        p = strategy.plan("narrative", "fabricated", "题目", 800, "")
        self.assertEqual(p["pass_expectation"], "有低分样本")
        self.assertTrue(any("态度" in x for x in p["keep"]))

    def test_firsthand_is_usable(self):
        p = strategy.plan("narrative", "firsthand", "题目", 800, "")
        self.assertEqual(p["pass_expectation"], "有低分样本")

    def test_no_genre_is_declared_impossible(self):
        # 任何文体都能用：所有 (文体,材料) 组合的预期里都不许出现"不可能/不可用"。
        for genre in strategy.GENRES:
            for material in strategy.MATERIALS:
                p = strategy.plan(genre, material, "", 800, "")
                self.assertNotIn("不可能", p["pass_expectation"])
                self.assertNotIn("不可用", p["structure"])

    def test_material_changes_structure(self):
        a = strategy.plan("explainer", "firsthand", "题目", 800, "")
        b = strategy.plan("explainer", "product_facts", "题目", 800, "")
        self.assertNotEqual(a["structure"], b["structure"])
        self.assertIn("原文引用", b["keep"])

    def test_opinion_none_no_rounds(self):
        p = strategy.plan("opinion", "none", "题目", 800, "")
        self.assertEqual(p["suggested_rounds"], 0)

    def test_baseline_loaded(self):
        p = strategy.plan("narrative", "firsthand", "题目", 800, "")
        self.assertEqual(p["baseline_best"], 0.0)
        self.assertIn("真实经历", p["baseline_note"])

    def test_genre_has_actions(self):
        for g in ("narrative", "explainer", "opinion"):
            self.assertTrue(strategy.plan(g, "firsthand", "t", 800, "")["actions"])


class CliTest(unittest.TestCase):
    def test_json_output(self):
        r = subprocess.run(
            [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "strategy.py"),
             "--genre", "explainer", "--material", "product_facts", "--json"],
            capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["genre"], "explainer")
        self.assertIn("structure", d)
        self.assertIn("pass_expectation", d)

    def test_bad_material_rejected(self):
        r = subprocess.run(
            [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "strategy.py"),
             "--genre", "narrative", "--material", "made_up"],
            capture_output=True, text=True, encoding="utf-8")
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
