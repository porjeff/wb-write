"""同稿对照实验（controlled probe）离线回归。

覆盖：自动识别变化维度、文字零改动判定、多变量对照不冒充因果证据、
累计到阈值才降权、降权只影响该维度、写回去重、CLI 只读调用。
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import rules  # noqa: E402

PASS, FAIL = [], []


def check(label, cond, extra=""):
    (PASS if cond else FAIL).append(label)
    if not cond:
        raise AssertionError("%s %s" % (label, extra))


def load_sr():
    with open(os.path.join(ROOT, "data", "style-rules.json"), encoding="utf-8") as f:
        return json.load(f)


A = ("镜子装在轿厢后壁，多半齐胸高。有人说是给上班的人整理领带用的。"
     "这理由太顺了，顺到不像全部。装镜子能让电梯显大在住宅楼里说得通，"
     "货梯没人管这个。四面钢皮，蹭一下就是一道印。")
# 与 A 逐字相同（去空白后），只改分段
A_SPLIT = ("镜子装在轿厢后壁，多半齐胸高。\n\n"
           "有人说是给上班的人整理领带用的。\n\n"
           "这理由太顺了，顺到不像全部。装镜子能让电梯显大在住宅楼里说得通，"
           "货梯没人管这个。四面钢皮，蹭一下就是一道印。")
B = ("先说不用装的三种梯。观光梯四面是玻璃，再贴一面没人看。"
     "病床梯侧壁要留给扶手，推车回旋的时候那面墙空着比贴镜子管用。"
     "要是已经装了，位置比材质要紧。只要扶手还在侧壁，镜子就得往后挪。")


def meta(rb=1.0, ra=1.0, cb=0.58, ca=0.58):
    return {"doc": "probe-test", "label_before": "v1", "label_after": "v2",
            "risk_before": rb, "risk_after": ra,
            "conf_before": cb, "conf_after": ca}


class ProbeTests(unittest.TestCase):
    def test_autodetect_changed_dims_and_text_identity(self):
        sr = load_sr()
        r = rules.controlled_probe(A, A_SPLIT, meta(), sr)
        check("逐字未动判定为 True", r["text_identical"])
        check("自动找出段级变化维度", "single_sent_para" in r["changed_dims"],
              str(r["changed_dims"]))
        check("段长参差同时变化", "para_len_cv" in r["changed_dims"])
        check("多维度同时变化标 multi_dim", r["scope"] == "multi_dim")
        check("risk/conf 相同判 null_effect", r["verdict"] == "null_effect")
        check("多维度对照不作因果证据", r["usable_as_evidence"] is False)

    def test_multivariable_rewrite_is_not_causal_evidence(self):
        sr = load_sr()
        r = rules.controlled_probe(A, B, meta(1.0, 1.0, 0.58, 0.92), sr)
        check("重写稿文字不同", not r["text_identical"])
        check("换路线判 multi_variable", r["verdict"] == "multi_variable")
        check("置信度变化被记录", r["conf_delta"] == 0.34, str(r["conf_delta"]))
        check("多变量对照不作证据", r["usable_as_evidence"] is False)

    def test_verdicts(self):
        sr = load_sr()
        cases = [(1.0, 0.6, 0.5, 0.5, "improved"),
                 (0.6, 1.0, 0.5, 0.5, "worsened"),
                 (0.8, 0.8, 0.5, 0.9, "confidence_only")]
        for rb, ra, cb, ca, want in cases:
            r = rules.controlled_probe(A, A_SPLIT, meta(rb, ra, cb, ca), sr)
            check("判定 %s" % want, r["verdict"] == want, r["verdict"])

    def test_probe_status_only_counts_single_dim(self):
        sr = load_sr()
        sr["controlled_probes"] = [
            {"doc": "d1", "scope": "multi_dim", "verdict": "null_effect",
             "changed_dims": {"single_sent_para": [1, 2]}},
            {"doc": "d2", "scope": "single_dim", "verdict": "improved",
             "changed_dims": {"single_sent_para": [1, 2]}},
            {"doc": "d3", "scope": "single_dim", "verdict": "null_effect",
             "changed_dims": {"short_sent_ratio": [10, 20]}},
        ]
        st = rules.probe_status(sr)
        check("multi_dim 不计入", "single_sent_para" not in st, str(st))
        check("improved 不计入", st.get("short_sent_ratio", {}).get("null_effect_docs") == 1)

    def test_downweight_needs_two_independent_docs(self):
        sr = load_sr()
        thr = sr["probe_policy"]["min_probes_for_downweight"]
        check("阈值配置存在且 >=2", thr >= 2, str(thr))
        sr["controlled_probes"] = [
            {"doc": "d1", "scope": "single_dim", "verdict": "null_effect",
             "changed_dims": {"short_sent_ratio": [10, 20]}},
        ]
        st1 = rules.probe_status(sr)
        check("1 篇不降权", not st1["short_sent_ratio"]["downweighted"])
        # 同一 doc 重复不算独立样本
        sr["controlled_probes"].append(
            {"doc": "d1", "scope": "single_dim", "verdict": "null_effect",
             "changed_dims": {"short_sent_ratio": [10, 25]}})
        st2 = rules.probe_status(sr)
        check("同一 doc 重复不计为 2 篇",
              st2["short_sent_ratio"]["null_effect_docs"] == 1)
        sr["controlled_probes"].append(
            {"doc": "d2", "scope": "single_dim", "verdict": "null_effect",
             "changed_dims": {"short_sent_ratio": [12, 22]}})
        st3 = rules.probe_status(sr)
        check("第 2 篇独立稿触发降权", st3["short_sent_ratio"]["downweighted"])

    def test_downweight_only_affects_that_dimension(self):
        sr = copy.deepcopy(load_sr())
        sr["controlled_probes"] = [
            {"doc": "d%d" % i, "scope": "single_dim", "verdict": "null_effect",
             "changed_dims": {"short_sent_ratio": [10, 20]}} for i in range(2)
        ]
        sa = rules.build_style_actions(sr, "narrative", {}, set())
        flat = [r for g in sa["groups"].values() for r in g]
        by = {r["dim"]: r for r in flat}
        check("被降权维度不作改稿目标",
              by.get("short_sent_ratio", {}).get("as_target") is False)
        check("其它维度仍是改稿目标",
              by.get("sent_len_cv", {}).get("as_target") is True)
        check("规则卡带对照策略", bool(sa["probe_policy"]))

    def test_record_probe_dedup_uses_temp_file(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "style.json")
            sr = load_sr()
            sr["controlled_probes"] = []
            r = rules.controlled_probe(A, A_SPLIT, meta(), sr)
            rules.record_probe(r, sr, path)
            rules.record_probe(dict(r), sr, path)
            with open(path, encoding="utf-8") as f:
                written = json.load(f)
            check("同指纹只留一条", len(written["controlled_probes"]) == 1)

    def test_cli_probe_readonly(self):
        with tempfile.TemporaryDirectory() as td:
            p1 = os.path.join(td, "a.txt")
            p2 = os.path.join(td, "b.txt")
            with open(p1, "w", encoding="utf-8") as f:
                f.write(A)
            with open(p2, "w", encoding="utf-8") as f:
                f.write(A_SPLIT)
            style_path = os.path.join(ROOT, "data", "style-rules.json")
            with open(style_path, "rb") as f:
                before = f.read()
            r = subprocess.run(
                [sys.executable, os.path.join(ROOT, "scripts", "rules.py"),
                 "probe", p1, p2, "--doc", "cli-test",
                 "--risk-before", "1.0", "--risk-after", "1.0",
                 "--conf-before", "0.58", "--conf-after", "0.58", "--json"],
                cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
            out = json.loads(r.stdout) if r.returncode == 0 else {}
            check("CLI exit 0", r.returncode == 0, r.stderr[:200])
            check("CLI 返回 verdict", out.get("verdict") == "null_effect", str(out)[:200])
            with open(style_path, "rb") as f:
                check("不带 --apply 不写规则库", f.read() == before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
