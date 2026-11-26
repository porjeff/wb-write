# -*- coding: utf-8 -*-
"""形态诊断器的回归测试。

为什么需要这个：
form_profile 的权重和阈值是对着六篇已知判定的样本校准出来的（见
references/longform-recipe.md 第六节）。任何一次"顺手调一下"都可能破坏它，
而且不会报错，只会让诊断悄悄失准。所以把校准结果固化成断言。

跑法：
    python tests/test_form.py
不需要接口密钥，秒级完成。
"""
import sys, os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(SKILL, "scripts"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import evolve as E

SAMPLES = {
    "L4_原稿": ("tests/exp/L4.txt", 1),          # 朱雀 100%
    "L1_原稿": ("tests/exp/L1.txt", 1),          # 朱雀 100%（局部毒段）
    "L3_过关": ("tests/exp/L3.txt", 0),          # 朱雀 0%
    "L5_过关": ("tests/exp/L5.txt", 0),          # 朱雀 0%
    "L6_过关": ("tests/exp/L6.txt", 0),          # 朱雀 0%
    "L4_改后": ("tests/longform/L4_退健身卡_过关.txt", 0),  # 朱雀 0%
}


def profile(rel):
    path = os.path.join(SKILL, rel)
    with open(path, encoding="utf-8") as f:
        return E.form_profile(f.read())


class TestFormProfile(unittest.TestCase):

    def test_all_samples_exist(self):
        for name, (rel, _) in SAMPLES.items():
            self.assertTrue(os.path.exists(os.path.join(SKILL, rel)), f"缺样本 {name}")

    def test_execution_heavy_is_flagged(self):
        """L4 原稿是唯一确认的形态毒样本，必须被标出来。"""
        fp = profile("tests/exp/L4.txt")
        self.assertGreaterEqual(fp["score"], 45,
                                f"L4 原稿形态分 {fp['score']:.0f} 应 >= 45")

    def test_after_rewrite_drops_below_threshold(self):
        """L4 改成旁观+去流程后已实测通过，形态分必须掉下来。"""
        before = profile("tests/exp/L4.txt")["score"]
        after = profile("tests/longform/L4_退健身卡_过关.txt")["score"]
        self.assertLess(after, 45, f"改后形态分 {after:.0f} 应 < 45")
        self.assertGreater(before - after, 25, "改写应带来显著的分数下降")

    def test_passing_samples_are_low(self):
        for name in ("L3_过关", "L5_过关", "L6_过关"):
            fp = profile(SAMPLES[name][0])
            self.assertLess(fp["score"], 30, f"{name} 形态分 {fp['score']:.0f} 应 < 30")

    def test_form_score_insensitive_to_local_edits(self):
        """L1 与 L3 只差两段改写，形态分应几乎相同——
        这说明形态分测的是形状、不是毒段，不能拿它找毒段。"""
        a = profile("tests/exp/L1.txt")["score"]
        b = profile("tests/exp/L3.txt")["score"]
        self.assertLess(abs(a - b), 8, f"L1={a:.0f} 与 L3={b:.0f} 差异过大")

    def test_observer_pov_detected(self):
        """L5/L6 是旁观视角，执行主体占比应很低。"""
        self.assertLess(profile("tests/exp/L5.txt")["self_ratio"], 0.25)
        self.assertGreater(profile("tests/exp/L4.txt")["self_ratio"], 0.5)

    def test_chain_and_subject_interaction(self):
        """L4 改后链长仍有 6 段，但我是 0%，分数必须靠联动项压住，
        否则会把改好的稿子误判成形态毒。"""
        fp = profile("tests/longform/L4_退健身卡_过关.txt")
        self.assertGreaterEqual(fp["longest_chain"], 5, "样本应仍保留较长对话链")
        self.assertLess(fp["score"], 45, "旁观态的长对话链不应被判为形态毒")


class TestSpanProfile(unittest.TestCase):
    """编年体风险：与执行形态完全独立的第二轴。

    证据是 W1/W2 同题材对照——W1 编年体（20 年跨度）判疑似 AI 100%，
    W2 单场景（一个下午）判人工 100%。这两篇的执行形态分分别是 7 和 2，
    老模型对两篇都会说"形态没问题"，所以必须单列一轴。
    """

    def test_chronological_is_flagged(self):
        """W1 是编年体，已实测 100% 挂，必须报 high。"""
        sp = profile("tests/longform/W1_修车摊.txt")["span"]
        self.assertEqual(sp["risk"], "high",
                         f"W1 编年体应报 high，实际 {sp['risk']}"
                         f"（锚点 {sp['density']:.2f}，概述 {sp['summary_ratio']*100:.0f}%）")

    def test_single_scene_is_clean(self):
        """W2 是单场景，已实测人工 100%，必须报 low。"""
        sp = profile("tests/longform/W2_修车摊_单场景.txt")["span"]
        self.assertEqual(sp["risk"], "low",
                         f"W2 单场景应报 low，实际 {sp['risk']}")

    def test_passing_samples_are_low(self):
        """所有已确认通过的长文都不应被误报为编年体。"""
        for rel in ("tests/exp/L5.txt", "tests/exp/L6.txt",
                    "tests/exp/L3.txt", "tests/longform/L4_退健身卡_过关.txt"):
            sp = profile(rel)["span"]
            self.assertNotEqual(sp["risk"], "high", f"{rel} 被误报为编年体高危")

    def test_span_independent_of_execution_form(self):
        """W1 的编年体高危，但它的执行形态分很低。
        两轴必须能各自独立地说话，否则又会退化成"一个分数判所有"。"""
        fp = profile("tests/longform/W1_修车摊.txt")
        self.assertLess(fp["score"], 45, "W1 执行形态分应偏低（它不是办事流）")
        self.assertEqual(fp["span"]["risk"], "high", "但编年体高危")

    def test_time_anchors_collected(self):
        """时间点要能列出来，工单里要给人看具体删哪些。"""
        sp = profile("tests/longform/W1_修车摊.txt")["span"]
        self.assertGreaterEqual(len(sp["anchors"]), 4,
                                f"W1 应识别出多个时间点，实际 {sp['anchors']}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
