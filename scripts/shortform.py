# -*- coding: utf-8 -*-
"""shortform —— 短文配方自检与采样计划（纯本地，不消耗朱雀额度）。

定位（必读）
-----------
这个脚本**不预测通过率**。实测 32 篇带标注短文（tests/shortform/labeled.jsonl），
尝试用词表预测判定，结论是做不到：
  - 只用 V/K 批失败样本归纳出的"通用赠予套话"词表，召回仅 4/7，
    对 N/M 批的失败（N4 补锅、M2 灌煤气）完全失灵；
  - 把 N/M 的词也补进词表能到 94%，但那是信息泄漏，不是泛化；
  - 特征更接近的对照（e46）里，两篇句均、引语数、虚词密度几乎相同，判定一个 0% 一个 100%。

所以它能做的是两件事：
  1. check —— 检查六成分是否齐全。缺成分是**结构性缺陷**，能改；齐了也可能挂，那是运气。
  2. plan  —— 给定单篇经验通过率 p，算要写几版才能把成功率抬到目标值。

真正提高通过率的手段只有一个：多写几版，用 screen.py 比选。

用法
----
    python scripts/shortform.py check 短文.txt
    python scripts/shortform.py plan --p 0.67 --target 0.95
"""
import sys, os, re, argparse, math

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
LABELED = os.path.join(SKILL, "tests", "shortform", "labeled.jsonl")

# ---- 六成分（来自 32 篇实测样本的结构归纳，全部是"有没有"级别的判断）----
COMPONENTS = [
    ("时间锚", r"(昨天|前天|上周|上上?周|上个月|月初|月底|早上|上午|下午|晚上|去年|前年|今天)",
     "开头给一个具体时间。缺了不影响判定，但会让整段像概括而非回忆。"),
    ("熟人关系", r"(认识我[爸妈哥姐弟妹叔姨舅姑奶爷]|是我[^，。]{0,6}的(邻居|同事|同学|朋友|老)|跟我[^，。]{0,6}是老|我[^，。]{0,4}(介绍|认识)的?)",
     "把摊主/师傅/店员和一个具体亲属绑起来。这是间接引路人，没有它就没有\"推让\"的正当性。"),
    ("对方主动多给", r"(非要多|非要多给|多给|多送|多配|多磨|多钉|多补|多灌|多换|多收|多帮|多上|多加)",
     "对方主动多给（多磨一层/多配一把/多收个边）。不是我要的，是他硬给。"),
    ("推让一轮", r"(我说不用|我说不用了|我说不要)",
     "\"我说不用\"必须出现。这是全套结构里唯一一个反向动作。"),
    ("路上小不适", r"(回家路上|路上|楼道|电梯|公交|地铁|小区门口|路口|街口)",
     "回家路上有个具体的小不适（有点沉/有点痒/洒了/蹭了油）。必须是不影响结果的小麻烦。"),
    ("陌生目光", r"(一直看我|看了我一眼|盯着我|看我[手脖脚腿腰兜])",
     "一个陌生人看了一眼。这一笔不推进任何信息，是\"被别人看见\"的证据。"),
    ("到家复述", r"(到家[^，。]{0,6}问我|问我怎么|问我[^，。]{0,4}了没)",
     "到家向第三人复述。必须是三重问答：他问我怎么去了这么久 → 我说人家多给了 → 他问哪家 → 我说就XX那家 → 他说哦是他啊。"),
    ("不了了之", r"(然后就没了|就没下文|后来没|再没提)",
     "\"然后就没了\"。承重墙之一：事件必须没有结论。"),
    ("现状残留", r"(现在还|到现在还|还在|还没|到现在没)",
     "承重墙之二：结尾留一个物件或痕迹的现状。缺这一句实测直接判挂（e35：100%）。"),
]

# 通用价值理由 vs 物件状态理由。仅作提示，**不作判据**（见文件头说明）。
VAGUE_REASON = ["用得着", "备用", "不亏", "不差", "划算", "方便", "好找", "以后", "早晚",
                "预防", "用得上", "费气", "要漏"]
STATE_REASON = ["断", "松", "漏", "堵", "响", "危险", "不对称", "磨手", "费电", "钝",
                "薄", "短了", "紧", "滑", "开胶", "掉漆", "歪",
                "不要钱", "不值钱", "免费", "顺手"]

CORE = ("到家复述", "不了了之", "现状残留")


def check(text):
    t = text.strip()
    got, miss = [], []
    for name, pat, why in COMPONENTS:
        if re.search(pat, t):
            got.append(name)
        else:
            miss.append((name, why))

    m = re.search(r"(?:他说|她说)([^。！？]{2,22})", t)
    reason = m.group(1).strip() if m else ""
    vague = [w for w in VAGUE_REASON if w in reason]
    state = [w for w in STATE_REASON if w in reason]

    print(f"字数 {len(t)}   成分 {len(got)}/{len(COMPONENTS)}")
    print("=" * 66)
    for name, _, _ in COMPONENTS:
        ok = name in got
        mark = "✓" if ok else "✗"
        tag = "  ← 承重墙" if name in CORE and not ok else ""
        print(f" {mark} {name}{tag}")

    if miss:
        print("\n缺的成分，逐条补：")
        for name, why in miss:
            print(f"\n【{name}】{why}")
    else:
        print("\n成分齐全。")
        print("注意：齐全 ≠ 能过。实测 32 篇里成分齐全的稿子仍有挂的（V3/V5/V8/K2/N4/M2）。")

    print("\n推让理由：", repr(reason) if reason else "（没找到\"他说…\"\"她说…\"）")
    if reason:
        if vague:
            print(f"  含通用价值词 {vague} → 这类理由在 6/7 篇失败样本里出现（V3/V5/V8/K2/N4/M2）。")
            print("  但 M6「配配吧以后好找」含同类词却过了（conf 28.4%，边缘）。")
            print("  → 不是判据。要改就改成绑定这件东西当下的状态：")
            print("      × 留着备用      ✓ 他说这根快断了")
            print("      × 家里用得着     ✓ 他说这双底太薄")
        elif state:
            print(f"  含物件状态词 {state} → 方向对（把理由绑在这件东西本身）。")
        else:
            print("  既非通用价值也非物件状态，自己判断是否具体到这个物件。")

    core_miss = [n for n in CORE if n in [x[0] for x in miss]]
    return core_miss


def plan(p, target, tried=0):
    p = max(0.01, min(0.99, p))
    print(f"单篇经验通过率 p={p:.2f}（来自 46 篇实测：五批 31/46）")
    print(f"目标 {target*100:.0f}%   已试 {tried} 版\n")
    print(f"{'总版数':>6}{'至少一版通过':>14}")
    print("-" * 22)
    need = None
    for n in range(1, 13):
        q = 1 - (1 - p) ** n
        flag = ""
        if need is None and q >= target:
            need = n
            flag = "  ← 到此为止"
        print(f"{n:>6}{q*100:>13.1f}%{flag}")
    if tried:
        print(f"\n已试 {tried} 版都挂，剩余版数按条件概率算：")
        for n in range(1, 7):
            print(f"  再写 {n} 版：{100*(1-(1-p)**n):.0f}%")
    print("\n提醒：p 是边际值。同一题材连写五版会互相抄袭，实际独立度低于名义值。")
    print("换题材、换人物关系、换物件，比在同一篇上打磨更有效。")


def main():
    ap = argparse.ArgumentParser(description="短文配方自检（不预测分数）")
    sub = ap.add_subparsers(dest="cmd")

    c = sub.add_parser("check", help="检查六成分")
    c.add_argument("target", help="文件路径或直接给文本")

    pl = sub.add_parser("plan", help="算需要写几版")
    pl.add_argument("--p", type=float, default=0.67)
    pl.add_argument("--target", type=float, default=0.95)
    pl.add_argument("--tried", type=int, default=0)

    a = sub.add_parser("stats", help="标注集概况")

    args = ap.parse_args()

    if args.cmd == "check":
        t = open(args.target, encoding="utf-8").read() if os.path.exists(args.target) else args.target
        core_miss = check(t)
        if core_miss:
            print(f"\n⚠ 缺承重墙成分：{'、'.join(core_miss)}。这两项缺失在实测里是直接判挂的。")
            return 1
        return 0

    if args.cmd == "plan":
        plan(args.p, args.target, args.tried)
        return 0

    if args.cmd == "stats":
        if not os.path.exists(LABELED):
            print("标注集不存在，先跑 tests/exp/e78_labeled.py")
            return 1
        import json
        from collections import Counter
        rows = [json.loads(l) for l in open(LABELED, encoding="utf-8") if l.strip()]
        c = Counter(r["tag"] for r in rows)
        print(f"标注集：{len(rows)} 篇（真实朱雀判定）")
        print(f"  稳过 {c['pass']}  边缘 {c['edge']}  挂 {c['fail']}")
        print(f"  字数 {min(r['chars'] for r in rows)}–{max(r['chars'] for r in rows)}")
        print(f"  通过率 {(c['pass']+c['edge'])/len(rows)*100:.0f}%")
        print("\n失败样本：")
        for r in rows:
            if r["tag"] == "fail":
                print(f"  {r['name']:<12} {r['chars']}字  风险{r['risk']*100:.0f}% conf{r['conf']*100:.0f}%")
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
