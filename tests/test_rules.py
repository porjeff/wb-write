#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""锁住动态规则引擎的边界：任何文体都不套同一套规则。

核心断言是「差异」：同一篇稿换 genre，启停维度必须变；教程/报告/学术
不得被叙事的「少讲道理、不收束」规则改写。反馈学习只改证据权重，
不改功能保护，也不承诺过检。
"""

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import rules  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("%s %s%s" % ("ok  " if cond else "FAIL", name,
                       ("  " + detail) if detail and not cond else ""))


SAMPLE = os.path.join(ROOT, "data", "detector-rules.json")

SCENE = """周六早上七点半，我妈先把电风扇拎下楼，靠在墙边。
我跟着搬两个纸箱，塞在楼梯底下。
他说：“要，纸一块二。”
我妈说：“昨天不是一块四？”
他说：“昨天是昨天。”
女的把秤放下，没接话。
王师傅把豆浆放到台阶上，接了过去。
他没说话，把风扇抱起来放到三轮车上。
台阶上还剩一圈胶带。风把它吹到台阶下面去了。"""

STATIC_TEXT = """楼道口堆了六个纸箱，最上面那个没封，露出一摞旧书。
三轮车停在单元门左边，车斗里压着两捆纸板。
矮桌翻过来靠在墙边，桌腿朝上。
铁盒子放在桌上，盖子开着。
屏幕上是一排按钮，旁边搁着两个空瓶子。
窗口里挂着一张通知，目录塞在抽屉里。"""


def main():
    cfg = rules.load_rules(SAMPLE)
    dims = cfg["dimensions"]
    genres = cfg["genre_profiles"]
    check("9 个底层维度齐全", len(dims) == 9, str(list(dims)))
    check("13 个文体 profile 齐全", len(genres) == 13, str(list(genres)))
    check("每个维度都有证据与方向",
          all(d.get("evidence") and d.get("direction") for d in dims.values()))
    check("机制层记录 7 条观测结论", len(cfg["mechanism"]) == 7)
    check("全局禁止动作存在", len(cfg["forbidden_edits"]) >= 6)

    prof = rules.profile(SCENE)
    for key in ("telling", "static_setup", "unique_reference", "other_reaction",
                "time_anchor", "abstract_ratio", "sentence_len", "length", "closure"):
        check("画像含 %s" % key, key in prof)

    nar = rules.effective_rules(cfg, "narrative", "firsthand", prof)
    tut = rules.effective_rules(cfg, "tutorial", "product_facts", prof)
    aca = rules.effective_rules(cfg, "academic", "product_facts", prof)
    no = rules.effective_rules(cfg, "report", "none", prof)

    def active(card):
        return {r["dim"] for r in card["active_dimensions"]}

    def disabled(card):
        return {r["dim"] for r in card["disabled_dimensions"]}

    check("叙事启用讲述与收束维度",
          {"telling", "closure"} <= active(nar), str(active(nar)))
    check("教程禁用讲述维度", "telling" in disabled(tut))
    check("教程禁用收束维度（完整结论是功能）", "closure" in disabled(tut))
    check("教程禁用他者反应（不编造人物）", "other_reaction" in disabled(tut))
    check("学术禁用讲述与收束", {"telling", "closure"} <= disabled(aca))
    check("学术仍保留唯一指称", "unique_reference" in active(aca))
    check("不同文体规则卡不同", active(nar) != active(tut) != active(aca))
    check("禁用维度都写明理由",
          all(r["reason"] for r in tut["disabled_dimensions"]))
    check("功能保护写入规则卡", any("步骤" in p for p in tut["protect"]))
    check("规则卡不预测分数", "不预测检测分数" in nar["caveat"])
    check("教程不因材料类型恢复讲述门禁",
          "telling" not in active(tut))
    check("无材料路线权重归零且无模板",
          no["status"] == "no_route" and "归零" in no["reason"], str(no))
    check("custom 要求先确认体例",
          rules.effective_rules(cfg, "custom", "firsthand", prof)["needs_confirmation"])

    nar_first = {r["dim"]: r["weight"] for r in nar["active_dimensions"]}
    nar_prod = {r["dim"]: r["weight"] for r in
                rules.effective_rules(cfg, "narrative", "product_facts", prof)["active_dimensions"]}
    check("材料改变权重（他者反应在 product_facts 下降）",
          nar_prod["other_reaction"] < nar_first["other_reaction"],
          "%s vs %s" % (nar_prod["other_reaction"], nar_first["other_reaction"]))
    check("材料改变权重（唯一指称在 firsthand 更高）",
          nar_first["unique_reference"] > nar_prod["unique_reference"])

    s_static = rules.static_ratio(STATIC_TEXT)
    s_scene = rules.static_ratio(SCENE)
    check("静态铺陈指标有区分度", s_static > s_scene + 10,
          "静态 %.1f vs 场景 %.1f" % (s_static, s_scene))
    check("静态铺陈标明是启发式而非引擎判据",
          "启发式" in dims["static_setup"]["note"] and
          dims["static_setup"]["signal"] == "rules.static_ratio")

    # CLI：JSON 可机读、矩阵 13 行、无材料路线
    script = os.path.join(ROOT, "scripts", "rules.py")
    tmp = os.path.join(HERE, "_rules_tmp.txt")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(SCENE)
        out = subprocess.run([sys.executable, script, "diagnose", tmp,
                              "--genre", "tutorial", "--material", "product_facts", "--json"],
                             capture_output=True, text=True, encoding="utf-8")
        card = json.loads(out.stdout)
        check("CLI diagnose --json 可机读", card["genre"] == "tutorial")
        check("CLI 规则卡含禁用维度", bool(card["disabled_dimensions"]))
        mat = subprocess.run([sys.executable, script, "matrix", "--json"],
                             capture_output=True, text=True, encoding="utf-8")
        matrix = json.loads(mat.stdout)
        check("CLI matrix 覆盖 13 文体", len(matrix) == 13, str(len(matrix)))
        check("CLI matrix 记录启用/禁用",
              all("enabled" in matrix[g][d] for g in matrix for d in matrix[g]))
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)

    # 反馈学习：临时文件，不污染本地观测库
    with tempfile.TemporaryDirectory() as td:
        obs = os.path.join(td, "obs.jsonl")
        rj = os.path.join(td, "rules.json")
        old_obs, old_rules = rules.OBS_PATH, rules.RULES_PATH
        rules.OBS_PATH, rules.RULES_PATH = obs, rj
        try:
            docs = [
                ("d1", "narrative", 0.10, 2.0),
                ("d2", "narrative", 0.20, 1.0),
                ("d3", "narrative", 0.30, 3.0),
                ("d4", "narrative", 0.95, 90.0),
            ]
            for doc, genre, risk, telling in docs:
                with open(os.path.join(td, "piece.txt"), "w", encoding="utf-8") as f:
                    f.write(SCENE)
                args = type("A", (), {"doc": doc, "genre": genre, "material": "firsthand",
                                     "risk": risk, "conf": 0.6, "human": 1 - risk,
                                     "engine_ver": "test", "file": os.path.join(td, "piece.txt")})()
                row = rules.observe(args, cfg)
                row["metrics"]["telling"] = telling
                # 覆写该行，模拟不同文本快照
                lines = open(obs, encoding="utf-8").read().strip().split("\n")
                lines[-1] = json.dumps(row, ensure_ascii=False)
                open(obs, "w", encoding="utf-8").write("\n".join(lines) + "\n")

            def add(doc, risk, telling):
                with open(os.path.join(td, "piece.txt"), "w", encoding="utf-8") as f:
                    f.write(SCENE)
                args = type("A", (), {"doc": doc, "genre": "narrative",
                                     "material": "firsthand", "risk": risk,
                                     "conf": 0.6, "human": 1 - risk,
                                     "engine_ver": "test",
                                     "file": os.path.join(td, "piece.txt")})()
                row = rules.observe(args, cfg)
                row["metrics"]["telling"] = telling
                lines = open(obs, encoding="utf-8").read().strip().split("\n")
                lines[-1] = json.dumps(row, ensure_ascii=False)
                open(obs, "w", encoding="utf-8").write("\n".join(lines) + "\n")

            learned = rules.learn(cfg, apply_changes=False)
            check("learn 统计独立样本数", learned["independent_docs"] == 4,
                  str(learned["independent_docs"]))
            check("≥3 独立低风险样本才产生区间",
                  "narrative" in learned["genres"], str(list(learned["genres"])))
            check("learn 默认不写回规则库", not os.path.exists(rj))
            nr = learned["genres"]["narrative"]["telling"]
            check("低风险区间来自样本", nr["low"] == 1.0 and nr["high"] == 3.0, str(nr))
            check("与高风险样本不重叠时不标 unstable", not nr["unstable"], str(nr))

            # 冲突证据：高风险样本落进低风险区间 -> unstable
            add("d5", 0.99, 2.0)
            learned2 = rules.learn(cfg, apply_changes=False)
            nr2 = learned2["genres"]["narrative"]["telling"]
            check("证据冲突时标 unstable", nr2["unstable"], str(nr2))
            check("冲突样本数被记录", nr2["conflicting_high_samples"] == 1, str(nr2))
            rules.learn(cfg, apply_changes=True)
            written = json.load(open(rj, encoding="utf-8"))
            check("--apply 不写入 unstable 维度",
                  "telling" not in written["learning"]["learned"].get("narrative", {}),
                  str(written["learning"]["learned"].get("narrative", {})))

            # 同一 doc 多版只算一个独立样本
            add("d1", 0.99, 0.0)
            check("同一 doc 多版只算一个独立样本",
                  len(rules.load_observations()) == 5,
                  str(len(rules.load_observations())))
            check("--apply 记录冲突证据",
                  "telling" in written["learning"].get("conflicts", {}).get("narrative", {}),
                  str(written["learning"].get("conflicts", {})))
        finally:
            rules.OBS_PATH, rules.RULES_PATH = old_obs, old_rules

    # 冲突证据让对应维度降权，且只影响该文体
    clean = json.loads(json.dumps(cfg))
    clean["learning"]["conflicts"] = {}
    conflicted = json.loads(json.dumps(cfg))
    conflicted["learning"]["conflicts"] = {
        "narrative": {"telling": {"conflicting_high_samples": 1, "low_risk_docs": 3}},
    }
    w_clean = next(r["weight"] for r in
                   rules.effective_rules(clean, "narrative", "firsthand", prof)["active_dimensions"]
                   if r["dim"] == "telling")
    w_conf = next(r["weight"] for r in
                  rules.effective_rules(conflicted, "narrative", "firsthand", prof)["active_dimensions"]
                  if r["dim"] == "telling")
    check("证据冲突使该维度降权", w_conf < w_clean, "%s vs %s" % (w_conf, w_clean))
    check("冲突状态写进规则卡",
          any(r["evidence_status"] == "conflicted" for r in
              rules.effective_rules(conflicted, "narrative", "firsthand", prof)["active_dimensions"]))
    tut_conf = rules.effective_rules(conflicted, "tutorial", "firsthand", prof)
    check("冲突按文体隔离，不误伤教程",
          all(r["evidence_status"] != "conflicted" for r in tut_conf["active_dimensions"]))

    print("\n%d passed, %d failed" % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
