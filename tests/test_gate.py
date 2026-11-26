"""过检门禁离线回归。

覆盖：支线条数与占比双阈值、解释句与结尾评价、字数口径（总字符而非汉字）、
证据线四种结局（DELIVER / REVISE / 哈希不符 / 无证据）、CLI 退出码。
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import pass_gate  # noqa: E402

MAIN = "他把卡放在机器旁边，没还我，先去给另一个人配钥匙。那人等着，手里捏着张纸。"
BRANCH = "一个老太太过来，问信箱钥匙能不能配。他说那种配不了，得找物业。她站了一会儿走了。"
HEAD = "楼下配钥匙的摊子。他说能配。我问多少钱。他说十块。"
TAIL = "旧卡角上磨白了一块。到底为什么配不了，老板没说清，我也没再问。"


def build(branches=5, main_repeat=20):
    text = HEAD + "\n\n" + (MAIN + "\n\n") * main_repeat + (BRANCH + "\n\n") * branches + TAIL
    return text


def outline(branches=5):
    return {"main": "配门禁卡没配成",
            "digressions": [{"text": "支线%d" % i, "chars": 44, "payoff": None}
                            for i in range(branches)]}


class StructureTest(unittest.TestCase):
    def test_chars_is_total_not_han(self):
        text = build()
        st = pass_gate.structural(text, outline())
        self.assertEqual(st["chars"], len(text))
        self.assertLess(st["han"], st["chars"])

    def test_five_branches_ready(self):
        st = pass_gate.structural(build(5), outline(5))
        self.assertTrue(st["structure_ready"], st["problems"])
        self.assertEqual(st["outline"]["unresolved"], 5)
        self.assertGreaterEqual(st["outline"]["digression_ratio"], 0.15)

    def test_three_branches_blocked(self):
        st = pass_gate.structural(build(3), outline(3))
        self.assertFalse(st["structure_ready"])
        self.assertTrue(any("支线" in p for p in st["problems"]), st["problems"])

    def test_payoff_is_not_counted(self):
        out = outline(5)
        for d in out["digressions"][:3]:
            d["payoff"] = "后文呼应"
        st = pass_gate.structural(build(5), out)
        self.assertEqual(st["outline"]["unresolved"], 2)
        self.assertFalse(st["structure_ready"])

    def test_explanation_blocks(self):
        text = build().replace(
            HEAD, HEAD + "因为系统换过。所以配不了。这说明卡不是原厂。因此只能重办。可见问题不在摊子。")
        st = pass_gate.structural(text, outline())
        self.assertGreater(st["explain_ratio"], 0.04, st["explain_ratio"])
        self.assertTrue(any("解释句" in p for p in st["problems"]))

    def test_evaluative_ending_blocks(self):
        text = build().replace(TAIL, "总之，这件事值得记住。")
        st = pass_gate.structural(text, outline())
        self.assertTrue(st["closure"])
        self.assertTrue(any("结尾" in p for p in st["problems"]))

    def test_quoted_dialogue_flagged(self):
        text = (build().replace("他说能配。", "他说：“能配。”")
                .replace("我问多少钱。", "我问：“多少钱？”")
                .replace("他说十块。", "他说：“十块。”")
                .replace("他说那种配不了", "他说：“那种配不了。”"))
        st = pass_gate.structural(text, outline())
        self.assertGreater(st["quoted_dialogue_ratio"] or 0, 0.5)
        self.assertTrue(any("引号" in p for p in st["problems"]))

    def test_no_outline_never_ready(self):
        st = pass_gate.structural(build(), None)
        self.assertIsNone(st["structure_ready"])


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.text = build()
        self.st = pass_gate.structural(self.text, outline())
        self.st["sha256"] = hashlib.sha256(self.text.encode("utf-8")).hexdigest()

    def write(self, risk, sha=None, chars=None):
        name = "case"
        with open(os.path.join(self.dir, name + "-朱雀结果.json"), "w", encoding="utf-8") as f:
            json.dump({"综合风险占比": risk, "整体置信度": 0.52, "人工占比": 1 - risk}, f)
        with open(os.path.join(self.dir, name + "-朱雀调用记录.json"), "w", encoding="utf-8") as f:
            json.dump({"submitted_sha256": sha or self.st["sha256"],
                       "submitted_chars": chars if chars is not None else self.st["chars"],
                       "completed_at": "2026-11-18T08:45:00+08:00"}, f)
        return pass_gate.load_proof(pass_gate.Path(self.dir), name)

    def test_deliver(self):
        proof = self.write(0.3207)
        verdict, notes = pass_gate.judge(self.st, proof, 0.5)
        self.assertEqual(verdict, "DELIVER", notes)

    def test_revise(self):
        proof = self.write(1.0)
        verdict, notes = pass_gate.judge(self.st, proof, 0.5)
        self.assertEqual(verdict, "REVISE", notes)

    def test_hash_mismatch(self):
        proof = self.write(0.1, sha="0" * 64)
        verdict, notes = pass_gate.judge(self.st, proof, 0.5)
        self.assertEqual(verdict, "UNVERIFIED")
        self.assertTrue(any("哈希" in n for n in notes))

    def test_chars_mismatch(self):
        proof = self.write(0.1, chars=1)
        verdict, notes = pass_gate.judge(self.st, proof, 0.5)
        self.assertEqual(verdict, "UNVERIFIED")
        self.assertTrue(any("字数" in n for n in notes))

    def test_no_proof(self):
        verdict, _ = pass_gate.judge(self.st, None, 0.5)
        self.assertEqual(verdict, "UNVERIFIED")


class CliTest(unittest.TestCase):
    def run_cli(self, *args):
        cmd = [sys.executable, os.path.join(ROOT, "scripts", "pass_gate.py")] + list(args)
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")

    def test_missing_file(self):
        r = self.run_cli("不存在.txt")
        self.assertEqual(r.returncode, 2)

    def test_json_without_proof(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "a.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write(build())
        o = os.path.join(d, "o.json")
        with open(o, "w", encoding="utf-8") as f:
            json.dump(outline(), f)
        r = self.run_cli(p, "--outline", o, "--json")
        self.assertEqual(r.returncode, 1)
        data = json.loads(r.stdout)
        self.assertEqual(data["verdict"], "UNVERIFIED")
        self.assertTrue(data["structure_ready"])

    def test_proof_requires_both_args(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "a.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write(build())
        r = self.run_cli(p, "--proof-dir", d)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
