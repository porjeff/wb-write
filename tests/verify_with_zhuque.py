#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用朱雀真实检测结果校验本地评分。

对 tests/corpus.json 里的每篇文本调用朱雀，把真实风险占比与本地去AI分并列，
输出相关性、平均绝对偏差，以及最不一致的样本（用于针对性校准）。

用法:
    python tests/verify_with_zhuque.py            # 全量跑（会消耗 API 额度）
    python tests/verify_with_zhuque.py --limit 5  # 只跑前 5 篇试水
    python tests/verify_with_zhuque.py --cache    # 复用上次结果，不重新调用
"""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(SKILL, "scripts"))

import analyze as A          # noqa: E402
import zhuque as Z           # noqa: E402

CACHE = os.path.join(HERE, "zhuque_results.json")


def load_corpus():
    with open(os.path.join(HERE, "corpus.json"), encoding="utf-8") as f:
        return json.load(f)["cases"]


def pearson(xs, ys):
    n = len(xs)
    if n < 2:
        return 0.0
    mx, my = sum(xs) / n, sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = sum((x - mx) ** 2 for x in xs) ** 0.5
    dy = sum((y - my) ** 2 for y in ys) ** 0.5
    return num / (dx * dy) if dx and dy else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--cache", action="store_true", help="复用已有结果")
    args = ap.parse_args()

    if args.cache and os.path.exists(CACHE):
        with open(CACHE, encoding="utf-8") as f:
            rows = json.load(f)["rows"]
        print(f"复用缓存：{CACHE}（{len(rows)} 篇）")
    else:
        key, src = Z.load_key()
        if not key:
            print("未配置朱雀 API Key，先运行：python scripts/zhuque.py --setup", file=sys.stderr)
            return 2
        cases = load_corpus()
        if args.limit:
            cases = cases[:args.limit]

        rows = []
        print(f"开始调用朱雀（密钥来源：{src}），共 {len(cases)} 篇…\n")
        for c in cases:
            r = A.analyze(c["text"], c.get("scene", "general"))
            z = Z.detect(c["text"], key, verbose=False)
            if "error" in z:
                print(f"[失败] {c['id']}: {z['error']}")
                continue
            row = {
                "id": c["id"],
                "label": c["label"],
                "scene": c.get("scene", "general"),
                "local": r["去AI分"],
                "zhuque_risk": round(z["综合风险占比"], 4),
                "zhuque_ai": round(z["AI占比"], 4),
                "zhuque_suspect": round(z["疑似AI占比"], 4),
                "chars": z["字数"],
                "segments": len(z.get("segments") or []),
                "risky_segments": sum(1 for s in (z.get("segments") or []) if s.get("label") in (1, 2)),
            }
            rows.append(row)
            print(f"  {c['id']:<4} local={row['local']:>3}  朱雀风险={row['zhuque_risk']*100:>5.1f}%  "
                  f"AI={row['zhuque_ai']*100:>5.1f}%  疑似={row['zhuque_suspect']*100:>5.1f}%")
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump({"_note": "朱雀真实检测结果缓存，用于校准对照", "rows": rows},
                      f, ensure_ascii=False, indent=2)
        print(f"\n结果已缓存到 {CACHE}")

    # ---- 对照分析 ----
    print("\n" + "=" * 70)
    print("本地评分 vs 朱雀真实判定")
    print("=" * 70)
    print(f"{'ID':<4}{'标签':<7}{'场景':<12}{'本地分':>7}{'朱雀风险':>9}{'AI占比':>8}{'疑似':>7}{'段数':>5}{'风险段':>7}")
    print("-" * 70)
    for x in rows:
        print(f"{x['id']:<4}{x['label']:<7}{x['scene']:<12}{x['local']:>7}"
              f"{x['zhuque_risk']*100:>8.1f}%{x['zhuque_ai']*100:>7.1f}%"
              f"{x['zhuque_suspect']*100:>6.1f}%{x['segments']:>5}{x['risky_segments']:>7}")

    # 相关性：本地分越高应越"像人"，所以与风险占比应负相关
    locals_ = [x["local"] for x in rows]
    risks = [x["zhuque_risk"] for x in rows]
    r = pearson(locals_, risks)
    mae = sum(abs(a / 100 - (1 - b)) for a, b in zip(locals_, risks)) / len(rows) if rows else 0

    print("-" * 70)
    print(f"  相关系数（本地分 vs 朱雀风险）  {r:+.3f}   （期望为负：分越高风险越低）")
    print(f"  平均绝对偏差（换算到同一标尺）  {mae*100:.1f} 分")

    # 分组均值
    for grp in ("ai", "mild", "human"):
        g = [x for x in rows if x["label"] == grp]
        if not g:
            continue
        print(f"  {grp:<6} n={len(g):<2} 本地均分 {sum(x['local'] for x in g)/len(g):>5.1f}   "
              f"朱雀平均风险 {sum(x['zhuque_risk'] for x in g)/len(g)*100:>5.1f}%")

    # 最不一致的样本
    print("-" * 70)
    print("  偏差最大的样本（本地判读与朱雀不一致）")
    scored = sorted(rows, key=lambda x: -abs(x["local"] / 100 - (1 - x["zhuque_risk"])))
    for x in scored[:5]:
        gap = (x["local"] / 100 - (1 - x["zhuque_risk"])) * 100
        direction = "本地偏乐观" if gap > 0 else "本地偏悲观"
        print(f"    {x['id']:<4}({x['label']:<5}) 本地 {x['local']:>3} 朱雀风险 {x['zhuque_risk']*100:>5.1f}%  "
              f"偏差 {gap:+.0f} 分（{direction}）")

    # 关键校验：朱雀判定为人工(风险<20%)但本地判"该改"的，即误杀
    print("-" * 70)
    fp = [x for x in rows if x["zhuque_risk"] < 0.20 and x["local"] < 78]
    fn = [x for x in rows if x["zhuque_risk"] >= 0.40 and x["local"] >= 78]
    print(f"  本地判该改、朱雀判基本人工（潜在误杀）：{len(fp)} 篇"
          + ("：" + "、".join(x["id"] for x in fp) if fp else ""))
    print(f"  本地判自然、朱雀判高风险（漏判）：{len(fn)} 篇"
          + ("：" + "、".join(x["id"] for x in fn) if fn else ""))
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
