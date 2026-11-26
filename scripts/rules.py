#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""动态检测规则引擎。

不把某一种写法套到所有文体上：先把朱雀实测里可迁移的底层特征拆成维度，
再按文体功能、材料类型、目标长度和新反馈，为这一篇生成一张专属规则卡。

  diagnose 稿子.txt --genre tutorial --material product_facts   # 本篇规则卡
  matrix                                                        # 13 文体 × 维度启停矩阵
  observe --doc X --genre Y --risk 0.34 --file 稿子.txt          # 记录一次真实检测
  learn [--apply]                                                # 用新证据重算区间

维度只描述观测关系，不预测分数，不承诺过检。所有检测结论都只对应
具体文本、具体引擎版本和具体时间。
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from transform import ANCHOR_OBJECT, OTHER, anchors, count_cjk, scene  # noqa: E402
from writing_style import style_profile  # noqa: E402

RULES_PATH = os.path.join(ROOT, "data", "detector-rules.json")
STYLE_PATH = os.path.join(ROOT, "data", "style-rules.json")
OBS_PATH = os.path.join(ROOT, "data", "rule-observations.jsonl")

# 静态铺陈 = 只有状态/物件/数量，没有在场的人、没有对话。
# 来自 v3 分段观察：静态设定段 conf 0.5585 判疑似，动态交互段 conf 0.3457 判人工。
STATE = re.compile(
    r"(堆|放|停|靠|摆|挂|塞|搁|压着|缠着|露出|装着|开着|亮着|"
    r"已经在|还是|有[一二三四五六七八九十\d]+个|是[一二三四五六七八九十\d]+)")
QUOTE = re.compile(r"[“\"「][^”\"」]{2,}[”\"」]")

DEFAULT_TARGETS = {
    "telling": "叙事 ≤12%；议论/教程/报告不按叙事阈值收紧",
    "static_setup": "≤20%（启发式，规格清单与定义段除外）",
    "unique_reference": "≥1 处，叙事优先 ≥3：写位置与状态，不堆品类",
    "other_reaction": "叙事 ≥3 句；报告/学术不强求",
    "time_anchor": "叙事 9-23/千字（必要非充分）；公文不靠口语时间词",
    "abstract_ratio": "叙事 ≤8%、反推荐 ≤10%；学术与报告不收紧",
    "sentence_len": "叙事 12-17；不强凑长短句比例",
    "length": "只用文体参考区间，非线性旋钮",
    "closure": "叙事停在动作；教程/报告/评测必须给完整结论",
}


def load_rules(path=RULES_PATH):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_style_rules(path=STYLE_PATH):
    """写作方式规则：只读，缺文件时规则卡降级为不含该分区。"""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def static_ratio(text):
    """静态铺陈句占比：物件/设定句里既没有动作也没有对话的比例。

    启发式，来自 v3 分段观察（静态前半段 conf 0.5585 / 动态后半段 0.3457），
    不是引擎判据，只用于定位该篇可以改哪一段。
    """
    sents = [s.strip() for s in re.split(r"[。！？；\n]", text) if s.strip()]
    if not sents:
        return 0.0
    static = 0
    for s in sents:
        if QUOTE.search(s) or OTHER.search(s):
            continue
        objs = len(ANCHOR_OBJECT.findall(s))
        if objs >= 2 or (objs >= 1 and STATE.search(s)) or (
                STATE.search(s) and len(s) <= 30):
            static += 1
    return round(100.0 * static / len(sents), 1)


def profile(text):
    """该篇的底层特征快照：内容锚 + 写作方式。全部本地计算，不调用检测引擎。"""
    sc = scene(text)
    an = anchors(text)
    p = {
        "汉字数": count_cjk(text),
        "句数": sc["句数"],
        "telling": sc["讲述句占比"],
        "static_setup": static_ratio(text),
        "unique_reference": sc["唯一指称"],
        "other_reaction": sc["他者反应句"],
        "time_anchor": an["时间"],
        "abstract_ratio": an["抽象句占比"],
        "sentence_len": an["均句长"],
        "length": count_cjk(text),
        "closure": 1 if sc["结尾收束"] else 0,
        "condition": an["条件"],
        "anti": an["反推荐"],
        "dialogue": an["对话"],
        "concrete": an["具体合计"],
    }
    sp = style_profile(text)
    for key, val in sp.items():
        # 保留 scene/anchors 原有的句数与汉字数口径，只合并写作方式指标
        if key not in ("汉字数", "句数"):
            p[key] = val
    return p


def probe_status(style_rules):
    """按维度统计「严格单变量 + 检测无变化」的独立对照稿数。

    多维度同时变化的对照只存档，不参与降权，避免把一次排版改动
    错记成某个维度的因果证据。
    """
    if not style_rules:
        return {}
    thr = int(style_rules.get("probe_policy", {}).get(
        "min_probes_for_downweight", 2))
    stats = {}
    for row in style_rules.get("controlled_probes", []):
        if row.get("scope") != "single_dim" or row.get("verdict") != "null_effect":
            continue
        for dim in row.get("changed_dims", []):
            s = stats.setdefault(dim, {"docs": set(), "probes": 0})
            s["docs"].add(row["doc"])
            s["probes"] += 1
    return {k: {"null_effect_docs": len(v["docs"]), "probes": v["probes"],
                "downweighted": len(v["docs"]) >= thr}
            for k, v in stats.items()}


def controlled_probe(before_text, after_text, meta, style_rules):
    """同稿对照：自动算出两版变化的维度，绑定两次真实检测结果。

    只做观测。文字有改动且多个维度同时变化 -> multi_variable，
    不写入任何维度的证据计数；同稿多版不算多次独立成功。
    """
    pb, pa = style_profile(before_text), style_profile(after_text)
    changed = {}
    for key in style_rules["dimensions"]:
        if pb.get(key) != pa.get(key):
            changed[key] = [pb.get(key), pa.get(key)]
    text_identical = "".join(before_text.split()) == "".join(after_text.split())
    rb, ra = float(meta["risk_before"]), float(meta["risk_after"])
    cb, ca = float(meta.get("conf_before", 0)), float(meta.get("conf_after", 0))
    rd, cd = round(ra - rb, 4), round(ca - cb, 4)
    if not text_identical and len(changed) > 1:
        verdict = "multi_variable"
    elif abs(rd) < 1e-9 and abs(cd) < 1e-9:
        verdict = "null_effect"
    elif rd < 0:
        verdict = "improved"
    elif rd > 0:
        verdict = "worsened"
    else:
        verdict = "confidence_only"
    scope = ("single_dim" if len(changed) == 1 else
             "multi_dim" if len(changed) > 1 else "no_dim_change")
    return {
        "doc": meta["doc"],
        "at": datetime.now(timezone.utc).astimezone().isoformat(),
        "labels": [meta.get("label_before"), meta.get("label_after")],
        "text_identical": text_identical,
        "changed_dims": changed,
        "scope": scope,
        "risk": [rb, ra], "risk_delta": rd,
        "conf": [cb, ca], "conf_delta": cd,
        "verdict": verdict,
        "usable_as_evidence": scope == "single_dim" and verdict == "null_effect",
        "note": "只描述这次对照里读数与检测结果的对应关系；不是因果结论，也不预测分数。",
    }


def record_probe(result, style_rules, path=STYLE_PATH):
    """写回对照记录（同一 doc + 同组维度只保留最新一条）。"""
    rows = style_rules.setdefault("controlled_probes", [])
    fp = (result["doc"], result["labels"], tuple(sorted(result["changed_dims"])))
    for r in list(rows):
        if (r["doc"], r["labels"], tuple(sorted(r["changed_dims"]))) == fp:
            rows.remove(r)
            break
    rows.append(result)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(style_rules, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return len(rows)


def build_style_actions(style_rules, genre, prof, protect):
    """写作方式规则：与材料无关，只按文体启停 + 证据等级分组。

    禁止项（低风险样本恒为 0）优先；倾向项只给方向；观察项只读数。
    所有项都带具体编辑动作，但不给达标阈值——单变量分不开两类稿子。
    """
    if not style_rules:
        return None
    disabled = dict(style_rules["genre_disabled"].get(genre, {}))
    needs_confirmation = "needs_confirmation" in disabled
    disabled.pop("needs_confirmation", None)
    groups = {"zero_rule": [], "tendency": [], "watch": []}
    off = []
    ps = probe_status(style_rules)
    for key, meta in style_rules["dimensions"].items():
        reason = disabled.get(key)
        if not reason:
            fn_hits = [f for f in meta["conflicts_with_functions"] if f in protect]
            if fn_hits:
                reason = "与文体功能冲突（%s）" % "、".join(fn_hits)
        row = {
            "dim": key, "label": meta["label"], "direction": meta["direction"],
            "current": prof.get(key), "evidence_class": meta["evidence_class"],
            "edit_action": meta["edit_action"], "note": meta["note"],
            "low_range": meta["low_range"], "high_range": meta["high_range"],
            "signal": meta.get("signal", "writing_style"),
        }
        st = ps.get(key, {"null_effect_docs": 0, "probes": 0,
                          "downweighted": False})
        row["probe_null_effect_docs"] = st["null_effect_docs"]
        row["probe_downweighted"] = st["downweighted"]
        row["as_target"] = not st["downweighted"]
        if reason:
            off.append({"dim": key, "label": meta["label"], "reason": reason})
        else:
            groups[meta["evidence_class"]].append(row)

    # 编辑动作：按文体、文体功能保护与 custom 待确认状态逐条启停
    moves_on, moves_off = [], []
    for mv in style_rules.get("edit_moves", []):
        label, mid = mv["label"], mv["id"]
        if needs_confirmation:
            moves_off.append({"id": mid, "label": label,
                              "reason": "custom 先确认该体例必须保留什么"})
        elif genre in mv.get("disabled_genres", []):
            moves_off.append({"id": mid, "label": label,
                              "reason": "该文体不适用（%s）" % genre})
        else:
            fn_hits = [f for f in mv.get("conflicts_with_functions", [])
                       if f in protect]
            if fn_hits:
                moves_off.append({"id": mid, "label": label,
                                  "reason": "与文体功能冲突（%s）" % "、".join(fn_hits)})
            else:
                moves_on.append(mv)
    return {
        "definition": style_rules["definition"],
        "evidence_limit": style_rules["evidence_limit"],
        "needs_confirmation": needs_confirmation,
        "groups": groups, "disabled": off,
        "edit_moves": {"applicable": moves_on, "disabled": moves_off,
                       "total": len(style_rules.get("edit_moves", []))},
        "clusters": [dict(key=k, **v) for k, v in style_rules["clusters"].items()],
        "revision_rules": style_rules["revision_rules"],
        "caveats": style_rules["caveats"],
        "sources": style_rules.get("sources", []),
        "probe_policy": style_rules.get("probe_policy", {}),
        "controlled_probes": len(style_rules.get("controlled_probes", [])),
    }


def effective_rules(rules, genre, material, prof, target_length=None,
                    style_rules=None):
    """按文体功能 + 材料 + 新证据，生成本篇专属规则卡。

    内容锚维度受材料影响；写作方式维度与材料无关，任何材料都按文体生效。
    """
    genre = genre if genre in rules["genre_profiles"] else "custom"
    gp = rules["genre_profiles"][genre]
    protect = set(gp["protect"])
    if style_rules is None:
        style_rules = load_style_rules()
    style = build_style_actions(style_rules, genre, prof, protect)
    disabled = dict(gp.get("disabled", {}))
    mods = rules["material_modifiers"].get(material or "none",
                                           rules["material_modifiers"]["none"])
    learned = rules.get("learning", {}).get("learned", {}).get(genre, {})
    conflicts = rules.get("learning", {}).get("conflicts", {}).get(genre, {})

    if material == "none" or not mods:
        return {
            "status": "no_route", "genre": genre, "material": material or "none",
            "reason": "既无第一手经历，也无具体产品事实：内容锚维度权重归零，"
                      "只交付知识整理，不承诺过检；写作方式规则仍按文体生效"
                      "（像真人写作与写什么事无关）。",
            "style_actions": style,
            "forbidden_edits": rules["forbidden_edits"],
            "observation": rules["observation_protocol"],
        }

    active, off = [], []
    for key, dim in rules["dimensions"].items():
        reason = disabled.get(key)
        if not reason:
            fn_conflicts = [f for f in dim["conflicts_with_functions"] if f in protect]
            if fn_conflicts:
                reason = "与文体功能冲突（%s）" % "、".join(
                    rules["functions"].get(f, f) for f in fn_conflicts)
        if reason:
            off.append({"dim": key, "label": dim["label"], "reason": reason})
            continue
        weight = dim["base_weight"] * float(mods.get(key, 1.0))
        if key in gp.get("focus", []):
            weight *= 1.3
        status = "learned" if key in learned else "calibration"
        note = ""
        if key in conflicts:
            weight *= 0.5
            status = "conflicted"
            note = ("%d 个高风险样本落在该维度的低风险区间内：分不开两类，"
                    "已降权，不作硬目标" % conflicts[key]["conflicting_high_samples"])
        tgt = learned.get(key)
        target = ({"low": tgt["low"], "high": tgt["high"],
                   "source": "learned/%d docs" % tgt["n"]} if tgt else
                  {"text": DEFAULT_TARGETS.get(key, ""), "source": "calibration"})
        active.append({
            "dim": key, "label": dim["label"], "direction": dim["direction"],
            "weight": round(weight, 2), "current": prof.get(key),
            "target": target, "evidence": dim["evidence"],
            "evidence_status": status, "evidence_note": note,
        })
    active.sort(key=lambda r: -r["weight"])

    band = gp["length_band"]
    length_note = ("参考区间 %d-%d 汉字；当前 %d。六版同稿证明长度非单调，"
                   "不要为降分机械删字。" % (band[0], band[1], prof["汉字数"]))
    if target_length:
        length_note += " 本次目标 %d 字。" % target_length
    if prof["汉字数"] < band[0] or prof["汉字数"] > band[1]:
        length_note += " 当前在区间外，先看是否影响文体功能，再决定是否调整。"

    return {
        "status": "ok", "genre": genre, "material": material,
        "profile": prof,
        "protect": [rules["functions"].get(f, f) for f in gp["protect"]],
        "strategy": gp["strategy"],
        "length_note": length_note,
        "active_dimensions": active,
        "disabled_dimensions": off,
        "style_actions": style,
        "forbidden_edits": rules["forbidden_edits"],
        "observation": rules["observation_protocol"],
        "mechanism": rules["mechanism"],
        "needs_confirmation": genre == "custom",
        "caveat": ("未指定文体：先确认该体例必须保留哪些部分，再按确认后的文体重跑规则卡，"
                   "当前权重只作参考。"
                   if genre == "custom" else
                   "规则卡只描述该篇可以往哪个方向改，不预测检测分数，不承诺过检。"),
    }


def print_style(sa):
    if not sa:
        return
    print()
    print("写作方式 + 检测侧统计特征（像真人写作：句子怎么走、语气怎么拿捏，与写什么事无关）")
    print("-" * 66)
    if sa["needs_confirmation"]:
        print("  custom 文体：先确认该体例必须保留什么，以下只读数不作改稿目标。")
    zero = [r for r in sa["groups"]["zero_rule"] if r["edit_action"]]
    tend_all = [r for r in sa["groups"]["tendency"] if r["edit_action"]]
    tend = [r for r in tend_all if r.get("as_target", True)]
    tend_off = [r for r in tend_all if not r.get("as_target", True)]
    watch = sa["groups"]["watch"]
    print("  [禁止项] %d 项：低风险样本恒为 0，先压到 0（必要非充分）" % len(zero))
    for r in zero:
        tag = "[对照↓]" if r.get("probe_downweighted") else ""
        print("    × %-12s%s 当前 %-6s %s" %
              (r["label"], tag, r["current"], r["edit_action"]))
    print("  [倾向项] %d 项：只给方向，不凑数字阈值" % len(tend))
    for r in tend:
        print("    %s %-12s 当前 %-6s %s" %
              ("↑" if r["direction"] == "higher" else "↓",
               r["label"], r["current"], r["edit_action"]))
    if tend_off:
        print("  [对照降权] %d 项暂不作改稿目标（≥%s 次独立单变量对照均无检测变化）：%s" %
              (len(tend_off), sa.get("probe_policy", {}).get("min_probes_for_downweight", 2),
               "、".join(r["label"] for r in tend_off)))
    ws = [r for r in watch if r.get("signal") != "detector_stat"]
    ds = [r for r in watch if r.get("signal") == "detector_stat"]
    print("  [观察项·写作方式] %d 项只读数、不作目标：%s" %
          (len(ws), "、".join(r["label"] for r in ws)))
    print("  [观察项·检测侧统计] %d 项只读数（汉字级代理量，不作改稿目标）：%s" %
          (len(ds), "、".join(r["label"] for r in ds)))
    if sa["disabled"]:
        print("  [本篇禁用维度] %d 项：%s" %
              (len(sa["disabled"]), "、".join(r["label"] for r in sa["disabled"])))
    em = sa.get("edit_moves")
    if em:
        print("  [改写动作] %d/%d 条按本篇文体与功能启用" %
              (len(em["applicable"]), em["total"]))
        for m in em["applicable"]:
            print("    · %-12s %s" % (m["label"], m["action"]))
        if em["disabled"]:
            print("    本篇禁用 %d 条：%s" %
                  (len(em["disabled"]), "、".join(m["label"] for m in em["disabled"])))
    print("  组合簇：" + "；".join(c["label"] for c in sa["clusters"]))
    print("  证据边界：" + sa["evidence_limit"][:60])
    print("  改稿规则：" + sa["revision_rules"][0])
    if sa.get("controlled_probes"):
        print("  [同稿对照] %d 组已存档：用 rules.py probe 复核，单次对照不构成因果结论。" %
              sa["controlled_probes"])


def print_card(card):
    if card["status"] == "no_route":
        print("=" * 66)
        print("规则卡：无可用内容锚路线")
        print("=" * 66)
        print("  " + card["reason"])
        print_style(card.get("style_actions"))
        return
    print("=" * 66)
    print("本篇规则卡  %s / %s   %d 字 %d 句"
          % (card["genre"], card["material"],
             card["profile"]["汉字数"], card["profile"]["句数"]))
    print("=" * 66)
    print("功能保护（不可为分数牺牲）：" + ("、".join(card["protect"]) or "未确认"))
    print("策略：" + card["strategy"])
    if card.get("needs_confirmation"):
        print("提示：" + card["caveat"])
    print(card["length_note"])
    print("-" * 66)
    print("本次启用的维度（按权重）：")
    for r in card["active_dimensions"]:
        tgt = r["target"]
        t = ("%s-%s [%s]" % (tgt["low"], tgt["high"], tgt["source"])
             if "low" in tgt else "%s [%s]" % (tgt["text"], tgt["source"]))
        mark = " [冲突↓]" if r["evidence_status"] == "conflicted" else ""
        print("  %-16s w=%.2f  当前 %-8s → %s%s"
              % (r["label"], r["weight"], str(r["current"]), t, mark))
        if r["evidence_note"]:
            print("      %s" % r["evidence_note"])
    if card["disabled_dimensions"]:
        print()
        print("本次禁用的内容锚维度（防止一刀切）：")
        for r in card["disabled_dimensions"]:
            print("  × %-14s %s" % (r["label"], r["reason"]))
    print_style(card.get("style_actions"))
    print("-" * 66)
    print("禁止动作：" + "；".join(card["forbidden_edits"][:4]) + " 等")
    print("观测：" + card["observation"][0])
    print(card["caveat"])
    print("=" * 66)


def print_matrix(rules):
    dims = list(rules["dimensions"])
    genres = list(rules["genre_profiles"])
    print("=" * 100)
    print("文体 × 维度 启停矩阵（✓启用 ×禁用，每篇还要乘材料权重与新证据）")
    print("=" * 100)
    print("%-16s" % "文体" + "".join("%-8s" % rules["dimensions"][d]["label"][:5]
                                   for d in dims))
    for g in genres:
        gp = rules["genre_profiles"][g]
        cells = []
        for d in dims:
            reason = gp.get("disabled", {}).get(d)
            if not reason:
                conflicts = [f for f in rules["dimensions"][d]["conflicts_with_functions"]
                             if f in set(gp["protect"])]
                reason = bool(conflicts)
            cells.append("×" if reason else "✓")
        print("%-16s" % g + "".join("%-8s" % c for c in cells))
    print("-" * 100)
    print("同一维度在不同文体启停不同；material 再乘一次权重；learn 随新证据改写区间。")
    print("这是动态规则，不是一张所有文通用的模板。")
    print("=" * 100)


def style_matrix(sr, rules):
    out = {}
    ps = probe_status(sr)
    for g, gp in rules["genre_profiles"].items():
        protect = set(gp["protect"])
        explicit = dict(sr["genre_disabled"].get(g, {}))
        explicit.pop("needs_confirmation", None)
        rows = {}
        for key, meta in sr["dimensions"].items():
            reason = explicit.get(key)
            if not reason and any(f in protect for f in meta["conflicts_with_functions"]):
                reason = "function_conflict"
            rows[key] = {"enabled": reason is None, "reason": reason,
                         "evidence_class": meta["evidence_class"],
                         "probe": ps.get(key, {"null_effect_docs": 0,
                                               "probes": 0,
                                               "downweighted": False})}
        out[g] = rows
    return out


def print_style_matrix(sr, rules):
    m = style_matrix(sr, rules)
    print("=" * 92)
    print("写作方式规则启停矩阵（与材料无关，只按文体与功能保护）")
    print("=" * 92)
    print("%-16s %8s %8s %8s %8s   %s" %
          ("文体", "禁止项", "倾向项", "观察项", "禁用", "禁用示例"))
    for g, rows in m.items():
        on = [r for r in rows.values() if r["enabled"]]
        off = [r for r in rows.values() if not r["enabled"]]
        c = {k: sum(1 for r in on if r["evidence_class"] == k)
             for k in ("zero_rule", "tendency", "watch")}
        labels = [sr["dimensions"][k]["label"] for k, r in rows.items() if not r["enabled"]]
        print("%-16s %8d %8d %8d %8d   %s" %
              (g, c["zero_rule"], c["tendency"], c["watch"], len(off),
               "、".join(labels[:3])))
    print("-" * 92)
    print("「像真人写作」在每个文体启停不同；禁止项由 learn 复核，出现反例自动降级。")
    print("=" * 92)


def observe(args, rules):
    text = open(args.file, encoding="utf-8").read()
    row = {
        "doc": args.doc, "genre": args.genre, "material": args.material,
        "risk": args.risk, "conf": args.conf, "human": args.human,
        "engine_ver": args.engine_ver,
        "ts": datetime.now(timezone.utc).astimezone().isoformat(),
        "metrics": profile(text),
        "independent": True,
        "note": "同一 doc 的多版只算一个独立样本；指标为本地脚本快照，不含原文",
    }
    with open(OBS_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def load_observations():
    if not os.path.exists(OBS_PATH):
        return []
    rows = []
    with open(OBS_PATH, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    # 同一 doc 只保留最后一次，避免多版被算成独立样本
    latest = {}
    for r in rows:
        latest[r["doc"]] = r
    return list(latest.values())


def _median(vals):
    s = sorted(vals)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def review_zero_rules(style_rules, rows, low_thr, min_docs):
    """新证据复核禁止项：低风险独立样本里出现非零值，就降级为只观察。

    写作方式规则不是固定的——禁止项由数据支持，也由数据撤回。
    """
    low = [r for r in rows if r["risk"] <= low_thr]
    if len(low) < min_docs:
        return {"checked": len(low), "changes": [],
                "skipped": "独立低风险样本不足 %d 篇，不复核" % min_docs}
    changes = []
    for key, meta in style_rules["dimensions"].items():
        if meta["evidence_class"] != "zero_rule":
            continue
        vals = [r["metrics"].get(key) for r in low
                if r["metrics"].get(key) is not None]
        if not vals:
            continue
        if any(v > 0 for v in vals):
            changes.append({
                "dim": key, "label": meta["label"], "from": "zero_rule",
                "to": "watch", "reason": "低风险独立样本出现非零值 %s" % vals,
            })
    return {"checked": len(low), "changes": changes, "skipped": None}


def learn(rules, apply_changes=False, style_rules=None, style_path=None):
    rows = load_observations()
    thr = rules["learning"]["low_risk_threshold"]
    min_docs = rules["learning"]["min_independent_docs"]
    gap = rules["learning"]["conflict_gap"]
    out = {}
    for genre in rules["genre_profiles"]:
        grp = [r for r in rows if r["genre"] == genre]
        low = [r for r in grp if r["risk"] <= thr]
        high = [r for r in grp if r["risk"] >= thr + gap]
        if len(low) < min_docs:
            continue
        per_dim = {}
        for dim in rules["dimensions"]:
            lv = [r["metrics"].get(dim) for r in low if r["metrics"].get(dim) is not None]
            hv = [r["metrics"].get(dim) for r in high if r["metrics"].get(dim) is not None]
            if not lv:
                continue
            lo, hi = min(lv), max(lv)
            # 冲突检测：只要有一个高风险样本在该维度上落进低风险区间，
            # 就说明这个维度分不开两类，不能据此收紧。
            overlap = [v for v in hv if lo - 1e-9 <= v <= hi + 1e-9]
            per_dim[dim] = {
                "low": round(lo, 2), "high": round(hi, 2), "n": len(low),
                "unstable": bool(overlap), "conflicting_high_samples": len(overlap),
                "high_median": round(_median(hv), 2) if hv else None,
                "note": "低风险独立样本区间；unstable 表示与高风险样本重叠，不用于收紧",
            }
        if per_dim:
            out[genre] = per_dim
    conflicts = {
        g: {d: {"conflicting_high_samples": v["conflicting_high_samples"],
                "low_risk_docs": v["n"]}
            for d, v in dims.items() if v["unstable"]}
        for g, dims in out.items()
    }
    if apply_changes:
        rules.setdefault("learning", {})["learned"] = {
            g: {d: v for d, v in dims.items() if not v["unstable"]}
            for g, dims in out.items()
        }
        rules["learning"]["conflicts"] = conflicts
        rules["learning"]["last_learn"] = {
            "independent_docs": len(rows),
            "ts": datetime.now(timezone.utc).astimezone().isoformat(),
            "note": "与高风险样本重叠的维度标为冲突，不拟合、自动降权",
        }
        with open(RULES_PATH, "w", encoding="utf-8") as f:
            json.dump(rules, f, ensure_ascii=False, indent=2)
            f.write("\n")
    style_review = None
    if style_rules:
        style_review = review_zero_rules(style_rules, rows, thr, min_docs)
        if apply_changes and style_review["changes"] and style_path:
            for ch in style_review["changes"]:
                meta = style_rules["dimensions"][ch["dim"]]
                meta["evidence_class"] = "watch"
                meta["edit_action"] = ""
                meta["note"] += "（learn 复核降级：低风险样本出现非零值，不再作为禁止项）"
            style_rules.setdefault("learning", {})["last_review"] = {
                "checked": style_review["checked"],
                "downgraded": [c["dim"] for c in style_review["changes"]],
            }
            with open(style_path, "w", encoding="utf-8") as f:
                json.dump(style_rules, f, ensure_ascii=False, indent=2)
                f.write("\n")
    return {"independent_docs": len(rows), "genres": out,
            "conflicts": conflicts, "applied": apply_changes,
            "style_review": style_review}


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("diagnose", help="为这一篇生成专属规则卡")
    d.add_argument("file")
    d.add_argument("--genre", default="custom")
    d.add_argument("--material", choices=["firsthand", "product_facts", "none"],
                   default="firsthand")
    d.add_argument("--target-length", type=int)
    d.add_argument("--json", action="store_true")

    m = sub.add_parser("matrix", help="打印文体 × 内容锚维度启停矩阵")
    m.add_argument("--json", action="store_true")

    sm = sub.add_parser("style-matrix", help="打印 13 文体 × 写作方式规则启停")
    sm.add_argument("--json", action="store_true")

    o = sub.add_parser("observe", help="记录一次真实检测反馈")
    o.add_argument("--doc", required=True)
    o.add_argument("--genre", required=True)
    o.add_argument("--file", required=True)
    o.add_argument("--risk", type=float, required=True)
    o.add_argument("--conf", type=float, default=0.0)
    o.add_argument("--human", type=float, default=0.0)
    o.add_argument("--material", default="firsthand")
    o.add_argument("--engine-ver", default="朱雀 v1（观测）")

    l = sub.add_parser("learn", help="用独立样本重算维度区间")
    l.add_argument("--apply", action="store_true")

    pr = sub.add_parser("probe", help="同稿对照：把两版真实检测绑定到变化的维度")
    pr.add_argument("before")
    pr.add_argument("after")
    pr.add_argument("--doc", required=True)
    pr.add_argument("--label-before", default="")
    pr.add_argument("--label-after", default="")
    pr.add_argument("--risk-before", type=float, required=True)
    pr.add_argument("--risk-after", type=float, required=True)
    pr.add_argument("--conf-before", type=float, default=0.0)
    pr.add_argument("--conf-after", type=float, default=0.0)
    pr.add_argument("--apply", action="store_true")
    pr.add_argument("--json", action="store_true")

    args = ap.parse_args()
    rules = load_rules()

    if args.cmd == "diagnose":
        text = open(args.file, encoding="utf-8").read()
        card = effective_rules(rules, args.genre, args.material,
                               profile(text), args.target_length)
        if args.json:
            print(json.dumps(card, ensure_ascii=False, indent=2))
        else:
            print_card(card)
    elif args.cmd == "matrix":
        if args.json:
            matrix = {}
            for g, gp in rules["genre_profiles"].items():
                matrix[g] = {}
                for dim, meta in rules["dimensions"].items():
                    reason = gp.get("disabled", {}).get(dim)
                    if not reason:
                        conflicts = [f for f in meta["conflicts_with_functions"]
                                     if f in set(gp["protect"])]
                        reason = "function_conflict" if conflicts else None
                    matrix[g][dim] = {"enabled": reason is None, "reason": reason}
            print(json.dumps(matrix, ensure_ascii=False, indent=2))
        else:
            print_matrix(rules)
    elif args.cmd == "style-matrix":
        sr = load_style_rules()
        if not sr:
            print("缺少 data/style-rules.json", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(style_matrix(sr, rules), ensure_ascii=False, indent=2))
        else:
            print_style_matrix(sr, rules)
    elif args.cmd == "observe":
        print(json.dumps(observe(args, rules), ensure_ascii=False, indent=2))
    elif args.cmd == "learn":
        result = learn(rules, args.apply, style_rules=load_style_rules(),
                       style_path=STYLE_PATH)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.cmd == "probe":
        sr = load_style_rules()
        if not sr:
            print("缺少 data/style-rules.json", file=sys.stderr)
            return 1
        meta = {"doc": args.doc, "label_before": args.label_before,
                "label_after": args.label_after,
                "risk_before": args.risk_before, "risk_after": args.risk_after,
                "conf_before": args.conf_before, "conf_after": args.conf_after}
        before = open(args.before, encoding="utf-8").read()
        after = open(args.after, encoding="utf-8").read()
        result = controlled_probe(before, after, meta, sr)
        if args.apply:
            result["stored"] = record_probe(result, sr)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
