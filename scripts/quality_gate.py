#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""质量门禁：只拦硬缺陷，不给文章打分。

过检规则会诱导两种坏写法：注水凑长度、跑题凑支线。这个脚本拦的就是这些，
以及空转套话、连续抽象、段落复读、句子失控。它不评价文采，不预测分数，
也不因为某项读数不漂亮就否掉一篇好稿。

用法：
  python scripts/quality_gate.py 稿子.txt --genre narrative
  python scripts/quality_gate.py 稿子.txt --json
  python scripts/quality_gate.py 稿子.txt --strict     # 有警告也退出 1

退出码：0 无硬缺陷 / 1 有硬缺陷（或 --strict 下有警告）/ 2 输入错误
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HAN = re.compile(r"[\u4e00-\u9fff]")
SENT_SPLIT = re.compile(r"[。！？!?\n]+")

CHECKLIST_PATH = Path(__file__).resolve().parent.parent / "data" / "humanizer-checklist.json"


def load_checklist() -> list[dict]:
    try:
        d = json.loads(CHECKLIST_PATH.read_text(encoding="utf-8"))
        return d.get("items") or []
    except (FileNotFoundError, json.JSONDecodeError):
        return []


CHECKLIST = load_checklist()

# 空转套话：删掉不影响任何信息
FILLER = re.compile(
    r"值得注意的是|不难发现|不难看出|总的来说|综上所述|众所周知|显而易见|"
    r"可以说|从某种意义上|在一定程度上|在我看来|笔者认为|需要指出的是|"
    r"毋庸置疑|不言而喻|由此可见|换句话说|也就是说"
)
# 抽象判断：没有具体主体的评价
ABSTRACT = re.compile(
    r"是一种|是一个|体现了|反映了|本质上|核心在于|关键在于|价值在于|"
    r"意义在于|意味着|标志着|彰显了|凸显了|有助于|有利于|起到了.{0,6}作用"
)
# 叙述者态度：真人会表态，中性记录最像 AI
ATTITUDE = re.compile(
    r"真是服了|服了|受不了|无语|离谱|什么玩意儿|气人|搞笑|我也是|"
    r"看不惯|我就想问|烦死|折腾|至于吗|何必|说白了|说实话|讲真|"
    r"懒得|干脆|就这|还要怎样|真是|偏偏|没提|没再说|算了|不管|随他"
)
# 静态环境描写：不推进事件，文学腔的典型标记
STATIC_DESC = re.compile(r"有股.{0,6}味|泛着|映着|反着光|透着|显得|仿佛|像是|给人一种|弥漫")
# 具体锚：数字、专名、文件名、型号；量词必须跟在数字后，避免「普遍」「层次」误判
CONCRETE = re.compile(
    r"\d+|[A-Za-z]{2,}|[（(][^）)]{1,12}[）)]|"
    r"(?:\d+|[一二三四五六七八九十百千万]+)多?\s*"
    r"(?:元|块|米|厘米|公分|分钟|小时|天|周|月|年|次|遍|个|岁|层|楼|号|版|条|颗|圈|斤|升|度)"
)


QUOTED = re.compile(r"[「“『`][^」”』`]{0,60}[」”』`]")


def mask_quotes(text: str) -> str:
    """引号里的词是「被提到的词」，不是「正在使用的词」。"""
    return QUOTED.sub("□", text)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in SENT_SPLIT.split(text) if HAN.search(s)]


def paragraphs(text: str) -> list[str]:
    return [p.strip() for p in text.split("\n") if p.strip()]


def ngrams(text: str, n: int = 3) -> set[str]:
    chars = "".join(HAN.findall(text))
    return {chars[i:i + n] for i in range(max(0, len(chars) - n + 1))}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def analyse(text: str, genre: str = "") -> dict:
    sents = sentences(text)
    paras = paragraphs(text)
    han = len(HAN.findall(text))
    lens = [len(HAN.findall(s)) for s in sents] or [0]
    avg = sum(lens) / len(lens)
    longest = max(lens) if lens else 0
    short = sum(1 for n in lens if n <= 10) / len(lens)

    filler_hits = [(i + 1, s) for i, s in enumerate(sents) if FILLER.search(s)]

    abstract_run, run, run_at = 0, 0, 0
    for i, s in enumerate(sents):
        if ABSTRACT.search(s) and not CONCRETE.search(s):
            run += 1
            if run > abstract_run:
                abstract_run, run_at = run, i - run + 2
        else:
            run = 0

    dup = []
    for i in range(1, len(paras)):
        score = jaccard(ngrams(paras[i - 1]), ngrams(paras[i]))
        if score >= 0.92:
            dup.append((i, i + 1, round(score, 2)))

    plens = [len(HAN.findall(p)) for p in paras] or [0]
    span_ratio = (max(plens) / min(plens)) if min(plens) else 999

    concrete = len(CONCRETE.findall(text))
    attitude = len(ATTITUDE.findall(text))
    static_desc = len(STATIC_DESC.findall(text))
    defects, warnings = [], []

    hits = []
    for item in CHECKLIST:
        only = item.get("only")
        if genre and only and genre not in only:
            continue
        if genre and genre in (item.get("off") or []):
            continue
        flags = re.M if item.get("multiline") or item["id"] == "heading_decor" else 0
        target = mask_quotes(text) if item.get("skip_in_quotes") else text
        found = re.findall(item["pattern"], target, flags)
        if len(found) < item.get("min_count", 1):
            continue
        if found:
            hits.append({
                "id": item["id"],
                "label": item["label"],
                "strength": item["strength"],
                "count": len(found),
                "fix": item["fix"],
            })
    hard_total = sum(h["count"] for h in hits if h["strength"] == "hard")
    # 真人语料硬项数 p50=0、p90=7；阈值 3 会误伤 28%
    if hard_total >= 8:
        defects.append("AI 写作模式 %d 处：%s" %
                       (hard_total, "、".join("%s×%d" % (h["label"], h["count"])
                                              for h in hits if h["strength"] == "hard")))
    elif hits:
        warnings.append("AI 写作模式 %d 项：%s" %
                        (len(hits), "、".join(h["label"] for h in hits)))

    # 2026-11-25 删除"无叙述者态度"警告：这是内容层要求。
    # 去人称实验证明第三人称客观稿能到 risk=0.0，态度不是判定变量。
    # 新闻、报告、学术、说明本就不表态，提醒它们等于逼所有文体写同一种自述。
    if static_desc >= 2:
        warnings.append("静态环境描写 %d 处，删掉换成动作" % static_desc)

    if len(filler_hits) >= 3:
        defects.append("空转套话 %d 处（首处第 %d 句：%s）" %
                       (len(filler_hits), filler_hits[0][0], filler_hits[0][1][:30]))
    elif filler_hits:
        warnings.append("空转套话 1 处：%s" % filler_hits[0][1][:30])

    if abstract_run >= 3:
        defects.append("连续 %d 句抽象判断且无具体锚（起于第 %d 句）" % (abstract_run, run_at))

    if dup:
        defects.append("相邻段复读：第 %d/%d 段相似度 %.2f" % dup[0])

    # 平均句长 p90=29.4、p95=30.4
    avg_cap = 35
    if avg > avg_cap:
        defects.append("平均句长 %.1f 汉字，长句拖沓" % avg)
    elif avg < 9 and len(sents) >= 10:
        defects.append("平均句长 %.1f 汉字，碎到读不通" % avg)
    elif avg > 26:
        warnings.append("平均句长 %.1f 汉字，偏长" % avg)

    # 政论、报告、新闻的长句是功能：人民日报评论实测平均 46.8 字、最长 91 字
    # 154 篇真人语料：最长句 p50=73、p90=108、p95=113。原来 75 的线误伤 42%
    long_cap = 110
    if longest > long_cap:
        defects.append("最长句 %d 汉字，需要拆" % longest)

    if span_ratio > 8 and max(plens) > 200:
        warnings.append("段落长度落差 %.1f 倍（最长 %d 字）" % (span_ratio, max(plens)))

    if han >= 300 and concrete / han < 0.02:
        warnings.append("具体锚密度 %.2f/百字，偏低" % (concrete * 100 / han))

    return {
        "chars": len(text),
        "han": han,
        "genre": genre,
        "sentences": len(sents),
        "paras": len(paras),
        "avg_sent_len": round(avg, 1),
        "longest_sent": longest,
        "short_sent_ratio": round(short, 3),
        "concrete_per_100": round(concrete * 100 / han, 2) if han else 0,
        "attitude": attitude,
        "static_desc": static_desc,
        "checklist": hits,
        "checklist_hard": hard_total,
        "filler": len(filler_hits),
        "abstract_run": abstract_run,
        "duplicate_pairs": dup,
        "para_span_ratio": round(span_ratio, 1),
        "defects": defects,
        "warnings": warnings,
        "verdict": "REVISE" if defects else "PASS",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="质量门禁：只拦硬缺陷，不打分")
    ap.add_argument("file")
    ap.add_argument("--genre", default="")
    ap.add_argument("--strict", action="store_true", help="有警告也退出 1")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    p = Path(args.file)
    if not p.exists():
        print("找不到文件：%s" % p, file=sys.stderr)
        return 2
    text = p.read_text(encoding="utf-8").strip()
    if not text:
        print("文件是空的", file=sys.stderr)
        return 2

    r = analyse(text, args.genre)
    r["file"] = str(p)
    r["genre"] = args.genre

    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print("文件      %s%s" % (p.name, "  [%s]" % args.genre if args.genre else ""))
        print("正文      %d 字符 / %d 汉字 / %d 段 / %d 句" %
              (r["chars"], r["han"], r["paras"], r["sentences"]))
        print("句长      平均 %.1f / 最长 %d / 短句 %.0f%%" %
              (r["avg_sent_len"], r["longest_sent"], r["short_sent_ratio"] * 100))
        print("具体锚    %.2f/百字" % r["concrete_per_100"])
        print("结论      %s" % r["verdict"])
        for d in r["defects"]:
            print("  缺陷    %s" % d)
        for w in r["warnings"]:
            print("  提醒    %s" % w)
        if r["verdict"] == "PASS":
            print("\n没有硬缺陷。质量门禁不等于写得好，事实和判断仍需人工看。")

    if r["defects"]:
        return 1
    if args.strict and r["warnings"]:
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    sys.exit(main())
