"""质量门禁离线回归。

只验硬缺陷拦截：空转套话、连续抽象、段落复读、句长失控。
不验文采，也不该因为读数不漂亮就否掉好稿。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import quality_gate  # noqa: E402

GOOD = "\n\n".join([
    "那天下午我推车过去，闸有点松。",
    "棚子里的东西已经搬出来一半。矮桌翻过来靠在墙边，桌腿朝上。铁盒子放在桌上，盖子开着。",
    "老陈蹲在地上捆一摞旧内胎，捆得很慢，一圈一圈地绕。他手上全是黑印子。",
    "徒弟站在旁边，手插在兜里，看看这个看看那个，也不伸手。",
    "我问他这是要走。他说晚上的车。",
    "有个人推着车过来，说后胎没气。老陈站起来，看了徒弟一眼。",
    "徒弟过去把车翻过来，摸了摸外胎，说扎了。",
    "补完了，那个人给五块，走了。徒弟把撬棍往桌上一放，声音有点响。",
    "我推着车跟他错过去，闸的事没提。",
    "骑出去一百多米，闸还是松的。",
])


def run(text, *args):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "a.txt")
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return subprocess.run(
        [sys.executable, "-X", "utf8", os.path.join(ROOT, "scripts", "quality_gate.py"), p] + list(args),
        capture_output=True, text=True, encoding="utf-8")


class AnalysisTest(unittest.TestCase):
    def test_checklist_loaded(self):
        self.assertGreaterEqual(len(quality_gate.CHECKLIST), 15)

    def test_checklist_catches_ai_patterns(self):
        text = GOOD + "\n\n值得注意的是，这不是效率问题，而是管理问题——核心在于对齐。"
        r = quality_gate.analyse(text)
        ids = {h["id"] for h in r["checklist"]}
        self.assertIn("staged_runup", ids)
        self.assertIn("dash", ids)
        self.assertIn("ai_words", ids)
        self.assertIn("deep_saying", ids)

    def test_clean_text_no_checklist(self):
        r = quality_gate.analyse(GOOD)
        self.assertEqual(r["checklist"], [])

    def test_genre_off_skips_item(self):
        text = GOOD + "\n\n这个结论在一定程度上成立。"
        on = quality_gate.analyse(text)
        off = quality_gate.analyse(text, "academic")
        self.assertIn("stacked_qualifiers", {h["id"] for h in on["checklist"]})
        self.assertNotIn("stacked_qualifiers", {h["id"] for h in off["checklist"]})

    def test_genre_profile_present(self):
        import json
        d = json.loads(quality_gate.CHECKLIST_PATH.read_text(encoding="utf-8"))
        self.assertIn("academic", d["genre_profiles"])
        self.assertIn("hedging", d["genre_profiles"]["academic"]["allow"])

    def test_good_text_passes(self):
        r = quality_gate.analyse(GOOD)
        self.assertEqual(r["verdict"], "PASS", r["defects"])

    def test_filler_blocks(self):
        text = GOOD + ("\n\n值得注意的是，这件事体现了某种普遍性。换句话说，它反映了结构性的困境。"
                       "总而言之，可以说这就是问题的关键。")
        r = quality_gate.analyse(text)
        self.assertEqual(r["verdict"], "REVISE")
        self.assertTrue(any("空转套话" in d for d in r["defects"]))

    def test_abstract_run_blocks(self):
        text = GOOD + ("\n\n这是一种普遍现象。它体现了深层矛盾。这意味着旧的解释不再成立。")
        r = quality_gate.analyse(text)
        self.assertEqual(r["verdict"], "REVISE")
        self.assertTrue(any("抽象" in d for d in r["defects"]))

    def test_duplicate_paragraph_blocks(self):
        p = "老陈蹲在地上捆一摞旧内胎，捆得很慢，一圈一圈地绕。"
        r = quality_gate.analyse(GOOD + "\n\n" + p + "\n\n" + p)
        self.assertEqual(r["verdict"], "REVISE")
        self.assertTrue(any("复读" in d for d in r["defects"]))

    def test_long_sentence_blocks(self):
        long_sent = "他" + "把每一个内胎都翻过来看一遍然后再放回去，" * 6 + "没说话。"
        r = quality_gate.analyse(GOOD + "\n\n" + long_sent)
        self.assertEqual(r["verdict"], "REVISE")
        self.assertTrue(any("最长句" in d for d in r["defects"]))

    def test_too_many_long_sentences_blocks(self):
        sent = "他把内胎翻过来看了一眼又放回去然后蹲下去继续捆下一摞内胎，"
        text = "\n\n".join([sent * 2 + "没说话。"] * 12)
        r = quality_gate.analyse(text)
        self.assertEqual(r["verdict"], "REVISE")
        self.assertTrue(any("平均句长" in d for d in r["defects"]))


class CliTest(unittest.TestCase):
    def test_missing_file(self):
        r = quality_gate.main(["不存在.txt"])
        self.assertEqual(r, 2)

    def test_pass_exit_zero(self):
        r = run(GOOD)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_revise_exit_one(self):
        r = run(GOOD + "\n\n值得注意的是。换句话说。总的来说。")
        self.assertEqual(r.returncode, 1)

    def test_json_shape(self):
        r = run(GOOD, "--json")
        data = json.loads(r.stdout)
        self.assertIn("defects", data)
        self.assertIn("warnings", data)
        self.assertEqual(data["verdict"], "PASS")


if __name__ == "__main__":
    unittest.main(verbosity=2)
