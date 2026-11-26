"""材料台账离线回归。

覆盖：非虚构缺台账阻断、引语与说话句必须有出处、虚构/叙事豁免、待填拦截。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import material  # noqa: E402

TEXT = ("小周在群里问，是不是你动的。我说没有。"
        "有人留了一句：「你又在浪费额度。」")


class MaterialTest(unittest.TestCase):
    def test_nonfiction_needs_ledger(self):
        ok, msg = material.verify(TEXT, {}, "explainer")
        self.assertFalse(ok)
        self.assertIn("缺材料台账", msg)

    def test_missing_entries_blocked(self):
        ok, msg = material.verify(TEXT, {"speech": [], "quotes": []}, "explainer")
        self.assertFalse(ok)
        self.assertIn("无出处", msg)

    def test_filled_ledger_passes(self):
        ledger = {
            "speech": [
                {"text": "小周在群里问，是不是你动的。", "source": "会话记录"},
                {"text": "我说没有。", "source": "会话记录"},
            ],
            "quotes": [{"text": "你又在浪费额度。", "source": "会话记录"}],
        }
        ok, msg = material.verify(TEXT, ledger, "explainer")
        self.assertTrue(ok, msg)

    def test_todo_source_blocked(self):
        ledger = {
            "speech": [
                {"text": "小周在群里问，是不是你动的。", "source": "待填"},
                {"text": "我说没有。", "source": "待填"},
            ],
            "quotes": [{"text": "你又在浪费额度。", "source": "待填"}],
        }
        ok, msg = material.verify(TEXT, ledger, "explainer")
        self.assertFalse(ok)
        self.assertIn("未核实", msg)

    def test_fiction_exempt(self):
        ok, msg = material.verify(TEXT, {}, "fiction")
        self.assertTrue(ok)
        self.assertIn("跳过", msg)

    def test_fixed_phrases_are_not_speech(self):
        text = ("对推婴儿车或者坐轮椅的人来说，宽缝同样麻烦。据说这种情况不少。"
                "也就是说，这个码对应一次具体存放。取件码为什么会过期，是一个疑问。")
        found = material.scan(text)
        self.assertEqual(found["speech"], [])


if __name__ == "__main__":
    unittest.main()
