"""立场与节奏检查离线回归。

覆盖：第三方转述腔识别、训示腔按文体豁免、代价计数、段尾甩数字、连续我字开头。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import stance  # noqa: E402

GOOD = ("我不信这个数。今天在本机试到 729 个字符，没报错。"
        "建到第 60 层的时候我停了手。\n\n"
        "开关在注册表里，这台机器是 1。开关是 1 也不够，程序自己还得声明。\n\n"
        "中间还搞错一次，目录没建成，压缩包打到了根目录，删掉重来。")


class StanceTest(unittest.TestCase):
    def test_clean_text_passes(self):
        r = stance.report(GOOD, "explainer")
        ok, bad, warn = stance.verdict(r)
        self.assertTrue(ok, bad)
        self.assertEqual(r["third_party"], 0)
        self.assertGreaterEqual(r["cost"], 1)

    def test_third_party_flagged(self):
        r = stance.report("本文介绍三种方法。所谓长路径，指的是超过 260 个字符的路径。", "explainer")
        ok, bad, _ = stance.verdict(r)
        self.assertFalse(ok)
        self.assertGreaterEqual(r["third_party"], 2)

    def test_bare_next_step_is_not_third_party(self):
        # 「接下来走重发入口」是步骤推进，不是介绍者转述腔。
        r = stance.report("接下来走重发入口。原来那串数字放到一边。", "explainer")
        self.assertEqual(r["third_party"], 0)

    def test_preach_warns_in_all_genres(self):
        # 2026-11-25：撤销文体白名单，训示腔是措辞层，统一提醒，不按文体豁免。
        text = "你那台如果是 0，别拿 729 去试，会白忙。"
        for genre in ("explainer", "tutorial", "letter", "news"):
            r = stance.report(text, genre)
            _, _, warn = stance.verdict(r)
            self.assertGreaterEqual(r["instruct"], 1)
            self.assertTrue(any("训示" in w for w in warn), genre)

    def test_number_tail(self):
        text = "第一版讲原理。0.96。\n\n第二版砍掉一半。0.77。"
        r = stance.report(text, "explainer")
        self.assertEqual(r["num_tail"], 2)

    def test_i_chain(self):
        text = "我删了它。我改了三遍。我跑了一次。我记下了。"
        r = stance.report(text, "narrative")
        self.assertGreaterEqual(r["i_chain"], 1)

    def test_pre_announce(self):
        text = "动笔之后，它拦三件事。\n\n编人是最常见的一种，查不出来就删。"
        r = stance.report(text, "marketing")
        self.assertEqual(r["pre_announce"], 1)
        _, _, warn = stance.verdict(r)
        self.assertTrue(any("数量预告" in w for w in warn))

    def test_noun_list_skeleton(self):
        text = ("编人。非虚构里出现一个没出处的人物，材料台账对不上就拦下，删掉。\n\n"
                "下指令。转头告诉读者某个数别拿去试，读着像在教人，改回陈述。\n\n"
                "用词。行业词出现在稿子里，多半是从别处搬来的，去掉。")
        r = stance.report(text, "marketing")
        self.assertGreaterEqual(r["noun_list"], 3)

    def test_symmetry(self):
        text = "同一句话，在两种文体里，一个是毛病，一个是必需。"
        r = stance.report(text, "marketing")
        self.assertEqual(r["symmetry"], 1)

    def test_parallel_sentences(self):
        text = "叙事要短句。说明要名词。教程要编号。"
        r = stance.report(text, "marketing")
        self.assertGreaterEqual(r["parallel_sent"], 3)


if __name__ == "__main__":
    unittest.main()
