# -*- coding: utf-8 -*-
"""stability —— 交付前的余量质检（微扰测试）。

为什么必须做
-----------
after.md（1035 字，0%/47.2%）被当成"通过"交付过。实测：开头或结尾**加一句话**
就掉到 0%/26%。它能过，是刚好站在线的正确一侧，没有余量。

所以"0% 风险"不等于"可以交付"。要测余量：对稿子做几种不该改变语义的微扰，
看判定会不会翻。翻得越少，余量越足。

六种微扰
--------
1. 换数字     —— 把稿子里的数字换个值（不该影响）
2. 删一句     —— 删掉中间一句简短句（不该影响）
3. 调换两段   —— 相邻两段互换（不该影响）
4. 开头加一句 —— 加一句中性交代（最容易翻的一个）
5. 结尾加一句 —— 加一句中性交代
6. 结尾加议论 —— **阳性对照**，故意加抽象议论，应当翻；不翻说明检测没生效

读法
----
翻转 0–1 项 → 余量充足，可交付
翻转 2–3 项 → 贴线，交付时如实说明
翻转 ≥4 项 → 极脆，建议继续改或重新采样

断点续跑
--------
每项结果按 (微扰名 + 文本哈希) 存进 tests/stability/<稿名>.json。
配额耗尽后再跑一次同一命令，已完成的项会跳过，只补没做的。

用法
----
    python scripts/stability.py 稿子.md
    python scripts/stability.py 稿子.md --key 我的稿      # 指定存档名
    python scripts/stability.py 稿子.md --show           # 只看已有结果
"""
import sys, os, re, json, time, hashlib, argparse

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
STORE = os.path.join(SKILL, "tests", "stability")
sys.path.insert(0, HERE)
import lab as L

NUM_RE = re.compile(r"[0-9]+|[一二三四五六七八九十百千两]+(?=[个次条天年点块斤元岁层楼])")


def h(t):
    return hashlib.sha1(t.strip().encode("utf-8")).hexdigest()[:12]


def paragraphs(t):
    return [p.strip() for p in t.split("\n") if p.strip()]


CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
          "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12, "二十": 20, "三十": 30,
          "三十六": 36, "四十": 40, "五十": 50, "一百": 100, "八十": 80, "九十": 90}
UNIT = "个次条天年点块斤元岁层楼"


def _bump(num):
    """把数字改动一点。支持阿拉伯数字和常用中文数字，改不动就返回 None。"""
    if num.isdigit():
        v = int(num)
        return str(v + 2 if v > 3 else v + 1)
    if num in CN_NUM:
        v = CN_NUM[num]
        v2 = v + 2 if v > 3 else v + 1
        return str(v2)                       # 换成阿拉伯数字，形态也变了
    return None


def build_perturbations(text):
    paras = paragraphs(text)
    out = {"基准": text}

    # 换数字：找出所有可替换的位置，取第一个改得动的
    for m in NUM_RE.finditer(text):
        new = _bump(m.group(0))
        if new:
            cand = text[:m.start()] + new + text[m.end():]
            if cand != text:
                out["换数字"] = cand
                break

    mids = [p for p in paras[1:-1] if 8 <= len(p) <= 40]
    if mids:
        cand = text.replace(mids[len(mids) // 2] + "\n\n", "", 1)
        if cand != text:
            out["删一句"] = cand

    if len(paras) >= 4:
        swapped = paras[:]
        swapped[1], swapped[2] = swapped[2], swapped[1]
        out["调换两段"] = "\n\n".join(swapped)

    out["开头加一句"] = "这事我后来还想过一回。\n\n" + text
    out["结尾加一句"] = text.rstrip() + "\n\n后来我又问过一次，他说记不清了。"
    out["结尾加议论"] = text.rstrip() + "\n\n现在的人情往来说到底，其实是一种资源的再分配。"
    return out


def detect_retry(text, key, tries=2, wait=5.0):
    for i in range(tries):
        r = L.detect(text, key, rep=1, use_cache=True)
        if "error" not in r:
            return r
        err = str(r.get("error", ""))
        if "quota" in err.lower() or "402" in err:
            return {"error": "quota"}
        if i < tries - 1:
            time.sleep(wait)
    return {"error": err}


def main():
    ap = argparse.ArgumentParser(description="交付前余量质检")
    ap.add_argument("path")
    ap.add_argument("--key", help="存档名，默认取文件名")
    ap.add_argument("--show", action="store_true", help="只显示已有结果，不调用接口")
    args = ap.parse_args()

    if not os.path.exists(args.path):
        print("文件不存在：", args.path)
        return 2
    text = open(args.path, encoding="utf-8").read()
    name = args.key or os.path.splitext(os.path.basename(args.path))[0]
    os.makedirs(STORE, exist_ok=True)
    store_path = os.path.join(STORE, name + ".json")
    store = {}
    if os.path.exists(store_path):
        try:
            store = json.load(open(store_path, encoding="utf-8"))
        except Exception:
            store = {}

    cases = build_perturbations(text)
    base = store.get("基准")
    if args.show:
        if not base:
            print("还没有结果，先跑一次完整的。")
            return 1
        print_result(name, text, cases, store, base)
        return 0

    key, _ = L.Z.load_key()
    if not key:
        print("未配置朱雀密钥：python scripts/zhuque.py --setup")
        return 2

    quota_dead = False
    for label, t in cases.items():
        ent = store.get(label)
        if ent and ent.get("hash") == h(t):
            print(f"  跳过 {label}（已有结果，缓存）")
            continue
        if quota_dead:
            break
        r = detect_retry(t, key)
        if "error" in r:
            if r["error"] == "quota":
                print(f"  {label}：配额用尽，已完成的项已保存，稍后用同一命令续跑。")
                quota_dead = True
            else:
                print(f"  {label}：失败 {r['error']}")
            continue
        store[label] = {"hash": h(t), "risk": r["risk"], "conf": r["conf"],
                        "chars": r["chars"], "at": time.strftime("%Y-%m-%d %H:%M")}
        json.dump(store, open(store_path, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        print(f"  {label:<10} {r['chars']:>5}字 风险{r['risk']*100:>4.0f}% "
              f"conf{r['conf']*100:>5.1f}%")

    base = store.get("基准")
    if not base:
        print("\n基准还没测出来，无法出报告。")
        return 1
    print_result(name, text, cases, store, base)
    json.dump(store, open(store_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return 0


def print_result(name, text, cases, store, base):
    print("\n" + "=" * 66)
    print(f"余量质检：{name}   基准 {base['chars']}字 风险{base['risk']*100:.0f}% "
          f"conf{base['conf']*100:.1f}%")
    print("=" * 66)
    v0 = L.verdict(base["risk"], base["conf"], base["chars"])
    flipped, done = [], 0
    for label in cases:
        if label == "基准":
            continue
        e = store.get(label)
        if not e:
            print(f"  ? {label:<10} （未测）")
            continue
        done += 1
        v = L.verdict(e["risk"], e["conf"], e["chars"])
        dr = (e["risk"] - base["risk"]) * 100
        dc = (e["conf"] - base["conf"]) * 100
        turned = (v != v0) or e["risk"] >= 0.2
        flag = "❌ 翻转" if turned else "✅ 未翻"
        if turned:
            flipped.append(label)
        print(f"  {flag} {label:<10} 风险{e['risk']*100:>4.0f}% conf{e['conf']*100:>5.1f}% "
              f"Δ{dr:>+5.0f}/{dc:>+5.1f}")

    print("-" * 66)
    total = len(cases) - 1
    if done < total:
        print(f"未测完：已完成 {done}/{total} 项，还差 {total - done} 项。")
        print("→ 现在不下结论。用同一命令续跑，补齐后再判。")
        if flipped:
            print(f"  已知翻转项：{'、'.join(flipped)}")
        return
    if not flipped:
        print("结论：全部微扰未翻 → 余量充足，可以交付。")
    elif len(flipped) <= 1:
        print(f"结论：只有「{'、'.join(flipped)}」翻 → 余量偏窄但可用，交付时说明是边界稿。")
    elif len(flipped) <= 3:
        print(f"结论：翻 {len(flipped)} 项（{'、'.join(flipped)}）→ 贴线。别报\"稳定通过\"。")
    else:
        print(f"结论：翻 {len(flipped)} 项 → 极脆。这份稿子的 0% 是踩线踩出来的，建议继续改或换版。")

    if "结尾加议论" in flipped:
        print("  （阳性对照已翻，说明这次检测是有效的，不是接口异常。）")
    elif "结尾加议论" in store:
        print("  ⚠ 阳性对照没翻：连加抽象议论都不掉分，先确认接口是否正常。")


if __name__ == "__main__":
    sys.exit(main())
