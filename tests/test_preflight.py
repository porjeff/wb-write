"""自检入口离线回归。

覆盖：四项合并判定、数值区间校准、缺台账阻断、CLI 退出码。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import preflight  # noqa: E402

LONG = "\n\n".join([
    "我不信这个数。今天在本机试到 729 个字符，没报错。",
    "网上到处在传，Windows 的路径不能超过 260 个字符。",
    "怎么建的。Python，一层目录十个字符，往上叠到第 60 层。系统没拦我，长度是用 len 数的。",
    "我以为 Python 偷偷加了长路径前缀。查了，没有。",
    "开关在注册表里，一项叫 LongPathsEnabled，这台机器是 1。",
    "开关是 1 也不够。程序自己还得声明支持长路径，才走得通。",
    "同一台机器，命令行工具叠了三十层，建出 389 个字符的目录，成了。cmd 建同一个路径，直接报语法错误。",
    "两个程序用的是同一个账号。一个声明了长路径，一个没声明。",
    "中间还搞错一次。目录没建成，压缩命令在根目录打了个包，59583 字节。删掉，重来。",
    "我没把开关关掉再试一遍，也没换第二台机器。260 在哪台机器上生效，我只能说到我这一台。",
    "路径一长，备份会漏。备份工具、老安装包、一部分压缩软件直接失败，资源管理器里看着正常。",
    "等到要恢复，才发现文件根本没进去。",
    "我测到的这个数字，只在这台机器上成立。开关是 0 的机器我没试过，不敢替它下结论。",
])

EMPTY_LEDGER = {"speech": [], "quotes": [], "facts": []}


class PreflightTest(unittest.TestCase):
    def _write(self, text, suffix=".txt"):
        f = tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False,
                                        encoding="utf-8")
        f.write(text if isinstance(text, str) else json.dumps(text, ensure_ascii=False))
        f.close()
        return f.name

    def test_clean_passes(self):
        p = self._write(LONG)
        led = self._write(EMPTY_LEDGER, ".json")
        try:
            r = preflight.run(p, "explainer", led)
            self.assertTrue(r["ok"], r["bad"])
        finally:
            os.unlink(p)
            os.unlink(led)

    def test_third_party_revises(self):
        p = self._write(LONG + "\n\n本文介绍一个方法。所谓长路径，指的是超过 260 个字符。\n\n由此可见，需要重视。")
        led = self._write(EMPTY_LEDGER, ".json")
        try:
            r = preflight.run(p, "explainer", led)
            self.assertFalse(r["ok"])
            self.assertTrue(any("立场" in b for b in r["bad"]), r["bad"])
        finally:
            os.unlink(p)
            os.unlink(led)

    def test_missing_ledger_blocks(self):
        p = self._write(LONG + "\n\n小周在群里问，是不是你动的。")
        try:
            r = preflight.run(p, "explainer")
            self.assertFalse(r["ok"])
            self.assertTrue(any("材料" in b for b in r["bad"]), r["bad"])
        finally:
            os.unlink(p)

    def test_cli_exit_code(self):
        p = self._write(LONG)
        led = self._write(EMPTY_LEDGER, ".json")
        try:
            out = subprocess.run([sys.executable, str(Path(ROOT) / "scripts" / "preflight.py"),
                                  p, "--genre", "explainer", "--ledger", led, "--json"],
                                 capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            data = json.loads(out.stdout)
            self.assertTrue(data["ok"])
        finally:
            os.unlink(p)
            os.unlink(led)

    def test_brief_calibration_allows_dense_numbers(self):
        brief = preflight.load_brief("explainer")
        lo, hi = brief["concrete_per_100"]
        self.assertGreaterEqual(hi, 10.28)


if __name__ == "__main__":
    unittest.main()
