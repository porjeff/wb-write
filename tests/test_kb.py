# -*- coding: utf-8 -*-
"""kb.py 的行为锁定测试。

锁的是四件事，每一件都对应一次真实踩坑：
  1. 计数按稿子（doc）不按送检次数 —— 否则云签到一篇会被算成 7 篇
  2. accepted 以 risk 为准 —— 否则"采纳算子"会被算成"过检测"
  3. 时间衰减 —— 否则三个月前的老结论永远 A 级
  4. 等级口径 —— 3 篇 A / 1 篇 A(单样本) / 0 篇 C
"""
import os
import sys
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import kb  # noqa: E402

PASS, FAIL = [], []


def ok(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print(("  OK   " if cond else "  FAIL ") + name + (("  | " + extra) if extra and not cond else ""))


CFG = {
    "pass_risk": 0.20, "half_life_days": 90, "min_n_eff_for_A": 0.75,
    "min_n_strong": 3,
    "genres": ["narrative", "explainer", "tutorial", "opinion", "report", "marketing"],
}


def mk(doc, risk, days_ago=1, genre="narrative", before=None, acc_raw=True, op="x"):
    dt = datetime.now() - timedelta(days=days_ago)
    rec = {
        "id": doc + "-" + str(risk), "doc": doc, "ts": dt.strftime("%Y-%m-%dT%H:%M"),
        "genre": genre, "operator": op, "chars": 1000,
        "before": before, "after": {"risk": risk}, "accepted": acc_raw,
    }
    return kb.normalize(rec, 0, CFG["pass_risk"])


print("=" * 56)
print("kb.py 测试")
print("=" * 56)

# 1. 同一篇稿子送检五次 = 1 篇，不是 5 篇
print("\n[1] 稿子去重")
rows = [mk("doc-a", 1.0), mk("doc-a", 0.62), mk("doc-a", 0.43), mk("doc-a", 0.18), mk("doc-a", 0.18)]
g = kb.group_by(rows, lambda r: r["genre"], CFG, datetime.now())
d = g["narrative"]
ok("5 次送检 → 1 篇稿子", d["n_docs"] == 1, "实际 %d" % d["n_docs"])
ok("送检次数仍是 5", d["n"] == 5, "实际 %d" % d["n"])
ok("该稿子算通过（有一次 <20%）", d["doc_pass"] == 1)
gr, why = kb.grade_of(d, CFG)
ok("1 篇不能评 A 级满档", gr.startswith("A("), "实际 %s" % gr)

# 2. accepted 由 risk 派生
print("\n[2] accepted 以 risk 为准")
r = mk("doc-b", 1.0, acc_raw=True)     # 存的是 True，但 risk=100%
ok("risk 100% 即使存 accepted=True 也判未通过", r["accepted"] is False)
ok("冲突被记录下来", r["conflict"] is True)
r2 = mk("doc-c", 0.0, acc_raw=False)   # 反过来
ok("risk 0% 即使存 accepted=False 也判通过", r2["accepted"] is True)

# 3. 时间衰减
print("\n[3] 时间衰减")
now = datetime.now()
w0 = kb.weight(mk("d1", 1.0, days_ago=0), CFG, now)
w90 = kb.weight(mk("d2", 1.0, days_ago=90), CFG, now)
w180 = kb.weight(mk("d3", 1.0, days_ago=180), CFG, now)
ok("当天权重 ≈ 1", abs(w0 - 1.0) < 0.02, "实际 %.3f" % w0)
ok("90 天（一个半衰期）≈ 0.5", abs(w90 - 0.5) < 0.02, "实际 %.3f" % w90)
ok("180 天 ≈ 0.25", abs(w180 - 0.25) < 0.02, "实际 %.3f" % w180)

# 老数据过期后等级应降
old_rows = [mk("doc-old", 0.0, days_ago=400, before={"risk": 0.9})]
g_old = kb.group_by(old_rows, lambda r: r["genre"], CFG, now)
gr_old, why_old = kb.grade_of(g_old["narrative"], CFG)
ok("过期数据不评 A", not gr_old.startswith("A"), "实际 %s" % gr_old)

# 4. 等级口径
print("\n[4] 等级口径")
three = [mk("t1", 0.0, before={"risk": 0.9}), mk("t2", 0.0, before={"risk": 0.9}),
         mk("t3", 0.0, before={"risk": 0.9})]
g3 = kb.group_by(three, lambda r: r["genre"], CFG, now)
gr3, _ = kb.grade_of(g3["narrative"], CFG)
ok("3 篇有对照且通过 → A", gr3 == "A", "实际 %s" % gr3)

one_shot_rows = [mk("o1", 0.0), mk("o2", 0.0), mk("o3", 0.0)]
go = kb.group_by(one_shot_rows, lambda r: r["genre"], CFG, now)
gro, _ = kb.grade_of(go["narrative"], CFG)
ok("3 篇一次成型 → A(一次成型)", gro.startswith("A(一次成型"), "实际 %s" % gro)

none_rows = [mk("f1", 1.0), mk("f2", 0.9)]
gn = kb.group_by(none_rows, lambda r: r["genre"], CFG, now)
grn, _ = kb.grade_of(gn["narrative"], CFG)
ok("全挂且无降幅 → 失败", grn == "失败", "实际 %s" % grn)

b_rows = [mk("b1", 0.62, before={"risk": 1.0})]
gb = kb.group_by(b_rows, lambda r: r["genre"], CFG, now)
grb, _ = kb.grade_of(gb["narrative"], CFG)
ok("有降幅未通过 → B", grb == "B", "实际 %s" % grb)

empty = kb.group_by([], lambda r: r["genre"], CFG, now)
grc, _ = kb.grade_of({"n_docs": 0, "doc_eff": 0, "doc_pass": 0}, CFG)
ok("零样本 → C", grc == "C", "实际 %s" % grc)

# 5. render 幂等
print("\n[5] render 幂等（同数据两次渲染结果一致）")
a = kb.render_auto(CFG, rows, datetime.now().replace(microsecond=0))
b = kb.render_auto(CFG, rows, datetime.now().replace(microsecond=0))
ok("两次渲染一致", a == b)

# 6. 真实数据自检
print("\n[6] 真实数据")
real = kb.load_cases(kb.load_config())
ok("能读到 cases.jsonl", len(real) >= 10, "实际 %d 条" % len(real))
ok("每条都有 doc", all(r["doc"] for r in real))
dates = [r["dt"] for r in real if r["dt"]]
ok("时间戳可解析", len(dates) == len([r for r in real if r["ts"]]))

# 7. 文体枚举必须跟上写作路线
#    踩坑记录：v2 把写作路线扩到 13 条，经验库仍只认 6 类，
#    一篇真实的 review 稿被拒收，观测丢失。
print("\n[7] 文体枚举与写作路线对齐")
real_cfg = kb.load_config()
ROUTES_ALL = ["narrative", "fiction", "explainer", "tutorial", "opinion", "report",
              "marketing", "news", "academic", "speech", "review", "correspondence", "custom"]
missing = [g for g in ROUTES_ALL if g not in real_cfg.get("genres", [])]
ok("真实配置覆盖13种写作路线", not missing, "缺少 %s" % missing)

tmp_path = os.path.join(HERE, "_tmp_genre_probe.jsonl")
try:
    for g in ("review", "speech", "fiction"):
        try:
            kb.append_case({"doc": "probe-" + g, "genre": g,
                            "ts": datetime.now().strftime("%Y-%m-%dT%H:%M"), "chars": 100,
                            "after": {"risk": 0.5}}, cfg=real_cfg, path=tmp_path)
            ok("可记录 %s 观测" % g, True)
        except ValueError as exc:
            ok("可记录 %s 观测" % g, False, str(exc))
    try:
        kb.append_case({"doc": "probe-bad", "genre": "poetry",
                        "ts": datetime.now().strftime("%Y-%m-%dT%H:%M"), "chars": 100,
                        "after": {"risk": 0.5}}, cfg=real_cfg, path=tmp_path)
        ok("未支持文体仍被拒", False, "poetry 被接受了")
    except ValueError:
        ok("未支持文体仍被拒", True)
finally:
    if os.path.exists(tmp_path):
        os.remove(tmp_path)

print()
print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
