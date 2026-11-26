#!/usr/bin/env python3
"""六类启发式文体判定的可移植回归测试，不代表主流程的十三类写作路线。

运行：python -B tests/test_genre.py
或：python -B -m unittest discover -s tests -p test_genre.py -v
必需的真实样本缺失时测试失败，不跳过，也不依赖用户工作区中的稿件。
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from genre import ROUTE, detect_genre, topic_profile  # noqa: E402


def read_fixture(relative_path):
    return (HERE / relative_path).read_text(encoding="utf-8")


EXPLAINER = """这款缓存工具用于减少重复请求。它会保留最近一次读取的结果，其有效期由配置决定。
所谓缓存命中，指的是直接复用已有结果。它可以理解为临时副本，这个副本过期后才会重新读取来源。
它适合变化较慢的数据，其限制是无法保证每次读取都得到即时更新。"""

TUTORIAL = """打开设置面板，选择左侧的“账号与安全”。点击绑定手机号，输入收到的六位验证码。
进入高级选项，勾选“允许跨设备同步”，然后返回首页。
接着打开同步开关，等待状态变成已连接。
最后点击保存，重启客户端生效。"""

REPORT = """本季度累计完成订单 12400 笔，同比上升 18.6%，环比上升 4.2%。
其中华东区占比 41%，是主要贡献区域。完成率 92%，未达 95% 的目标。
口径上，退单已在统计前剔除，指标按订单确认时点计算。"""

MARKETING = """这支防晒我闭眼入，平替里的天花板。到手价 89，性价比真的高。
质地不搓泥，成膜快，适合通勤。回购第三次了，推荐指数四星半。"""

OPINION = """我觉得这事的关键不在于工具好不好用，而在于谁会真的用它。
说白了，大部分人的问题不是没工具，是没场景。真正麻烦的是习惯。
与其再找一个新软件，不如先把手上那个用满。"""

NEUTRAL = "山间溪水沿着石缝流过，岸边苔藓潮湿，远处树叶轻响。"


class NarrativeFixtureTests(unittest.TestCase):
    def assert_narrative(self, relative_path):
        result = detect_genre(read_fixture(relative_path))
        self.assertEqual(result["genre"], "narrative", result)
        self.assertEqual(result["confidence"], "high", result)

    def test_l1(self):
        self.assert_narrative("exp/L1.txt")

    def test_l5(self):
        self.assert_narrative("longform/L5_相亲_一次成型通过.txt")

    def test_l6(self):
        self.assert_narrative("longform/L6_辞职_一次成型通过.txt")

    def test_w1(self):
        self.assert_narrative("longform/W1_修车摊.txt")

    def test_w2(self):
        self.assert_narrative("longform/W2_修车摊_单场景.txt")

    def test_missing_fixture_is_not_suppressed(self):
        with patch.object(Path, "read_text", side_effect=FileNotFoundError("必需样本缺失")):
            with self.assertRaises(FileNotFoundError):
                read_fixture("exp/L1.txt")


class SyntheticGenreTests(unittest.TestCase):
    def assert_genre(self, text, expected):
        result = detect_genre(text)
        self.assertEqual(result["genre"], expected, result)
        self.assertTrue(result["confident"], result)

    def test_explainer(self):
        self.assert_genre(EXPLAINER, "explainer")

    def test_tutorial(self):
        self.assert_genre(TUTORIAL, "tutorial")

    def test_report(self):
        self.assert_genre(REPORT, "report")

    def test_marketing(self):
        self.assert_genre(MARKETING, "marketing")

    def test_opinion(self):
        self.assert_genre(OPINION, "opinion")

    def test_described_actions_are_not_instructions(self):
        text = """这款工具用于在多个设备间同步文件。它会自己下载并安装更新，其同步记录保存在本地。
这个过程无需手动干预，所谓增量同步，指的是只传输发生变化的内容。
它的限制是离线期间无法获取远端改动。"""
        result = detect_genre(text)
        self.assertEqual(result["evidence"]["句首指令"], 0, result)
        self.assertEqual(result["genre"], "explainer", result)


class GenreBoundaryTests(unittest.TestCase):
    def test_empty_text(self):
        result = detect_genre("")
        self.assertEqual(result["genre"], "unknown")
        self.assertFalse(result["confident"])

    def test_short_text(self):
        result = detect_genre("今天天气不错。")
        self.assertEqual(result["genre"], "unknown")
        self.assertEqual(result["confidence"], "none")

    def test_whitespace_only(self):
        self.assertEqual(detect_genre(" \n\t ")["genre"], "unknown")

    def test_insufficient_signal(self):
        result = detect_genre(NEUTRAL * 2)
        self.assertEqual(result["genre"], "unknown", result)
        self.assertFalse(result["confident"], result)

    def test_long_low_signal_keeps_legacy_fallback(self):
        result = detect_genre(NEUTRAL * 8)
        self.assertEqual(result["genre"], "explainer", result)
        self.assertEqual(result["confidence"], "low", result)
        self.assertFalse(result["confident"], result)

    def test_scores_cover_only_six_heuristic_classes(self):
        self.assertEqual(set(detect_genre(EXPLAINER)["scores"]),
                         {"narrative", "explainer", "tutorial", "opinion", "report", "marketing"})


class TopicProfileTests(unittest.TestCase):
    def test_supported_mentions_are_deduplicated(self):
        result = topic_profile("Python 与 Python，读《测试入门》；青禾书店。")
        self.assertEqual(result["n"], 3)
        self.assertEqual(result["items"], ["Python", "《测试入门》", "青禾书店"])

    def test_chinese_person_names_are_not_counted(self):
        self.assertEqual(topic_profile("张三和李四讨论写作。")["n"], 0)

    def test_display_limit_does_not_change_total(self):
        result = topic_profile(" ".join(f"Object{i}" for i in range(15)))
        self.assertEqual(result["n"], 15)
        self.assertEqual(len(result["items"]), 12)


class RouteGuidanceTests(unittest.TestCase):
    def test_unknown_uses_reader_and_purpose(self):
        self.assertIn("读者", ROUTE["unknown"])
        self.assertIn("用途", ROUTE["unknown"])

    def test_quality_guidance_keeps_required_elements(self):
        requirements = {
            "explainer": ("读者问题", "机制", "例子", "边界"),
            "tutorial": ("前提", "编号步骤", "验证", "排错"),
            "report": ("口径", "来源", "完整", "结论"),
            "opinion": ("证据", "反例", "限定", "立场"),
        }
        for genre, words in requirements.items():
            with self.subTest(genre=genre):
                for word in words:
                    self.assertIn(word, ROUTE[genre])


if __name__ == "__main__":
    unittest.main(verbosity=2)
