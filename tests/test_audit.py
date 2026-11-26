"""生产线审计离线回归。

覆盖：114 项分层、无证据判阻断、哈希一致才放行、risk 阈值生效、人工项不计入自动通过。
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import audit  # noqa: E402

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


class ChecklistTest(unittest.TestCase):
    def test_items_over_100(self):
        items = audit.load_items()
        self.assertGreaterEqual(len(items), 100)

    def test_ten_layers(self):
        layers = {it["layer"] for it in audit.load_items()}
        self.assertEqual(len(layers), 10, layers)

    def test_hard_items_exist(self):
        hard = [it for it in audit.load_items() if it["block"] == "hard"]
        self.assertGreater(len(hard), 20)


class CliTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.text = self.dir / "a.txt"
        self.text.write_text(GOOD, encoding="utf-8")

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "audit.py"),
             str(self.text)] + list(args),
            capture_output=True, text=True, encoding="utf-8")

    def write_proof(self, risk=0.0, sha=None, chars=None, name="case"):
        with open(self.dir / (name + "-朱雀结果.json"), "w", encoding="utf-8") as f:
            json.dump({"综合风险占比": risk, "整体置信度": 0.3, "人工占比": 1 - risk}, f)
        with open(self.dir / (name + "-朱雀调用记录.json"), "w", encoding="utf-8") as f:
            json.dump({"submitted_sha256": sha or hashlib.sha256(GOOD.encode()).hexdigest(),
                       "submitted_chars": chars if chars is not None else len(GOOD),
                       "completed_at": "2026-11-18T10:00:00+08:00",
                       "endpoint": "fixture"}, f)

    def test_without_proof_is_blocked(self):
        r = self.run_cli("--genre", "narrative")
        self.assertEqual(r.returncode, 1)
        self.assertIn("BLOCKED", r.stdout)

    def test_with_matching_proof_passes(self):
        self.write_proof(0.0)
        r = self.run_cli("--genre", "narrative", "--proof-dir", str(self.dir),
                         "--name", "case", "--threshold", "0.10")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertNotIn("BLOCKED", r.stdout)
        self.assertIn("自动", r.stdout)

    def test_hash_mismatch_blocks(self):
        self.write_proof(0.0, sha="0" * 64)
        r = self.run_cli("--genre", "narrative", "--proof-dir", str(self.dir),
                         "--name", "case", "--threshold", "0.10")
        self.assertEqual(r.returncode, 1)
        self.assertIn("哈希", r.stdout)

    def test_high_risk_blocks(self):
        self.write_proof(0.9)
        r = self.run_cli("--genre", "narrative", "--proof-dir", str(self.dir),
                         "--name", "case", "--threshold", "0.10")
        self.assertEqual(r.returncode, 1)

    def test_manual_report_written(self):
        self.write_proof(0.0)
        report = self.dir / "manual.md"
        r = self.run_cli("--genre", "narrative", "--proof-dir", str(self.dir),
                         "--name", "case", "--report", str(report))
        self.assertEqual(r.returncode, 0, r.stdout)
        body = report.read_text(encoding="utf-8")
        self.assertIn("人工确认清单", body)
        self.assertIn("[A01]", body)

    def test_json_shape(self):
        self.write_proof(0.0)
        r = self.run_cli("--genre", "narrative", "--proof-dir", str(self.dir),
                         "--name", "case", "--json")
        data = json.loads(r.stdout)
        self.assertIn("summary", data)
        self.assertIn("results", data)
        self.assertGreaterEqual(len(data["results"]), 100)


if __name__ == "__main__":
    unittest.main(verbosity=2)
