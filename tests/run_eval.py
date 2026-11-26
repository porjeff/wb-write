#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量评测 analyze.py 的判别效果。

用法:
    python tests/run_eval.py              # 跑全量，打混淆矩阵
    python tests/run_eval.py -v           # 附每篇明细
    python tests/run_eval.py --tune       # 输出各指标在 ai/human 两组的分位数（用于定阈值）

标签口径：
    ai    -> 期望判定为「AI 痕迹重」或「有明显 AI 痕迹」
    mild  -> 期望判定为「有明显 AI 痕迹」（可接受「基本自然」但计入偏差）
    human -> 期望判定为「基本自然」或「读感接近真人」
"""

import argparse
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))

import analyze as A  # noqa: E402

EXPECT = {
    "ai": {"AI 痕迹重，必须重写", "有明显 AI 痕迹，建议改写"},
    "mild": {"有明显 AI 痕迹，建议改写", "AI 痕迹重，必须重写"},
    "human": {"基本自然，局部微调", "读感接近真人"},
}


def band(score):
    if score < 55:
        return "ai"
    if score < 78:
        return "mild"
    return "human"


def load():
    with open(os.path.join(HERE, "corpus.json"), encoding="utf-8") as f:
        return json.load(f)["cases"]


def run(verbose=False):
    cases = load()
    rows = []
    for c in cases:
        r = A.analyze(c["text"], c.get("scene", "general"))
        if "error" in r:
            print(f"[跳过] {c['id']}: {r['error']}")
            continue
        rows.append({
            "id": c["id"],
            "label": c["label"],
            "scene": c.get("scene", "general"),
            "score": r["去AI分"],
            "pred": "gray" if r.get("灰区") else band(r["去AI分"]),
            "verdict": r["判定"],
            "std": r["句长标准差"],
            "burst": r["burstiness"],
            "mid": r["10-20字句占比"],
            "chars": r["总字数(汉字)"],
            "p0": r["问题数"]["P0"],
            "p1": r["问题数"]["P1"],
            "items": [i["item"] for i in r["问题清单"]],
        })

    # 混淆矩阵：gray 不计入错误，单独统计为"需人工判断"
    tp = sum(1 for x in rows if x["label"] in ("ai", "mild") and x["pred"] in ("ai", "mild"))
    fn = sum(1 for x in rows if x["label"] in ("ai", "mild") and x["pred"] == "human")
    fp = sum(1 for x in rows if x["label"] == "human" and x["pred"] in ("ai", "mild"))
    tn = sum(1 for x in rows if x["label"] == "human" and x["pred"] == "human")
    gray = sum(1 for x in rows if x["pred"] == "gray")
    decided = tp + fn + fp + tn

    print("=" * 66)
    print("批量评测报告")
    print("=" * 66)
    print(f"  样本 {len(rows)} 篇（其中灰区转人工 {gray} 篇）")
    print(f"  命中(该改且判该改)  TP={tp}   漏判 FN={fn}")
    print(f"  误杀(不该改判该改)  FP={fp}   正确放行 TN={tn}")
    if decided:
        print(f"  可判定样本准确率 {(tp+tn)/decided*100:.1f}%   "
              f"误杀率 {fp/(fp+tn)*100 if (fp+tn) else 0:.1f}%   "
              f"漏判率 {fn/(tp+fn)*100 if (tp+fn) else 0:.1f}%")
    print("-" * 66)
    hdr = f"{'ID':<4}{'标签':<7}{'场景':<12}{'分':>4}{'判':>6}{'标准差':>8}{'burst':>7}{'中段':>6}{'字数':>6}"
    print(hdr)
    print("-" * 66)
    for x in rows:
        flag = ""
        if x["label"] == "human" and x["pred"] in ("ai", "mild"):
            flag = "  <误杀"
        if x["label"] in ("ai", "mild") and x["pred"] == "human":
            flag = "  <漏判"
        if x["pred"] == "gray":
            flag = "  [灰区→人工]"
        print(f"{x['id']:<4}{x['label']:<7}{x['scene']:<12}{x['score']:>4}{x['pred']:>6}"
              f"{x['std']:>8}{x['burst']:>7}{x['mid']:>6}{x['chars']:>6}{flag}")
        if verbose or flag:
            print(f"      → {x['verdict']}")
            print(f"      → {', '.join(x['items'])}")
    print("=" * 66)
    return rows, (tp, fn, fp, tn)


def tune(rows):
    """输出 ai 组与 human 组的关键指标分位数，用于定阈值。"""
    def q(vals, p):
        vals = sorted(vals)
        if not vals:
            return 0
        k = (len(vals) - 1) * p
        lo = int(k)
        hi = min(lo + 1, len(vals) - 1)
        return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)

    print("\n" + "=" * 66)
    print("指标分位数（用于定阈值）")
    print("=" * 66)
    print(f"{'指标':<14}{'组':<8}{'min':>8}{'p25':>8}{'中位':>8}{'p75':>8}{'max':>8}")
    print("-" * 66)
    for key, name in [("std", "句长标准差"), ("burst", "burstiness"), ("mid", "中段句长占比")]:
        for grp in ("ai", "human"):
            vals = [x[key] for x in rows if x["label"] == grp]
            if not vals:
                continue
            print(f"{name:<14}{grp:<8}{min(vals):>8.2f}{q(vals,.25):>8.2f}"
                  f"{q(vals,.5):>8.2f}{q(vals,.75):>8.2f}{max(vals):>8.2f}")
    print("=" * 66)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--tune", action="store_true")
    args = ap.parse_args()
    rows, _ = run(args.verbose)
    if args.tune:
        tune(rows)


if __name__ == "__main__":
    main()
