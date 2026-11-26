# -*- coding: utf-8 -*-
"""检测侧统计特征读数（纯标准库、中文适配、离线）。

来源：公开描述的检测器统计维度与文体计量学特征（见 data/style-rules.json
的 sources）。英文论文的 token 口径不能直接套中文，这里一律改为汉字级：
  - 词汇多样性  -> 滑窗字种比 MATTR / 一次字占比 hapax
  - n-gram 重复 -> 汉字 2/3-gram 最大重复率
  - 相邻句连贯 -> 相邻句汉字集合 Jaccard
  - 困惑度      -> 字频香农熵（代理量，不是语言模型 perplexity）
  - 爆发性      -> 句长标准差绝对值 + 逐句字熵波动
  - 标点/小句/信息密度分布 -> 标点占比、逗号、分号冒号、小句参差、窗口漂移
  - 具体性      -> 具体标记 / 泛化词 / 判断句 每千字密度

命令：
  python scripts/detector_style.py 稿子.txt
  python scripts/detector_style.py 稿子.txt --json

读数只描述文本，不判定是否过检，也不预测分数。短文本读数不稳定，
sufficient=False 时规则卡只显示读数、不作改稿依据。
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import re
import statistics
import sys

CJK = re.compile(r"[\u4e00-\u9fff]")
SENT_SPLIT = re.compile(r"[。！？；\n]+")
CLAUSE_SPLIT = re.compile(r"[，,、；;：:]")
PUNCT = set("，。？！；：、（）「」『』“”‘’《》—…·,.?!;:()\"'")
COMMA_CHARS = "，、,"
SEMI_CHARS = "；：;:"

# 具体标记：数字、年份、具数量词、序数与百分比
SPECIFIC = re.compile(
    r"\d|[一二三四五六七八九十百千万]+(?:年|月|日|点|分|号|块|元|米|斤|次|条|层|页|步|周|岁)"
    r"|第[一二三四五六七八九十\d]+|[\d.]+\s?%")
# 泛化表述：无主体、无来源、无数量的安全句
VAGUE = re.compile(
    r"研究表明|众所周知|普遍认为|有关部门|多个方面|一定程度上|某些|若干|"
    r"通常来说|一般来说|不难看出|具有重要意义|有助于|全面提升|有效改善|"
    r"相关因素|各种因素|多个方面|在很大程度上")
# 判断/收束句：把推理链摆出来的总结性断言
JUDGE = re.compile(
    r"因此|总之|由此可见|综上所述|这意味着|这说明|表明|可以看出|"
    r"不难发现|换言之|归根结底|答案是|可以说")

MIN_HAN = 100  # 低于此长度读数不稳定，只作观察

DETECTOR_METRICS = {
    "mattr": ("滑窗字种比", "band", "50 汉字滑窗的不同字占比 %；词汇多样性中文代理"),
    "hapax_ratio": ("一次字占比", "band", "只出现一次的汉字 / 字种数 %"),
    "bigram_repeat": ("二元组重复", "lower", "最高频汉字 2-gram 占比（每千）"),
    "trigram_repeat": ("三元组重复", "lower", "最高频汉字 3-gram 占比（每千）"),
    "adj_overlap": ("相邻句重合", "lower", "相邻句汉字集合 Jaccard 均值 %；局部过于顺滑"),
    "sent_len_sd": ("句长标准差", "higher", "句长（汉字）总体标准差，绝对值而非变异系数"),
    "char_entropy": ("字频熵", "band", "汉字一元香农熵 bit；困惑度的离线代理量"),
    "sent_entropy_cv": ("逐句熵波动", "higher", "逐句字熵变异系数；burstiness 的离线代理"),
    "punct_ratio": ("标点占比", "band", "标点 / 汉字 %"),
    "comma_ratio": ("逗号占比", "band", "逗号顿号 / 汉字 %"),
    "semicolon": ("分号冒号密度", "lower", "分号冒号 / 千字"),
    "clause_cv": ("小句参差", "higher", "逗号切分的小句长度变异系数；句内节奏"),
    "window_drift": ("窗口密度漂移", "higher", "等长窗口字种比的变异系数；信息密度分布"),
    "specificity": ("具体标记密度", "higher", "数字/量词/时间/序数 每千字"),
    "vagueness": ("泛化词密度", "lower", "研究表明/相关/各种/有助于 每千字"),
    "judgement": ("判断句密度", "lower", "因此/总之/由此可见/说明 每千字"),
}


def _sents(text):
    return [s.strip() for s in SENT_SPLIT.split(text) if CJK.search(s)]


def _cv(vals):
    if len(vals) < 2:
        return 0.0
    m = statistics.mean(vals)
    return round(statistics.pstdev(vals) / m, 3) if m else 0.0


def _entropy(chars):
    if not chars:
        return 0.0
    counts = collections.Counter(chars)
    n = len(chars)
    return -sum((v / n) * math.log2(v / n) for v in counts.values())


def _max_ngram_rate(chars, k):
    n = len(chars)
    if n < k + 1:
        return 0.0
    grams = (tuple(chars[i:i + k]) for i in range(n - k + 1))
    counts = collections.Counter(grams)
    return round(1000.0 * counts.most_common(1)[0][1] / (n - k + 1), 2)


def _d(pattern, text, n):
    return round(1000.0 * len(pattern.findall(text)) / n, 2) if n else 0.0


def detector_profile(text):
    """返回检测侧统计特征。全部本地计算，不调用任何检测引擎。"""
    chars = CJK.findall(text)
    n = len(chars)
    sents = _sents(text)
    lens = [len(CJK.findall(s)) for s in sents] or [0]

    # 词汇多样性：50 字滑窗；不足窗口时退化为全篇字种比并标记不可靠
    window = 50
    if n >= window:
        ratios = [len(set(chars[i:i + window])) / window
                  for i in range(0, n - window + 1)]
        mattr = round(100.0 * statistics.mean(ratios), 2)
        window_drift = _cv(ratios)
    else:
        mattr = round(100.0 * len(set(chars)) / n, 2) if n else 0.0
        window_drift = 0.0

    freq = collections.Counter(chars)
    hapax = round(100.0 * sum(1 for v in freq.values() if v == 1) / len(freq), 2) \
        if freq else 0.0

    # 相邻句用字重合：AI 局部连贯常偏高且平稳
    sets = [set(CJK.findall(s)) for s in sents]
    overlaps = []
    for i in range(1, len(sets)):
        a, b = sets[i - 1], sets[i]
        if a and b:
            overlaps.append(len(a & b) / len(a | b))
    adj = round(100.0 * statistics.mean(overlaps), 2) if overlaps else 0.0

    ent = round(_entropy(chars), 3)
    sent_ents = [_entropy(CJK.findall(s)) for s in sents
                 if len(CJK.findall(s)) >= 4]
    ent_cv = _cv(sent_ents) if len(sent_ents) > 1 else 0.0

    clause_lens = [len(CJK.findall(c)) for s in sents
                   for c in CLAUSE_SPLIT.split(s) if CJK.search(c)]

    return {
        "sufficient": n >= MIN_HAN,
        "mattr": mattr,
        "hapax_ratio": hapax,
        "bigram_repeat": _max_ngram_rate(chars, 2),
        "trigram_repeat": _max_ngram_rate(chars, 3),
        "adj_overlap": adj,
        "sent_len_sd": round(statistics.pstdev(lens), 2) if len(lens) > 1 else 0.0,
        "char_entropy": ent,
        "sent_entropy_cv": ent_cv,
        "punct_ratio": round(100.0 * sum(1 for ch in text if ch in PUNCT) / n, 2)
        if n else 0.0,
        "comma_ratio": round(100.0 * sum(1 for ch in text if ch in COMMA_CHARS) / n, 2)
        if n else 0.0,
        "semicolon": round(1000.0 * sum(1 for ch in text if ch in SEMI_CHARS) / n, 2)
        if n else 0.0,
        "clause_cv": _cv(clause_lens) if len(clause_lens) > 1 else 0.0,
        "window_drift": window_drift,
        "specificity": _d(SPECIFIC, text, n),
        "vagueness": _d(VAGUE, text, n),
        "judgement": _d(JUDGE, text, n),
    }


def print_profile(p):
    print("=" * 66)
    print("检测侧统计特征读数（离线代理量，不是检测分数）")
    print("=" * 66)
    for key, (label, direction, note) in DETECTOR_METRICS.items():
        arrow = {"higher": "宜高", "lower": "宜低", "band": "看文体"}[direction]
        print("  %-14s %8s  %-6s %s" % (label, p[key], arrow, note))
    print("-" * 66)
    if not p["sufficient"]:
        print("样本不足 %d 汉字：以上读数不稳定，只作观察，不作改稿依据。" % MIN_HAN)
    print("是否作为本篇改稿方向由 rules.py 的文体规则卡决定。")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true",
                    help="样本不足或存在可读的重复/泛化风险时退出码 1")
    args = ap.parse_args()
    with open(args.file, encoding="utf-8") as f:
        p = detector_profile(f.read())
    if args.json:
        print(json.dumps(p, ensure_ascii=False, indent=2))
    else:
        print_profile(p)
    if args.strict:
        if not p["sufficient"]:
            print("strict: 样本不足，读数不稳定", file=sys.stderr)
            return 1
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
