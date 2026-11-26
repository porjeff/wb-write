#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一次跑完全部检查：数值、文风、立场、材料、审计硬项。

四条线原来分散在 quality_gate / stance / material / pipeline，写稿时要挨个跑，
漏一条就以为过了。这里合成一个入口，一个结论。

用法：
  python scripts/preflight.py 稿子.txt --genre explainer
  python scripts/preflight.py 稿子.txt --genre explainer --ledger 台账.json
  python scripts/preflight.py 稿子.txt --genre explainer --json

退出码：0 全过 / 1 有必须改的 / 2 输入错误
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import material  # noqa: E402
import profile  # noqa: E402
import quality_gate  # noqa: E402
import stance  # noqa: E402

BRIEFS = HERE.parent / "data" / "genre-briefs.json"
BRIEF_KEY = {"marketing": "wechat", "wechat": "wechat"}
RANGE_KEYS = ("chars", "paras", "avg_sent_len", "longest_sent", "short_sent_ratio",
              "dialogue_ratio", "concrete_per_100", "time_per_100", "idle_line")


def load_brief(genre: str) -> dict:
    p = BRIEFS
    if not p.exists():
        return {}
    d = json.loads(p.read_text(encoding="utf-8"))
    return (d.get("genres") or {}).get(BRIEF_KEY.get(genre, genre)) or {}


def check_numbers(measured: dict, brief: dict) -> tuple[list[str], list[str]]:
    """数值偏离。超出上限 30% 或低于下限 30% 才算必须改，边界内的小偏差只提醒。"""
    bad, warn = [], []
    for k in RANGE_KEYS:
        rng = brief.get(k)
        if not rng or not isinstance(rng, list) or len(rng) != 2:
            continue
        lo, hi = rng
        v = measured.get(k)
        if v is None:
            continue
        if v > hi * 1.3 or (lo > 0 and v < lo * 0.7):
            bad.append("%s %.2f 超出区间 %s–%s" % (k, v, lo, hi))
        elif v < lo or v > hi:
            warn.append("%s %.2f 略偏（区间 %s–%s）" % (k, v, lo, hi))
    return bad, warn


def run(path: str, genre: str, ledger_path: str = "") -> dict:
    text = Path(path).read_text(encoding="utf-8").strip()
    q = quality_gate.analyse(text, genre)
    st = stance.report(text, genre)
    ok_st, st_bad, st_warn = stance.verdict(st)
    ledger = material.load(ledger_path) if ledger_path else {}
    ok_mat, mat_msg = material.verify(text, ledger, genre)
    num_bad, num_warn = check_numbers(profile.measure(Path(path)), load_brief(genre))

    bad = []
    if q["defects"]:
        bad.extend("质量：" + d for d in q["defects"])
    bad.extend("立场：" + d for d in st_bad)
    if not ok_mat:
        bad.append("材料：" + mat_msg)
    bad.extend("数值：" + d for d in num_bad)

    warn = list(q["warnings"]) + list(st_warn) + num_warn
    return {
        "file": str(path),
        "genre": genre,
        "chars": q["chars"],
        "ok": not bad,
        "bad": bad,
        "warn": warn,
        "material": mat_msg,
        "stance": {k: st[k] for k in ("third_party", "instruct", "cost",
                                      "num_tail", "even_rhythm", "i_chain")},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="送检前的一次性自检")
    ap.add_argument("file")
    ap.add_argument("--genre", default="")
    ap.add_argument("--ledger", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    p = Path(args.file)
    if not p.exists():
        print("找不到文件：%s" % p, file=sys.stderr)
        return 2

    r = run(args.file, args.genre, args.ledger)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print("文件      %s  [%s]" % (p.name, args.genre or "未标"))
        print("正文      %d 字符" % r["chars"])
        print("材料      %s" % r["material"])
        print("结论      %s" % ("PASS" if r["ok"] else "REVISE"))
        for b in r["bad"]:
            print("  必改    %s" % b)
        for w in r["warn"]:
            print("  提醒    %s" % w)
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    sys.exit(main())
