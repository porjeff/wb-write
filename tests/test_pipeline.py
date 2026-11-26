"""迭代润色流水线离线回归。

覆盖：评分口径（短句是百分数）、任务单给具体句且不重复、涨分保留、
掉分回滚、没有可改项时收敛、程度副词不误伤「二十分钟」。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import pipeline  # noqa: E402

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

BAD = (
    "随着信息技术的快速发展，远程办公逐渐成为一种重要的工作方式。"
    "它不仅提高了员工的时间利用率，而且为企业降低了办公成本。"
    "值得注意的是，远程办公也带来了一些挑战。\n\n"
    "首先，远程办公能够有效提升工作效率。其次，它有助于实现工作与生活的平衡。"
    "此外，它还能够降低企业的运营成本。\n\n"
    "综上所述，远程办公是一把双刃剑。企业应当建立合理的混合办公制度，"
    "在效率与协作之间找到平衡。"
)


class ScoreTest(unittest.TestCase):
    def test_good_beats_bad(self):
        good = pipeline.evaluate(GOOD)
        bad = pipeline.evaluate(BAD)
        self.assertGreater(good["score"], bad["score"])
        self.assertLess(bad["score"], 70)

    def test_short_sent_ratio_is_fraction(self):
        r = pipeline.evaluate(GOOD)
        self.assertGreaterEqual(r["short_sent_ratio"], 0.0)
        self.assertLessEqual(r["short_sent_ratio"], 1.0)

    def test_no_false_degree_on_minutes(self):
        text = GOOD.replace("骑出去一百多米", "骑出去二十分钟")
        r = pipeline.evaluate(text)
        self.assertEqual(r["banned"]["degree_adv"], 0)

    def test_opinion_baseline_note(self):
        self.assertIn("1.00", pipeline.baseline_hint("opinion"))
        self.assertIn("未验证", pipeline.baseline_hint("report"))


class FixTest(unittest.TestCase):
    def test_fixes_point_at_sentences(self):
        rep = pipeline.evaluate(BAD)
        fixes = pipeline.collect_fixes(BAD, rep)
        self.assertTrue(fixes)
        self.assertLessEqual(len(fixes), 5)
        self.assertTrue(any("句" in f["where"] for f in fixes))

    def test_fixes_do_not_repeat_same_sentence(self):
        rep = pipeline.evaluate(BAD)
        fixes = pipeline.collect_fixes(BAD, rep)
        where = [f["where"] for f in fixes if f["where"].startswith("第")]
        self.assertEqual(len(where), len(set(where)), where)

    def test_clean_text_has_no_fix(self):
        rep = pipeline.evaluate(GOOD)
        fixes = pipeline.collect_fixes(GOOD, rep)
        self.assertEqual(fixes, [], [f["title"] for f in fixes])


class RunTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.good = Path(self.dir) / "good.txt"
        self.bad = Path(self.dir) / "bad.txt"
        self.good.write_text(GOOD, encoding="utf-8")
        self.bad.write_text(BAD, encoding="utf-8")
        self.runs = Path(self.dir) / "runs"

    def start(self, f):
        return pipeline.main(["--runs-dir", str(self.runs), "start", str(f), "--genre", "narrative"])

    def run_id(self):
        return sorted(os.listdir(self.runs))[-1]

    def test_start_creates_state_and_task(self):
        self.assertEqual(self.start(self.good), 0)
        rid = self.run_id()
        d = self.runs / rid
        self.assertTrue((d / "state.json").exists())
        self.assertTrue((d / "r0.md").exists())
        self.assertTrue((d / "r1.task.md").exists())
        state = json.loads((d / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["rounds"][0]["verdict"], "baseline")

    def test_improve_is_kept(self):
        self.start(self.bad)
        rid = self.run_id()
        pipeline.main(["--runs-dir", str(self.runs), "next", str(self.good), "--run", rid])
        state = json.loads((self.runs / rid / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["rounds"][-1]["verdict"], "keep")
        self.assertEqual(state["champion"]["file"], "r1.md")

    def test_regression_is_discarded(self):
        self.start(self.good)
        rid = self.run_id()
        pipeline.main(["--runs-dir", str(self.runs), "next", str(self.bad), "--run", rid])
        state = json.loads((self.runs / rid / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["rounds"][-1]["verdict"], "discard")
        self.assertEqual(state["champion"]["file"], "r0.md")

    def test_finish_prints_command(self):
        self.start(self.good)
        rid = self.run_id()
        code = pipeline.main(["--runs-dir", str(self.runs), "finish", "--run", rid])
        self.assertEqual(code, 0)


class ComposeTest(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run(
            [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "pipeline.py")] + list(args),
            capture_output=True, text=True, encoding="utf-8")

    def test_compose_has_constraints(self):
        r = self._run("compose", "--genre", "narrative", "--topic", "测试")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("硬约束", r.stdout)
        self.assertIn("跨文体措辞测试", r.stdout)
        self.assertNotIn("他者原话：直接写", r.stdout)
        self.assertNotIn("带一句情绪", r.stdout)
        self.assertIn("538-683", r.stdout)

    def test_compose_has_no_content_template(self):
        r = self._run("compose", "--genre", "narrative")
        self.assertNotIn("必须有人", r.stdout)
        self.assertNotIn("有人不配合", r.stdout)

    def test_rewrite_runs(self):
        path = Path(tempfile.mkdtemp()) / "good.txt"
        path.write_text(GOOD, encoding="utf-8")
        r = self._run("rewrite", str(path), "--genre", "narrative")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("重写指令", r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
