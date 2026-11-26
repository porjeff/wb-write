# -*- coding: utf-8 -*-
"""朱雀增量归因：接口不给你分段时，自己切。

背景
----
朱雀对 300 字以上的稿件，`segment_labels` 常常只返回一整段，
拿不到"哪一段有问题"的定位。盲目重写只会越改越差（F1–F6 全挂就是这么来的）。

做法
----
1. scan：从第 1 段起逐段累加检测，画出 risk/conf 曲线，标出跳变点。
   分数突然抬高的那几段，就是嫌疑段。
2. probe：以某段之前的内容为底板，单独插入一段，做单变量归因。
   口诀是"单独加都过、一起加就挂"——那说明是交互效应，不是单段毒性。
3. 定位之后才改，改完只复测整篇。

实测依据（2026-11-13）
--------------------
L1（914 字，100%）→ 归因定位到段 9/10 交互 → 改段 9 措辞 → 43% → 改段 11 → **0%**
L4（887 字，100%）→ 归因显示 508 字仍 0%、550 字即挂 → 确认是 conf 余额耗尽，
                      改法与段落无关，需动叙述形态 → 最终 0%

用法
----
    python scripts/attribute.py 稿子.md              # 归因扫描
    python scripts/attribute.py 稿子.md --step 1     # 逐段（更细，调用更多）
    python scripts/attribute.py 稿子.md --probe 9    # 测第 9 段是不是触发段
    python scripts/attribute.py 稿子.md --from 8 --probe 9,10
"""
import sys, os, json, time, argparse

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import lab as L

TAG = {"pass": "✅", "pass_long": "✅", "edge": "⚠", "fail": "❌"}


def load_paras(path):
    return [p.strip() for p in open(path, encoding="utf-8").read().split("\n") if p.strip()]


def detect_retry(text, key, tries=3, wait=4.0):
    """配额耗尽时不要死循环，直接报出来。"""
    for i in range(tries):
        r = L.detect(text, key, rep=1, use_cache=True)
        if "error" not in r:
            return r
        err = str(r.get("error", ""))
        if "quota" in err.lower():
            return {"error": "配额用尽（insufficient_remaining_quota）"}
        if i < tries - 1:
            time.sleep(wait)
    return {"error": err}


def line(name, r, prev=None, width=34):
    v = L.verdict(r["risk"], r["conf"], r["chars"])
    jump = ""
    if prev:
        if r["risk"] - prev["risk"] >= 0.2 or r["conf"] - prev["conf"] >= 0.15:
            jump = "  <<< 跳变"
        elif prev["risk"] - r["risk"] >= 0.2 or prev["conf"] - r["conf"] >= 0.15:
            jump = "  <<< 下降"
    print(f"{TAG[v]} {name:<{width}} {r['chars']:>5}字 风险{r['risk']*100:>5.0f}% "
          f"conf{r['conf']*100:>5.1f}%  {v}{jump}")
    return v


def cmd_scan(paras, key, step):
    total = len(paras)
    print(f"共 {total} 段，步长 {step}。逐段累加，看分数在哪一步抬起来。\n")
    prev, rows = None, []
    for n in range(step, total + 1, step):
        text = "\n\n".join(paras[:n])
        r = detect_retry(text, key)
        if "error" in r:
            print(f"  第 {n} 段：{r['error']}")
            break
        added = paras[n - step][:26].replace("\n", " ")
        line(f"{n:>2}段 +{added}", r, prev)
        rows.append({"n": n, "chars": r["chars"], "risk": r["risk"],
                     "conf": r["conf"], "added": paras[n - step]})
        prev = r
    if not rows:
        return 1

    jumps = []
    for i in range(1, len(rows)):
        a, b = rows[i - 1], rows[i]
        if b["risk"] - a["risk"] >= 0.2 or b["conf"] - a["conf"] >= 0.15:
            jumps.append((a["n"], b["n"], b["added"]))
    print()
    if jumps:
        print("嫌疑段（分数在此抬高）：")
        for a, b, seg in jumps:
            print(f"  段 {a + 1}–{b}：{seg[:60]}")
        print("\n下一步：python scripts/attribute.py <稿子> --from "
              f"{jumps[0][0]} --probe {jumps[0][0] + 1},{jumps[0][1] + 1}")
    else:
        last = rows[-1]
        if last["conf"] >= 0.45:
            print("没有单点跳变，但结尾 conf 已高于 45%。")
            print("→ 说明整篇的 conf 余额从开头就偏高，改某一段救不了。")
            print("→ 请查叙述形态：是\"我在按步骤执行一件事\"，还是\"别人在做事、我在看\"。")
            print("  见 references/longform-recipe.md")
        else:
            print("没有明显跳变点，逐段修改的收益有限。")
    return 0


# ---------------- 交互毒段搜索 ----------------

EVAL_HINT = ["这说明", "其实", "本质上", "说白了", "反而", "挺", "很", "特别", "算是", "感觉"]
NUM_RE = __import__("re").compile(r"[一二三四五六七八九十百千]+(条|个|次|天|年|点|块|斤)|"
                                  r"[0-9]+(条|个|次|天|年|点|块|斤|元|%|％)")


def para_suspicion(p):
    """候选段打分（纯本地）。用来挑"值得花配额测"的段。"""
    s = 0.0
    s += 1.5 * sum(1 for w in EVAL_HINT if w in p)      # 评价性/议论性用语
    s += 1.2 * len(NUM_RE.findall(p))                   # 精确数字
    if "“" in p or "”" in p:
        s += 1.0                                        # 全角引号（转述对白）
    if len(p) > 90:
        s += 0.8
    if "。" in p and len([x for x in p.split("。") if x.strip()]) >= 3:
        s += 0.6                                        # 段内句子多，信息密
    return round(s, 2)


def auto_candidates(paras, n):
    scored = [(para_suspicion(p), i + 1, p) for i, p in enumerate(paras)]
    scored.sort(key=lambda x: -x[0])
    return [i for _, i, _ in scored[:n]], scored


def cmd_pairs(paras, key, base_n, cands, budget, export=None):
    """找出"单独插进去都无害、一起插就跳分"的段组合。

    这是 L1 案例的教训：段 9 单独加 0%、段 10 单独加 0%，两段一起 100%。
    这种交互效应靠逐段归因是看不出来的，只能两两试。
    """
    import itertools

    cands = [c for c in cands if 1 <= c <= len(paras)]
    if len(cands) < 2:
        print("至少需要 2 个候选段。")
        return 1

    need = 1 + len(cands) + len(list(itertools.combinations(cands, 2)))
    print(f"候选段 {cands}（{len(cands)} 个）")
    print(f"底板：前 {base_n} 段")
    print(f"预计调用 {need} 次，预算 {budget} 次。")
    if need > budget:
        print(f"⚠ 预算不足：两两组合会被截断，只测前 {budget - 1 - len(cands)} 组。")
        print("  建议先跑 --scan 缩小嫌疑段范围，或调大 --budget。")
    print()

    base = "\n\n".join(paras[:base_n]) if base_n else ""
    rb = detect_retry(base, key) if base else {"risk": 0.0, "conf": 0.0, "chars": 0}
    if "error" in rb:
        print("底板检测失败：", rb["error"])
        return 1
    used = 1 if base else 0
    if rb["chars"] < 150:
        print(f"⚠ 底板只有 {rb['chars']} 字。150 字以下的检测不可信（实测 100 字以下一律判挂），")
        print("  这个底板不能当基线。把 --from 调大，或改用 --auto-pairs 让归因自己定底板。\n")
    print(f"底板  {rb['chars']:>4}字 风险{rb['risk']*100:>4.0f}% conf{rb['conf']*100:>5.1f}%")
    print("-" * 62)

    # 1) 单段
    single = {}
    for t in cands:
        if used >= budget:
            print(f"  段{t}：预算用尽，跳过")
            continue
        r = detect_retry(base + "\n\n" + paras[t - 1], key)
        used += 1
        if "error" in r:
            print(f"  段{t}：{r['error']}")
            continue
        single[t] = r
        dr = (r["risk"] - rb["risk"]) * 100
        dc = (r["conf"] - rb["conf"]) * 100
        harmless = r["risk"] < 0.2 and dc < 15
        print(f"  段{t:<3} 单加 {r['chars']:>4}字 风险{r['risk']*100:>4.0f}% "
              f"conf{r['conf']*100:>5.1f}%  Δ{dr:+5.0f}/{dc:+5.1f}  "
              f"{'无害' if harmless else '本身就有毒'}")

    # 2) 两两组合
    print("-" * 62)
    hits = []
    for a, b in itertools.combinations(cands, 2):
        if used >= budget:
            print(f"  段{a}+{b}：预算用尽，跳过")
            break
        ra, rb2 = single.get(a), single.get(b)
        if not ra or not rb2:
            continue
        harmless_a = ra["risk"] < 0.2 and (ra["conf"] - rb["conf"]) < 0.15
        harmless_b = rb2["risk"] < 0.2 and (rb2["conf"] - rb["conf"]) < 0.15
        if not (harmless_a and harmless_b):
            continue                     # 单段已有毒，不需要测组合
        r = detect_retry(base + "\n\n" + paras[a - 1] + "\n\n" + paras[b - 1], key)
        used += 1
        if "error" in r:
            print(f"  段{a}+{b}：{r['error']}")
            continue
        dc = (r["conf"] - rb["conf"]) * 100
        fired = r["risk"] >= 0.2 or dc >= 15
        print(f"  段{a}+{b:<3} 组合 {r['chars']:>4}字 风险{r['risk']*100:>4.0f}% "
              f"conf{r['conf']*100:>5.1f}%  Δconf{dc:+5.1f}  "
              f"{'❌ 交互触发' if fired else '✅ 仍无害'}")
        if fired:
            hits.append({"a": a, "b": b, "risk": r["risk"], "conf": r["conf"],
                         "chars": r["chars"]})

    print("=" * 62)
    print(f"实际调用 {used} 次")
    if hits:
        print(f"\n发现 {len(hits)} 组交互效应（单独都无害，一起就跳分）：")
        for h in hits:
            print(f"  段{h['a']} + 段{h['b']} → 风险{h['risk']*100:.0f}% conf{h['conf']*100:.0f}%")
        a, b = hits[0]["a"], hits[0]["b"]
        print("\n怎么改（三选一，按代价从低到高）：")
        print(f"  1. 删掉段{a} 或段{b} 中信息较少的那一段")
        print(f"  2. 改写其中一段的措辞：把评价性/精确数字/转述对白换成动作或状态白描")
        print(f"     python scripts/evolve.py 稿子.md --apply 补丁.json   # 补丁里只给 {{para:{a}, text:\"...\"}}")
        print("  3. 把两段合并成一段，让信息在一次叙述里说完")
        print("\n注意：交互效应不能靠\"删任一段都行\"来验证——必须删完复测整篇。")
    else:
        print("\n没有发现交互效应。")
        if single and all(s["risk"] < 0.2 for s in single.values()):
            print("→ 单段都无害、组合也无害，说明毒不在这些段。")
            print("→ 转叙述形态检查：python scripts/evolve.py 稿子.md --form")
        else:
            print("→ 某些段单加就有毒，直接改那些段，不用测组合。")

    if export and (hits or single):
        payload = {
            "base_n": base_n, "candidates": cands,
            "base": {"risk": rb["risk"], "conf": rb["conf"], "chars": rb["chars"]},
            "single": {str(k): {"risk": v["risk"], "conf": v["conf"], "chars": v["chars"]}
                       for k, v in single.items()},
            "interactions": hits,
        }
        with open(export, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"\n结果已写入 {export}")
        if hits:
            L.log_case({"kind": "interaction", "operator": "interaction_probe",
                        "before": payload["base"],
                        "after": {"risk": hits[0]["risk"], "conf": hits[0]["conf"]},
                        "accepted": False,
                        "note": f"段{hits[0]['a']}+{hits[0]['b']} 交互触发"})
    return 0


def cmd_auto_pairs(paras, key, n_cand, budget, step, export=None):
    """自动交互搜索：先 scan 找跳变窗口，再在窗口里做两两组合。

    为什么不用文本启发式挑候选
    ------------------------
    实测（L1，25 段，真实毒段是 9 和 10）：按"评价性用语 + 精确数字 + 全角引号"
    打分选出的是 22/25/11，完全没命中。所以启发式只能当兜底猜测，
    定位必须靠 scan（L1 靠 scan 才在 518 字处找到跳变）。
    """
    total = len(paras)
    print(f"第一步：增量归因（步长 {step}，预计 {total // step} 次调用）")
    print("=" * 62)
    rows = []
    prev = None
    for n in range(step, total + 1, step):
        r = detect_retry("\n\n".join(paras[:n]), key)
        if "error" in r:
            print(f"  第 {n} 段：{r['error']}")
            break
        jump = ""
        if prev and (r["risk"] - prev["risk"] >= 0.2 or r["conf"] - prev["conf"] >= 0.15):
            jump = "  <<< 跳变"
        print(f"  {n:>2}段 {r['chars']:>4}字 风险{r['risk']*100:>4.0f}% "
              f"conf{r['conf']*100:>5.1f}%{jump}")
        rows.append((n, r))
        prev = r

    if not rows:
        print("归因失败，无法继续。")
        return 1

    # 找第一个"低风险"的位置作为底板；跳变窗口作为候选
    base_n = None
    cands = []
    for i, (n, r) in enumerate(rows):
        if r["risk"] < 0.2 and r["conf"] < 0.25:
            base_n = n
        if i > 0 and (r["risk"] - rows[i - 1][1]["risk"] >= 0.2
                      or r["conf"] - rows[i - 1][1]["conf"] >= 0.15):
            prev_n = rows[i - 1][0]
            lo = max(1, prev_n)
            hi = min(total, n + 1)
            cands = list(range(lo + 1, hi + 1))[:n_cand]
            if base_n is None:
                base_n = lo
            break

    if not cands:
        last = rows[-1][1]
        print("\n没有单点跳变。")
        if last["conf"] >= 0.45:
            print("→ 结尾 conf 已高于 45%，改某一段救不了，是叙述形态问题：")
            print("  python scripts/evolve.py 稿子.md --form")
        else:
            print(f"→ 逐段改的收益有限。若仍要试交互，用 --pairs 显式指定段号，")
            print(f"  或用启发式兜底：--guess-pairs {n_cand}")
        return 0

    base_n = base_n or max(1, min(cands) - 1)
    print(f"\n底板定在前 {base_n} 段，候选段 {cands}")
    print("=" * 62)
    return cmd_pairs(paras, key, base_n, cands, budget, export)


def cmd_probe(paras, key, base_n, targets):
    base = "\n\n".join(paras[:base_n])
    print(f"底板：前 {base_n} 段\n")
    rb = detect_retry(base, key)
    if "error" in rb:
        print("底板检测失败：", rb["error"])
        return 1
    line("底板", rb)
    print()
    results = {}
    for t in targets:
        if not (1 <= t <= len(paras)):
            continue
        text = base + "\n\n" + paras[t - 1]
        r = detect_retry(text, key)
        if "error" in r:
            print(f"  段{t}：{r['error']}")
            continue
        line(f"底板 + 段{t}", r, rb)
        results[t] = r
    both = base + "\n\n" + "\n\n".join(paras[t - 1] for t in targets if 1 <= t <= len(paras))
    if len(targets) > 1:
        r = detect_retry(both, key)
        if "error" not in r:
            print()
            line(f"底板 + 段{','.join(map(str, targets))} 一起", r, rb)

    if results:
        alone_ok = [r["risk"] < 0.2 for r in results.values()]
        print()
        if all(alone_ok) and len(results) > 1:
            print("单独加都过 → 若一起加挂，就是交互效应：删掉其中一段、或改写其中一段的措辞。")
        elif not any(alone_ok):
            print("单独加就挂 → 底板本身已在临界，问题不在这一段。看 conf 余额，转 longform-recipe.md。")
    return 0


def main():
    ap = argparse.ArgumentParser(description="朱雀增量归因")
    ap.add_argument("path")
    ap.add_argument("--step", type=int, default=2, help="累加步长，1 最细但调用最多")
    ap.add_argument("--probe", help="要单变量测试的段号，逗号分隔")
    ap.add_argument("--from", dest="base_n", type=int, default=0, help="底板段数（probe/pairs 用）")
    ap.add_argument("--pairs", help="交互毒段搜索：候选段号，逗号分隔")
    ap.add_argument("--auto-pairs", type=int, metavar="N",
                    help="自动交互搜索：先归因定位跳变窗口，再取 N 个候选段做两两组合")
    ap.add_argument("--guess-pairs", type=int, metavar="N",
                    help="用本地启发式挑 N 个候选段（不可靠，仅归因失败时兜底）")
    ap.add_argument("--budget", type=int, default=24, help="最大调用次数，超过就截断组合")
    ap.add_argument("--export", metavar="OUT.json", help="把归因结果写成 json")
    args = ap.parse_args()

    if not os.path.exists(args.path):
        print("文件不存在：", args.path)
        return 2
    paras = load_paras(args.path)
    if not paras:
        print("文件为空")
        return 2

    key, _ = L.Z.load_key()
    if not key:
        print("未配置朱雀密钥：python scripts/zhuque.py --setup")
        return 2

    if args.auto_pairs:
        return cmd_auto_pairs(paras, key, args.auto_pairs, args.budget, args.step, args.export)

    if args.guess_pairs:
        cands, scored = auto_candidates(paras, args.guess_pairs)
        print("本地启发式候选（实测不可靠：L1 的真实毒段是 9/10，它选出 22/25/11）")
        for s, i, p in scored[:args.guess_pairs]:
            print(f"  {s:>5.1f}  段{i:<3} {p[:44]}")
        print("\n建议改用 --auto-pairs，它靠归因定位而不是靠词表打分。\n")
        base = args.base_n or max(1, min(cands) - 1)
        return cmd_pairs(paras, key, base, sorted(cands), args.budget, args.export)

    if args.pairs:
        cands = [int(x) for x in args.pairs.replace("，", ",").split(",") if x.strip()]
        base = args.base_n or max(1, min(cands) - 1)
        return cmd_pairs(paras, key, base, cands, args.budget, args.export)

    if args.probe:
        targets = [int(x) for x in args.probe.replace("，", ",").split(",") if x.strip()]
        return cmd_probe(paras, key, args.base_n or max(1, min(targets) - 1), targets)
    return cmd_scan(paras, key, args.step)


if __name__ == "__main__":
    sys.exit(main())
