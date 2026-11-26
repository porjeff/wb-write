#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地风险预筛：给候选排序，不替代朱雀。

模型由历史真实检测结果训练，留-top1/3 命中约 0.40（随机 0.33）。
用途只有一个：API 额度有限时，先送本地认为更可能低风险的候选。
绝不输出“作者身份概率”，也不把本地分数当交付证据。

用法:
    python scripts/local_score.py a.txt b.txt c.txt
    python scripts/local_score.py a.txt b.txt c.txt --json
"""
import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(HERE))
import quality_gate as Q  # noqa: E402
import writing_style as W  # noqa: E402
import detector_style as DS  # noqa: E402
import stance as S  # noqa: E402

MODEL_PATH = SKILL / "data" / "local-score-model.json"


def numeric(d):
    out = {}
    for k, v in d.items():
        if isinstance(v, bool):
            out[k] = 1.0 if v else 0.0
        elif isinstance(v, (int, float)):
            out[k] = float(v)
    return out


def features(text):
    f = {}
    f.update(numeric(Q.analyse(text)))
    f.update(numeric(W.style_profile(text)))
    f.update(numeric(DS.detector_profile(text)))
    f.update(numeric(S.report(text)))
    return f


def load_model():
    return json.loads(MODEL_PATH.read_text(encoding="utf-8"))


def score(text, model):
    f = features(text)
    feats = model["features"]
    m = model["model"]
    total = float(m["b"])
    for key, mu, sd, w in zip(feats, m["mean"], m["std"], m["w"]):
        v = float(f.get(key, 0.0))
        total += ((v - mu) / sd) * w
    return max(0.0, min(1.0, total))


def band(x):
    if x < 0.2:
        return "低"
    if x < 0.5:
        return "中"
    return "高"


def main(argv=None):
    ap = argparse.ArgumentParser(description="本地风险预筛排序")
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    model = load_model()
    rows = []
    for p in args.paths:
        if not os.path.exists(p):
            print("文件不存在：", p, file=sys.stderr)
            continue
        text = Path(p).read_text(encoding="utf-8").strip()
        rows.append({
            "path": p, "name": Path(p).name, "chars": len(text),
            "local_risk": round(score(text, model), 4),
        })
    rows.sort(key=lambda x: x["local_risk"])
    if args.json:
        print(json.dumps({
            "note": "候选排序预筛，不是检测器，也不是作者身份概率。",
            "evaluation": model.get("evaluation", {}),
            "rows": rows,
        }, ensure_ascii=False, indent=2))
        return 0
    print(f"{'顺序':<5}{'候选':<26}{'字数':>7}{'本地风险':>10}{'档':>4}")
    print("-" * 56)
    for i, r in enumerate(rows, 1):
        print(f"{i:<5}{r['name']:<26}{r['chars']:>7}{r['local_risk']:>10.4f}{band(r['local_risk']):>4}")
    print("-" * 56)
    ev = model.get("evaluation", {})
    print("提示：本地排序只决定先送谁；交付必须逐版朱雀实测并核对同版哈希。")
    print("留出评估：%s" % ev.get("top1_of_3", {}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
