#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""候选独立性读数。

多候选比选的收益取决于候选之间是否独立。这个脚本只做离线读数，
不检测、不判定、不设过检门槛：

- lexical：汉字 3-gram Jaccard。高说明换皮式重复。
- opener：段首前 4 个汉字的重合。高说明段落职能入口撞车。
- shape：平均句长、短句比、段数、段长 CV 的归一化距离。低说明节奏同构。

用法:
    python scripts/diversity.py a.md b.md c.md
    python scripts/diversity.py a.md b.md c.md --json
"""
import argparse
import json
import re
import statistics
import sys

HAN = re.compile(r"[\u4e00-\u9fff]")
SENT = re.compile(r"[。！？!?\n]+")


def han(text):
    return "".join(HAN.findall(text))


def ngrams(text, n=3):
    s = han(text)
    return {s[i:i + n] for i in range(max(0, len(s) - n + 1))}


def openers(text, n=4):
    out = set()
    for p in text.splitlines():
        p = p.strip()
        if not p:
            continue
        s = han(p)[:n]
        if s:
            out.add(s)
    return out


def jaccard(a, b):
    return len(a & b) / len(a | b) if a or b else 0.0


def shape(text):
    paras = [p.strip() for p in text.splitlines() if p.strip()]
    sents = [s.strip() for s in SENT.split(text) if HAN.search(s)]
    lens = [len(han(s)) for s in sents] or [0]
    plens = [len(han(p)) for p in paras] or [0]
    avg = sum(lens) / len(lens)
    short = sum(1 for x in lens if x <= 10) / len(lens)
    pcv = (statistics.pstdev(plens) / statistics.mean(plens)) if statistics.mean(plens) else 0
    return {
        "paras": len(paras),
        "avg_sent_len": round(avg, 2),
        "short_ratio": round(short, 3),
        "para_len_cv": round(pcv, 3),
    }


def shape_distance(a, b):
    # 全部缩到 0-1 区间；只是读数，不叫相似度，也不做门禁。
    d_para = min(1.0, abs(a["paras"] - b["paras"]) / 30.0)
    d_len = min(1.0, abs(a["avg_sent_len"] - b["avg_sent_len"]) / 40.0)
    d_short = min(1.0, abs(a["short_ratio"] - b["short_ratio"]) / 0.5)
    d_cvb = min(1.0, abs(a["para_len_cv"] - b["para_len_cv"]) / 1.0)
    return round((d_para + d_len + d_short + d_cvb) / 4, 3)


def read(paths):
    out = []
    for p in paths:
        with open(p, encoding="utf-8") as f:
            text = f.read()
        out.append({
            "path": p,
            "name": p.rsplit("/", 1)[-1].rsplit("\\", 1)[-1],
            "grams": ngrams(text),
            "openers": openers(text),
            "shape": shape(text),
        })
    return out


def compare(items):
    rows = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            lex = jaccard(a["grams"], b["grams"])
            op = jaccard(a["openers"], b["openers"])
            sd = shape_distance(a["shape"], b["shape"])
            rows.append({
                "a": a["name"], "b": b["name"],
                "lexical": round(lex, 3), "opener": round(op, 3), "shape_distance": sd,
                "likely_repeat": lex >= 0.30 or (op >= 0.60 and sd <= 0.10),
            })
    return rows


def compare_texts(named_texts):
    items = []
    for name, text in named_texts:
        items.append({
            "name": name, "grams": ngrams(text), "openers": openers(text),
            "shape": shape(text),
        })
    return compare(items)


def main(argv=None):
    ap = argparse.ArgumentParser(description="候选独立性读数")
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    items = read(args.paths)
    rows = compare(items)
    if args.json:
        print(json.dumps({
            "note": "离线读数；likely_repeat 只是换皮式重复提示，不是过检判定。",
            "candidates": [{"name": x["name"], "shape": x["shape"]} for x in items],
            "pairs": rows,
        }, ensure_ascii=False, indent=2))
        return 0
    print(f"{'候选A':<22}{'候选B':<22}{'词面':>8}{'段首':>8}{'形态距离':>10}  提示")
    print("-" * 74)
    for r in rows:
        flag = "近似重复" if r["likely_repeat"] else "可当独立候选"
        print(f"{r['a']:<22}{r['b']:<22}{r['lexical']:>8.3f}{r['opener']:>8.3f}"
              f"{r['shape_distance']:>10.3f}  {flag}")
    print("-" * 74)
    print("读数只提示候选是否像换皮；正式独立性仍取决于题材、证据与结构方向是否真的不同。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
