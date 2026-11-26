#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""screen —— 多稿比选。

为什么这是核心工具而不是附属工具：
实测结论是——不存在能稳定通过朱雀的写法。短文的配方通过率 67%，
长文的框架搬不走、串接也失效（e59/e62）。既然构造不可靠，就只能靠采样：
一次生成 N 个变体，用真实检测器挑最好的那个。跨模型验证也一样：
同一 brief 用不同模型档位生成候选后，统一按 sha256 存档，再用本命令比选。
不要让检测器结果跟着旧稿走，也不要在同一个稿子上反复改字。

数学上很直接：单稿通过率 p，N 个独立变体里至少一个通过的概率是 1-(1-p)^N。
短文 p≈0.67，3 个变体就到 96%；长文 p 低，就得多写几版。

用法:
    python scripts/screen.py 变体.md                       # 用 === 名字 === 分隔多个变体
    python scripts/screen.py a.md b.md c.md                # 多个文件
    python scripts/screen.py 变体.md --rep 2 --out best.md
    python scripts/screen.py 变体.md --list                # 只看有哪些变体，不检测
"""

import argparse
import glob
import hashlib
import json
import os
import re
import sys

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import diversity as D  # noqa: E402
import lab as L  # noqa: E402
import local_score as LS  # noqa: E402
import zhuque as Z  # noqa: E402

SPLIT_PAT = re.compile(r"^\s*(?:={3,}|-{3,}|#{2,})\s*(.+?)\s*(?:={3,}|-{3,})?\s*$", re.M)


def sha256_text(text):
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def parse_variants(path):
    """支持两种写法：
    1) === 变体名 === 分隔
    2) 整个文件就是一个变体（用文件名命名）
    """
    with open(path, encoding="utf-8") as f:
        text = f.read()
    base = os.path.splitext(os.path.basename(path))[0]
    markers = list(SPLIT_PAT.finditer(text))
    if not markers:
        return [(base, text.strip())]
    out = []
    for i, m in enumerate(markers):
        name = m.group(1).strip("# =-")
        start = m.end()
        end = markers[i + 1].start() if i + 1 < len(markers) else len(text)
        body = text[start:end].strip()
        if body:
            out.append((name or f"{base}_{i+1}", body))
    return out


def screen(variants, key, rep=1, out_path=None, meta=None):
    rows = []
    print("=" * 72)
    print(f"{'变体':<22}{'字数':>6}{'风险':>9}{'conf':>9}{'损失':>8}  判定")
    print("-" * 72)
    for name, text in variants:
        r = L.detect(text, key, rep=rep)
        if "error" in r:
            print(f"{name:<22}  ERR {r['error']}")
            continue
        v = L.verdict(r["risk"], r["conf"], r["chars"])
        mark = {"pass": "✅", "pass_long": "✅", "edge": "⚠", "fail": "❌"}[v]
        rows.append({
            "name": name, "text": text, "chars": r["chars"],
            "sha256": sha256_text(text),
            "risk": r["risk"], "conf": r["conf"], "verdict": v,
            "loss": L.loss(r["risk"], r["conf"]),
        })
        print(f"{mark} {name:<20}{r['chars']:>6}{r['risk']*100:>8.1f}%{r['conf']*100:>8.1f}%"
              f"{L.loss(r['risk'], r['conf']):>8.3f}  {L.verdict_label(v)}  {L.conf_band(r['conf'])}")

    if not rows:
        print("没有可用结果。")
        return None

    print("=" * 72)
    rows.sort(key=lambda x: x["loss"])
    best = rows[0]
    passed = [r for r in rows if L.is_done(r["verdict"])]
    print(f"共 {len(rows)} 个变体，达标 {len(passed)} 个。最优：{best['name']} "
          f"（{best['risk']*100:.0f}% / {best['conf']*100:.0f}%，{L.verdict_label(best['verdict'])}）")
    print(f"最优稿 sha256：{best['sha256']}")

    # 把这一批当成一次"采样实验"记进经验库：这批的通过率就是下一次的先验
    L.log_case({
        "kind": "screen", "operator": "variant_sampling", "para": None,
        "batch_size": len(rows), "batch_pass": len(passed),
        "chars": best["chars"],
        "before": None, "after": {"risk": best["risk"], "conf": best["conf"]},
        "gain": None, "accepted": bool(passed),
        "variants": [{"name": r["name"], "sha256": r["sha256"],
                      "risk": round(r["risk"], 4), "conf": round(r["conf"], 4),
                      "verdict": r["verdict"]} for r in rows],
        "meta": meta or {},
    })

    if not passed:
        print("\n这一批全没过。可做：")
        print("  1) 再加几个变体（采样数不够；短文 p≈0.67 时 3 版够，长文要多写）")
        print("  2) 换结构方向：短文用熟人推让六成分；长文先 --diagnose 找该改的段")
        print("  3) 不要靠加对话/语气词/改人称（实测无效）")

    if out_path:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(best["text"])
        record_path = out_path + ".selection.json"
        with open(record_path, "w", encoding="utf-8") as f:
            json.dump({
                "name": best["name"], "sha256": best["sha256"],
                "chars": best["chars"], "risk": round(best["risk"], 4),
                "conf": round(best["conf"], 4), "verdict": best["verdict"],
                "candidates": len(rows), "passed": len(passed),
                "meta": meta or {},
            }, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(f"\n最优变体已写入：{out_path}")
        print(f"选择记录已写入：{record_path}")
    return best


def main():
    ap = argparse.ArgumentParser(description="多稿比选")
    ap.add_argument("paths", nargs="+", help="变体文件（支持通配符）")
    ap.add_argument("--rep", type=int, default=1)
    ap.add_argument("--out", help="把最优变体写到这里")
    ap.add_argument("--list", action="store_true", help="只列出变体，不检测")
    ap.add_argument("--diversity", action="store_true", help="检测前打印候选独立性读数")
    ap.add_argument("--budget", type=int, default=0,
                    help="API 预算：先用本地模型排序，只送前 N 个候选；0 表示全送")
    ap.add_argument("--local-only", action="store_true", help="只输出本地排序，不调用朱雀")
    args = ap.parse_args()

    variants = []
    for p in args.paths:
        for path in (glob.glob(p) if any(c in p for c in "*?[") else [p]):
            if not os.path.exists(path):
                print(f"文件不存在：{path}")
                continue
            variants.extend(parse_variants(path))

    if not variants:
        print("没有解析到任何变体。")
        return 1

    if args.diversity:
        rows = D.compare_texts(variants)
        print("-" * 72)
        print("候选独立性读数（换皮提示，不是过检判定）")
        for r in rows:
            flag = "近似重复" if r["likely_repeat"] else "可当独立候选"
            print(f"  {r['a']} ↔ {r['b']}：词面 {r['lexical']:.3f}，"
                  f"段首 {r['opener']:.3f}，形态距离 {r['shape_distance']:.3f}，{flag}")
        print("-" * 72)

    if args.list:
        for name, text in variants:
            print(f"{name:<24}{len(text):>6} 字  {text[:40].replace(chr(10), ' ')}…")
        return 0

    meta = {}
    if args.local_only or (args.budget > 0 and args.budget < len(variants)):
        model = LS.load_model()
        ranked = [(LS.score(text, model), name, text) for name, text in variants]
        ranked.sort(key=lambda x: x[0])
        limit = args.budget if args.budget > 0 else len(variants)
        print("-" * 72)
        if args.local_only:
            print(f"本地-only：{len(variants)} 个候选排序（不调用朱雀）")
        else:
            print(f"本地预筛：API 预算 {limit}，从 {len(variants)} 个候选中先送前 {limit} 个")
        for i, (s, name, _) in enumerate(ranked, 1):
            mark = "送检" if i <= limit else "暂存"
            print(f"  {i:>2}. {mark} {name:<22} 本地风险 {s:.4f}")
        print("本地分数只排顺序，不替代朱雀；暂存稿不得交付。")
        print("-" * 72)
        meta = {
            "budget": limit,
            "local_order": [{"name": n, "local_risk": round(s, 4)}
                            for s, n, _ in ranked],
            "skipped": [n for s, n, _ in ranked[limit:]],
        }
        if args.local_only:
            return 0
        variants = [(name, text) for s, name, text in ranked[:limit]]

    key, src = Z.load_key()
    if not key:
        print("未配置朱雀密钥：python scripts/zhuque.py --setup")
        return 2

    screen(variants, key, rep=args.rep, out_path=args.out, meta=meta)
    return 0


if __name__ == "__main__":
    sys.exit(main())
