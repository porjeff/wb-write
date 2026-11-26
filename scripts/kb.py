#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kb.py — 技能的知识库引擎。

设计原则（为什么要有这个文件）
    以前的证据等级、通过率、算子胜率全是我手写在 md 里的。手写的东西有三个死法：
      1. 忘了改（加了新样本，等级还是旧的）
      2. 记错了（把外部说法写成"本机实测"，已经犯过一次）
      3. 过期了（朱雀更新，旧结论还挂着 A 级）
    这个文件把三件事都交给数据：
      - 证据等级：从 cases.jsonl 算，不手写
      - 时间衰减：越老的经验权重越低，不是作废
      - 一致性：md 里自动区块和数据对不上就报警，防止手改腐化

单一真相源
    data/cases.jsonl   每一次送检的结果（append-only，永不删）
    data/config.json   阈值与引擎版本（改这里，不改代码）

子命令
    stats     全局统计：按文体 / 生成方式 / 算子
    grade     每类文体现有的证据等级（含衰减后的有效样本数）
    render    重新生成 md 自动区块
    check     校验：schema、矛盾记录、自动区块是否过期
    record    追加一条记录（唯一写入口，带字段校验）
    migrate   把旧 schema 补齐到 v2（先备份）

用法
    python scripts/kb.py stats
    python scripts/kb.py grade
    python scripts/kb.py record --doc 稿子标识 --genre opinion --method one_shot \
        --risk 0.18 --conf 0.373 --chars 1485 --operator genre_opinion_narrative_shell \
        --note "一次成型"
    python scripts/kb.py check
"""
from __future__ import annotations

import argparse
import json
import math
import os
import uuid
import re
import sys
from datetime import datetime

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data")
REFS = os.path.join(ROOT, "references")

CASES = os.path.join(DATA, "cases.jsonl")
CONFIG = os.path.join(DATA, "config.json")
AUTO_MD = os.path.join(REFS, "kb-auto.md")
MATRIX = os.path.join(REFS, "genre-matrix.md")

MARK_BEGIN = "<!-- AUTO:GRADE:begin -->"
MARK_END = "<!-- AUTO:GRADE:end -->"


# ---------------------------------------------------------------- 基础

def load_config() -> dict:
    with open(CONFIG, encoding="utf-8") as f:
        return json.load(f)


def append_case(record: dict, cfg=None, path=None, allow_incomplete=False) -> dict:
    """校验并追加观测；未知来源保留为 unknown，不充当独立稿子证据。"""
    cfg = load_config() if cfg is None else cfg
    rec = dict(record)
    for field in ("doc", "genre"):
        value = rec.get(field)
        if value is None or (isinstance(value, str) and not value.strip()):
            value = "unknown"
        if not isinstance(value, str):
            raise ValueError("%s 必须是非空字符串" % field)
        rec[field] = value.strip()
        if rec[field] == "unknown" and not allow_incomplete:
            raise ValueError("新记录必须提供明确的 %s" % field)
    if rec["genre"] not in cfg.get("genres", []) + ["unknown"]:
        raise ValueError("genre 必须是 %s 之一" % "/".join(cfg.get("genres", [])))
    for field in ("before", "after"):
        value = rec.get(field)
        if value is None and field == "before":
            continue
        if not isinstance(value, dict) or "risk" not in value:
            raise ValueError("%s 必须包含 risk" % field)
        for name in ("risk", "conf", "human"):
            if name not in value:
                continue
            number = value[name]
            if isinstance(number, bool) or not isinstance(number, (int, float)) \
                    or not math.isfinite(number) or not 0 <= number <= 1:
                raise ValueError("%s.%s 必须是 0 到 1 的有限数字" % (field, name))
    chars = rec.get("chars", 0)
    if isinstance(chars, bool) or not isinstance(chars, int) or chars < 0:
        raise ValueError("chars 必须是非负整数")
    rec["chars"] = chars
    rec["ts"] = rec.get("ts") or datetime.now().isoformat(timespec="seconds")
    try:
        datetime.fromisoformat(rec["ts"].replace("Z", "+00:00"))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("ts 必须是 ISO 格式时间戳") from None
    rec["id"] = rec.get("id") or "c-" + uuid.uuid4().hex
    rec["schema"] = 2
    rec["evidence_complete"] = rec["doc"] != "unknown" and rec["genre"] != "unknown"
    rec["method"] = _infer_method(rec)
    rec.setdefault("engine", cfg.get("engine", "zhuque"))
    rec.setdefault("engine_ver", cfg.get("engine_label", ""))
    if "accepted" in rec:
        rec.setdefault("operator_accepted", bool(rec["accepted"]))
    rec["accepted"] = rec["after"]["risk"] < float(cfg.get("pass_risk", 0.2))
    rec["gain"] = round(rec["before"]["risk"] - rec["after"]["risk"], 4) if rec.get("before") else None
    with open(CASES if path is None else path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False, allow_nan=False) + "\n")
    return rec


def _infer_method(rec: dict) -> str:
    """从老字段推断生成方式，不创造信息。"""
    if rec.get("method"):
        return rec["method"]
    op = (rec.get("operator") or "").lower()
    if "backtranslate" in op:
        return "backtranslate"
    if "skeleton" in op:
        return "skeleton_rebuild"
    before, after = rec.get("before"), rec.get("after")
    if isinstance(before, dict) and isinstance(after, dict):
        return "iteration"
    if rec.get("after") is not None:
        return "one_shot"
    return "unknown"


def _norm_verdict(v):
    """统一成 {'risk','conf','human'} 或 None。老记录里可能只有 risk。"""
    if not isinstance(v, dict):
        return None
    out = {}
    for k in ("risk", "conf", "human"):
        if isinstance(v.get(k), (int, float)):
            out[k] = float(v[k])
    return out or None


def normalize(rec: dict, idx: int, pass_risk: float = 0.2) -> dict:
    ts = rec.get("ts") or ""
    try:
        dt = datetime.fromisoformat(ts.replace("Z", ""))
    except Exception:
        dt = None
    before = _norm_verdict(rec.get("before"))
    after = _norm_verdict(rec.get("after"))
    # gain：优先用记录里的，没有就用 before/after 推
    gain = rec.get("gain")
    if gain is None and before and after and "risk" in before and "risk" in after:
        gain = round(before["risk"] - after["risk"], 4)
    # accepted 一律由 risk 派生，不信存储值。
    # 原因：早期记录的 accepted 表示"采纳这个算子"，跟"过检测"不是一回事，
    # 曾经出现 risk=100% 却标 accepted 的记录，把胜率算错了。
    acc_raw = bool(rec.get("accepted"))
    if after and isinstance(after.get("risk"), (int, float)):
        acc = after["risk"] < pass_risk
        conflict = acc != acc_raw
    else:
        acc, conflict = False, acc_raw
    return {
        "id": rec.get("id") or "legacy-%02d" % idx,
        "doc": rec.get("doc") or "legacy-%02d" % idx,
        "schema": rec.get("schema", 1),
        "evidence_complete": rec.get("evidence_complete", bool(rec.get("doc")) and rec.get("doc") != "unknown"),
        "ts": ts,
        "dt": dt,
        "genre": rec.get("genre"),
        "kind": rec.get("kind") or "unknown",
        "chars": rec.get("chars") or 0,
        "operator": rec.get("operator") or "unknown",
        "method": _infer_method(rec),
        "before": before,
        "after": after,
        "gain": gain,
        "accepted": acc,
        "accepted_raw": acc_raw,
        "conflict": conflict,
        "engine": rec.get("engine") or "zhuque",
        "engine_ver": rec.get("engine_ver") or "",
        "note": rec.get("note") or "",
        "_raw": rec,
    }


def load_cases(cfg: dict) -> list:
    rows = []
    if not os.path.exists(CASES):
        return rows
    pr = float(cfg.get("pass_risk", 0.2))
    with open(CASES, encoding="utf-8") as f:
        for i, line in enumerate(f):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(normalize(json.loads(line), i, pr))
            except json.JSONDecodeError:
                print("  ! 第 %d 行不是合法 JSON，已跳过" % (i + 1))
    return rows


def weight(row: dict, cfg: dict, now: datetime | None = None) -> float:
    """时间衰减权重。没有时间戳的老记录给 0.5（存疑但不算零）。"""
    now = now or datetime.now()
    if not row["dt"]:
        return 0.5
    dt = row["dt"]
    if dt.tzinfo is not None:
        now = now.astimezone(dt.tzinfo)
    elif now.tzinfo is not None:
        # 历史无偏移时间沿用本机当地时间含义，再与明确时区的 now 比较。
        dt = dt.astimezone(now.tzinfo)
    age = max(0.0, (now - dt).total_seconds() / 86400.0)
    hl = float(cfg.get("half_life_days", 90))
    return 0.5 ** (age / hl)


# ---------------------------------------------------------------- 统计

def group_by(rows, keyfn, cfg, now):
    """分组统计。

    关键口径：**按稿子（doc）算，不按送检次数算。**
    同一篇稿子改五次送五次，那是 1 个样本、5 次观测，不是 5 个样本。
    混淆这两件事会让 n 虚高——云签到那篇一度被算成"7 条对照"，实际只有 1 篇稿子。
    """
    g = {}
    for r in rows:
        k = keyfn(r) or "unknown"
        d = g.setdefault(k, {"n": 0, "n_eff": 0.0, "pass": 0, "fail": 0,
                             "docs": {}, "gains": [], "has_contrast": False, "chars": []})
        d["n"] += 1
        w = weight(r, cfg, now)
        d["n_eff"] += w
        if r["accepted"]:
            d["pass"] += 1
        else:
            d["fail"] += 1
        if r["before"] and r["after"]:
            d["has_contrast"] = True
        if isinstance(r["gain"], (int, float)):
            d["gains"].append(r["gain"])
        if r["chars"]:
            d["chars"].append(r["chars"])
        if not r.get("evidence_complete", True) or r["doc"] == "unknown":
            continue
        doc = d["docs"].setdefault(r["doc"], {"pass": False, "w": 0.0, "contrast": False,
                                               "pass_w": 0.0, "contrast_w": 0.0})
        doc["pass"] = doc["pass"] or r["accepted"]
        contrasted = bool(r["before"] and r["after"])
        doc["contrast"] = doc["contrast"] or contrasted
        doc["w"] = max(doc["w"], w)
        if r["accepted"]:
            doc["pass_w"] = max(doc["pass_w"], w)
            if contrasted:
                doc["contrast_w"] = max(doc["contrast_w"], w)
    for d in g.values():
        d["n_eff"] = round(d["n_eff"], 2)
        d["n_docs"] = len(d["docs"])
        d["doc_eff"] = round(sum(x["w"] for x in d["docs"].values()), 2)
        d["doc_pass"] = sum(1 for x in d["docs"].values() if x["pass"])
        d["doc_pass_ct"] = sum(1 for x in d["docs"].values() if x["contrast_w"] > 0)
        d["doc_pass_eff"] = round(sum(x["pass_w"] for x in d["docs"].values()), 2)
        d["doc_pass_ct_eff"] = round(sum(x["contrast_w"] for x in d["docs"].values()), 2)
        d["best_gain"] = max(d["gains"]) if d["gains"] else None
        d["avg_gain"] = round(sum(d["gains"]) / len(d["gains"]), 3) if d["gains"] else None
    return g


def grade_of(d: dict, cfg: dict) -> tuple:
    """证据等级 + 理由。全部由数据决定，没有一处手写。

    计数一律用 doc（独立稿子），不用送检次数。
    区分三件事：
      - 有前后对照且通过 → 最硬的证据（改了什么、掉了多少，变量清楚）
      - 一次成型通过     → 也很硬，甚至更硬（没迭代就没过拟合），只是没说清是哪个动作起的作用
      - 只到降幅没过     → B
    """
    n_docs = d.get("n_docs", 0)
    doc_eff = d.get("doc_eff", 0.0)
    if n_docs == 0:
        return "C", "零实测"
    if doc_eff < float(cfg.get("min_n_eff_for_A", 0.75)):
        return "C", "数据已过期（有效稿子 %.2f < %.2f）" % (doc_eff, cfg["min_n_eff_for_A"])
    min_eff = float(cfg.get("min_n_eff_for_A", 0.75))
    pass_eff = d.get("doc_pass_eff", doc_eff if d.get("doc_pass") else 0)
    if d.get("doc_pass") and pass_eff < min_eff:
        return "C", "通过样本已过期（有效通过稿子 %.2f）" % pass_eff
    if d["doc_pass"] >= 1 and d.get("doc_pass_ct_eff", 0) >= min_eff:
        if d.get("doc_pass_ct", 0) >= int(cfg.get("min_n_strong", 3)) \
                and d.get("doc_pass_ct_eff", 0) >= min_eff * int(cfg.get("min_n_strong", 3)):
            return "A", "%d 篇稿子，%d 篇通过（含前后对照），仅代表样本证据" % (n_docs, d["doc_pass"])
        return "A(单样本)", "仅 %d 篇有对照通过，量级与泛化未知" % d.get("doc_pass_ct", 0)
    if d["doc_pass"] >= 1:
        if d["doc_pass"] >= int(cfg.get("min_n_strong", 3)) \
                and pass_eff >= min_eff * int(cfg.get("min_n_strong", 3)):
            return "A(一次成型)", "%d 篇稿子，%d 篇通过，无充分前后对照证据" % (n_docs, d["doc_pass"])
        return "A(一次成型·单篇)", "仅 %d 篇通过，没有充分回溯验证" % d["doc_pass"]
    if d["best_gain"] and d["best_gain"] > 0:
        return "B", "有降幅（最好 %.1f 点），未通过" % (d["best_gain"] * 100)
    return "失败", "按配方做过，%d 篇全未通过" % n_docs


def op_winrate(rows, cfg, now):
    """算子胜率，贝叶斯平滑：先验 0.5，虚拟样本 4 条。样本少时自动向中间收缩。"""
    g = {}
    for r in rows:
        op = r["operator"]
        d = g.setdefault(op, {"w": 0.0, "t": 0.0, "n": 0})
        w = weight(r, cfg, now)
        d["t"] += w
        d["n"] += 1
        if r["accepted"]:
            d["w"] += w
    out = []
    for op, d in g.items():
        rate = (d["w"] + 0.5 * 4) / (d["t"] + 4)
        out.append({"op": op, "n": d["n"], "t": round(d["t"], 2),
                    "w": round(d["w"], 2), "rate": rate})
    return sorted(out, key=lambda x: -x["rate"])


# ---------------------------------------------------------------- 输出

def cmd_stats(args):
    cfg = load_config()
    rows = load_cases(cfg)
    now = datetime.now()
    if not rows:
        print("cases.jsonl 是空的。先用 kb.py record 记一条。")
        return
    passed = sum(1 for r in rows if r["accepted"])
    global_group = group_by(rows, lambda r: "all", cfg, now)["all"]
    docs = global_group["docs"]
    span = sorted([r["ts"] for r in rows if r["ts"]])
    print("=" * 76)
    print("知识库   %d 次送检 / %d 篇稿子 / 通过 %d 次" % (len(rows), len(docs), passed))
    print("时间跨度 %s → %s" % (span[0][:10] if span else "?", span[-1][:10] if span else "?"))
    print("有效样本 %.2f（按稿子计，半衰期 %d 天）"
          % (global_group["doc_eff"], cfg.get("half_life_days", 90)))
    print("=" * 76)

    for title, keyfn in (("按文体", lambda r: r["genre"]),
                         ("按生成方式", lambda r: r["method"])):
        print("\n%s" % title)
        print("  %-20s %5s %5s %7s %5s  %-12s %s"
              % ("", "稿子", "送检", "有效稿", "通过", "等级", "理由"))
        g = group_by(rows, keyfn, cfg, now)
        for k, d in sorted(g.items(), key=lambda kv: (-kv[1]["n_docs"], -kv[1]["n"])):
            if k in ("unknown", None):
                print("  %-20s %5d %5d %7s %5d  %-12s %s"
                      % ("(未归类)", d["n_docs"], d["n"], "-", d["doc_pass"],
                         "—", "不计入等级，补 genre 后重算"))
                continue
            gr, why = grade_of(d, cfg)
            print("  %-20s %5d %5d %7.2f %5d  %-12s %s"
                  % (k[:20], d["n_docs"], d["n"], d["doc_eff"], d["doc_pass"], gr, why))

    print("\n按算子（贝叶斯平滑，先验 0.5 / 虚拟 4 条）")
    print("  %-34s %4s %9s" % ("", "n", "胜率"))
    for o in op_winrate(rows, cfg, now):
        bar = "#" * int(o["rate"] * 20)
        print("  %-34s %4d %8.0f%% %s" % (o["op"][:34], o["n"], o["rate"] * 100, bar))


def cmd_grade(args):
    cfg = load_config()
    rows = load_cases(cfg)
    now = datetime.now()
    g = group_by(rows, lambda r: r["genre"], cfg, now)
    print("=" * 76)
    print("证据等级（由 cases.jsonl 计算，按稿子计数，日期 %s）" % now.strftime("%Y-%m-%d %H:%M"))
    print("=" * 76)
    print("%-14s %5s %5s %8s %6s  %-13s %s"
          % ("文体", "稿子", "送检", "有效稿", "通过", "等级", "理由"))
    print("-" * 76)
    for genre in cfg.get("genres", []):
        d = g.get(genre)
        if not d:
            print("%-14s %5d %5s %8s %6s  %-13s %s" % (genre, 0, "-", "-", 0, "C", "零实测"))
            continue
        gr, why = grade_of(d, cfg)
        print("%-14s %5d %5d %8.2f %6d  %-13s %s"
              % (genre, d["n_docs"], d["n"], d["doc_eff"], d["doc_pass"], gr, why))
    for k, d in g.items():
        if k in ("unknown", None) or k in cfg.get("genres", []):
            continue
        gr, why = grade_of(d, cfg)
        print("%-14s %5d %5d %8.2f %6d  %-13s %s"
              % (str(k)[:14], d["n_docs"], d["n"], d["doc_eff"], d["doc_pass"], gr, why))
    print("-" * 76)
    print("所有等级仅描述已有样本证据，不保证新稿或其他检测器的结果；单样本量级未知，B 报实际降幅，C 表示证据不足。")
    print("注意：同一篇稿子改十次送十次，是 1 篇稿子、10 次观测，不是 10 个样本。")


def render_auto(cfg, rows, now) -> str:
    lines = []
    lines.append("> 本区块由 `python scripts/kb.py render` 生成，**不要手改**。")
    lines.append("> 手改会被 `kb.py check` 发现。要改等级，改数据（`kb.py record`），不要改这里。")
    lines.append("")
    lines.append("<!-- snapshot-at: %s -->" % now.isoformat())
    lines.append("**数据截止**：%s　**送检** %d 次　**独立稿子** %d 篇　**半衰期** %d 天"
                 % (now.strftime("%Y-%m-%d %H:%M"), len(rows),
                    len({r["doc"] for r in rows if r.get("evidence_complete", True)}), cfg.get("half_life_days", 90)))
    lines.append("")
    lines.append("计数口径：**按稿子（doc）算，不按送检次数算。** 同一篇改十次送十次是 1 个样本、10 次观测。来源不完整的日志不计独立稿子等级。")
    lines.append("等级仅描述已有样本证据，不保证新稿、其他文体或其他检测器的结果；检测分数不等于写作质量。")
    lines.append("")
    lines.append("| 文体 | 稿子 | 送检 | 有效稿 | 通过 | 等级 | 依据 |")
    lines.append("|---|---|---|---|---|---|---|")
    g = group_by(rows, lambda r: r["genre"], cfg, now)
    for genre in cfg.get("genres", []):
        d = g.get(genre)
        if not d:
            lines.append("| %s | 0 | 0 | – | 0 | **C** | 零实测 |" % genre)
            continue
        gr, why = grade_of(d, cfg)
        lines.append("| %s | %d | %d | %.2f | %d | **%s** | %s |"
                     % (genre, d["n_docs"], d["n"], d["doc_eff"], d["doc_pass"], gr, why))
    lines.append("")
    lines.append("**按生成方式**")
    lines.append("")
    lines.append("| 方式 | 稿子 | 送检 | 有效稿 | 通过 | 等级 |")
    lines.append("|---|---|---|---|---|---|")
    gm = group_by(rows, lambda r: r["method"], cfg, now)
    for k, d in sorted(gm.items(), key=lambda kv: (-kv[1]["n_docs"], -kv[1]["n"])):
        gr, _ = grade_of(d, cfg)
        lines.append("| %s | %d | %d | %.2f | %d | %s |"
                     % (k, d["n_docs"], d["n"], d["doc_eff"], d["doc_pass"], gr))
    lines.append("")
    lines.append("**算子胜率**（贝叶斯平滑：先验 0.5，虚拟样本 4 条。样本少时自动向 50% 收缩）")
    lines.append("")
    lines.append("| 算子 | 记录 | 有效试验 | 胜率 |")
    lines.append("|---|---|---|---|")
    for o in op_winrate(rows, cfg, now):
        lines.append("| `%s` | %d | %.2f | %.0f%% |" % (o["op"], o["n"], o["t"], o["rate"] * 100))
    lines.append("")
    # 过期提醒
    stale = [r for r in rows if weight(r, cfg, now) < 0.5 and r["dt"]]
    if stale:
        lines.append("**过期提醒**：%d 条记录的权重已低于 0.5（超过一个半衰期）。"
                     "它们不会被删，但等级计算里已经打折。朱雀更新后，这些结论需要重验。" % len(stale))
        lines.append("")
    return "\n".join(lines)


def cmd_render(args):
    cfg = load_config()
    rows = load_cases(cfg)
    now = datetime.now()
    body = render_auto(cfg, rows, now)

    # 1) 独立文件
    header = "# 知识库自动统计\n\n这是从 `data/cases.jsonl` 算出来的，不是我写的。\n\n"
    with open(AUTO_MD, "w", encoding="utf-8") as f:
        f.write(header + body + "\n")
    print("写入 %s" % AUTO_MD)

    # 2) 同步 genre-matrix.md 里的自动区块
    if os.path.exists(MATRIX):
        with open(MATRIX, encoding="utf-8") as f:
            txt = f.read()
        if MARK_BEGIN in txt and MARK_END in txt:
            new = re.sub(
                re.escape(MARK_BEGIN) + r".*?" + re.escape(MARK_END),
                MARK_BEGIN + "\n" + body + "\n" + MARK_END,
                txt, flags=re.S)
            with open(MATRIX, "w", encoding="utf-8") as f:
                f.write(new)
            print("已同步 genre-matrix.md 的自动区块")
        else:
            print("genre-matrix.md 里没有自动区块标记，跳过（用 kb.py check 会提示怎么加）")


def cmd_check(args):
    cfg = load_config()
    rows = load_cases(cfg)
    now = datetime.now()
    problems, warns = [], []

    # 1) schema
    for r in rows:
        if r["schema"] < 2:
            warns.append("%s 是旧 schema（v%d），缺 engine/method 等字段。跑 kb.py migrate 补齐。"
                         % (r["id"], r["schema"]))

    # 2) 矛盾记录（accepted 已按 risk 派生，这里报的是数据本身存得不对）
    no_genre = []
    no_ts = []
    for r in rows:
        if r["conflict"]:
            warns.append("%s 存的 accepted=%s 与 risk=%.0f%% 不符。统计已按 risk 纠正为「%s」，"
                         "但建议修数据（早期 accepted 表示\"采纳算子\"，不是\"过检测\"）"
                         % (r["id"], r["accepted_raw"], (r["after"] or {}).get("risk", 0) * 100,
                            "通过" if r["accepted"] else "未通过"))
        if not r["genre"]:
            no_genre.append(r["id"])
        if not r["dt"]:
            no_ts.append(r["id"])
    if no_genre:
        warns.append("%d 条记录没有 genre（%s），不计入文体等级。"
                     "早期算子实验没记文体，属正常；新记录必须填 --genre。"
                     % (len(no_genre), ", ".join(no_genre)))
    if no_ts:
        warns.append("%d 条记录没有可解析的时间戳（%s），衰减按 0.5 处理"
                     % (len(no_ts), ", ".join(no_ts)))

    # 3) 自动区块是否与数据一致
    if os.path.exists(MATRIX):
        with open(MATRIX, encoding="utf-8") as f:
            txt = f.read()
        if MARK_BEGIN in txt and MARK_END in txt:
            cur = re.search(re.escape(MARK_BEGIN) + r"(.*?)" + re.escape(MARK_END), txt, re.S)
            cur_body = cur.group(1).strip() if cur else ""
            snapshot = re.search(r"<!-- snapshot-at: ([^>]+) -->", cur_body)
            legacy_time = re.search(r"\*\*数据截止\*\*：([0-9-]+ [0-9:]+)", cur_body)
            snapshot_now = now
            try:
                if snapshot:
                    snapshot_now = datetime.fromisoformat(snapshot.group(1).strip())
                elif legacy_time:
                    snapshot_now = datetime.fromisoformat(legacy_time.group(1))
                else:
                    warns.append("自动区块缺统计截止时间，请 render 更新快照。")
            except ValueError:
                problems.append("自动区块统计截止时间无效，请 render 更新快照。")
            fresh = render_auto(cfg, rows, snapshot_now).strip()
            # 按记录的统计时刻核对，避免时间衰减四舍五入造成假报警
            def rows_of(s):
                return [l for l in s.splitlines() if l.startswith("|")]
            if rows_of(cur_body) != rows_of(fresh):
                problems.append("genre-matrix.md 的自动区块和数据不一致（手工改过，或加了新记录没 render）。"
                                "跑 python scripts/kb.py render")
        else:
            warns.append("genre-matrix.md 没有自动区块标记。在第一节插入两行：\n    %s\n    %s"
                         % (MARK_BEGIN, MARK_END))

    # 4) 可疑的"实测"表述（历史上踩过的坑：把外部说法写成实测）
    for fn in os.listdir(REFS):
        if not fn.endswith(".md"):
            continue
        p = os.path.join(REFS, fn)
        with open(p, encoding="utf-8") as f:
            for i, line in enumerate(f, 1):
                if "实测" in line and ("降" in line or "提升" in line) \
                        and re.search(r"\d+\s*[–\-~]\s*\d+\s*个?百分点", line):
                    warns.append("%s:%d 出现\"实测…N–M 个百分点\"，确认这条降幅有对应记录：\n    %s"
                                 % (fn, i, line.strip()[:90]))

    print("=" * 62)
    print("知识库体检   %d 条记录" % len(rows))
    print("=" * 62)
    if not problems and not warns:
        print("干净。")
    for p in problems:
        print("  [问题] %s" % p)
    for w in warns:
        print("  [提醒] %s" % w)
    print("-" * 62)
    print("问题 %d / 提醒 %d" % (len(problems), len(warns)))
    return 1 if problems else 0


def cmd_record(args):
    cfg = load_config()
    before = None
    after = {"risk": args.risk}
    if args.conf is not None:
        after["conf"] = args.conf
    if args.human is not None:
        after["human"] = args.human
    elif args.risk is not None:
        after["human"] = round(1 - args.risk, 4)
    if args.before_risk is not None:
        before = {"risk": args.before_risk}
        if args.before_conf is not None:
            before["conf"] = args.before_conf

    rec = {
        "doc": args.doc,
        "schema": 2,
        "ts": args.ts or datetime.now().strftime("%Y-%m-%dT%H:%M"),
        "genre": args.genre,
        "kind": args.kind,
        "chars": args.chars,
        "operator": args.operator,
        "method": args.method,
        "before": before,
        "after": after,
        "gain": round(before["risk"] - after["risk"], 4) if before else None,
        "engine": cfg.get("engine", "zhuque"),
        "engine_ver": cfg.get("engine_label", ""),
        "note": args.note or "",
    }
    try:
        rec = append_case(rec, cfg=cfg)
    except ValueError as exc:
        print("记录无效：%s" % exc)
        return 2
    print("已记录 %s：%s / %s / risk %.1f%%%s"
          % (rec["id"], rec["genre"], rec["method"], (args.risk or 0) * 100,
             "  通过" if rec["accepted"] else ""))
    print("下一步：python scripts/kb.py render   # 让等级表跟上")


def cmd_migrate(args):
    cfg = load_config()
    if not os.path.exists(CASES):
        print("没有 cases.jsonl")
        return
    backup = CASES.replace(".jsonl", ".v1.bak.jsonl")
    if not os.path.exists(backup):
        with open(CASES, encoding="utf-8") as f:
            raw = f.read()
        with open(backup, "w", encoding="utf-8") as f:
            f.write(raw)
        print("备份 → %s" % backup)
    rows = load_cases(cfg)
    n = 0
    with open(CASES, "w", encoding="utf-8") as f:
        for i, r in enumerate(rows):
            rec = dict(r["_raw"])
            rec.setdefault("id", "legacy-%02d" % i)
            rec["schema"] = 2
            rec.setdefault("engine", cfg.get("engine", "zhuque"))
            rec["engine_ver"] = rec.get("engine_ver") or cfg.get("engine_label", "")
            rec["method"] = r["method"]
            if not rec.get("genre"):
                rec["genre"] = None
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
    print("已补齐 %d 条到 schema v2（数据没删，只加字段）" % n)


def main():
    ap = argparse.ArgumentParser(description="技能知识库引擎")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("stats", help="全局统计")
    sub.add_parser("grade", help="证据等级")
    sub.add_parser("render", help="重新生成自动区块")
    sub.add_parser("check", help="一致性校验")
    sub.add_parser("migrate", help="旧记录补齐到 schema v2")

    r = sub.add_parser("record", help="追加一条送检记录")
    r.add_argument("--doc", required=True,
                   help="稿子标识。同一篇稿子的多次送检必须用同一个 doc，否则会被算成多个样本")
    r.add_argument("--genre", required=True)
    r.add_argument("--kind", default="longform", choices=["longform", "shortform", "unknown"])
    r.add_argument("--method", default="one_shot", choices=["one_shot", "iteration",
                                                            "backtranslate", "skeleton_rebuild",
                                                            "unknown"])
    r.add_argument("--operator", default="unknown")
    r.add_argument("--ts", default=None,
                   help="历史记录的时间，格式 2026-11-13T21:00。补录老数据时用，默认现在")
    r.add_argument("--chars", type=int, default=0)
    r.add_argument("--risk", type=float, required=True, help="综合风险，0-1")
    r.add_argument("--conf", type=float, default=None, help="整体置信度，0-1")
    r.add_argument("--human", type=float, default=None, help="人工占比，0-1")
    r.add_argument("--before-risk", type=float, default=None)
    r.add_argument("--before-conf", type=float, default=None)
    r.add_argument("--accepted", action="store_true")
    r.add_argument("--note", default="")

    args = ap.parse_args()
    if not args.cmd:
        ap.print_help()
        return
    fn = {"stats": cmd_stats, "grade": cmd_grade, "render": cmd_render,
          "check": cmd_check, "record": cmd_record, "migrate": cmd_migrate}[args.cmd]
    sys.exit(fn(args) or 0)


if __name__ == "__main__":
    main()
