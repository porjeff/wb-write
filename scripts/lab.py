#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lab —— 朱雀检测的校准与经验层（其他脚本 import 这个）。

设计目的：让技能能"随检测器更新自己调整"。
- probes.json   固定探针集，用来探测朱雀本身有没有变（版本漂移）
- strategies.json 变异算子库 + 实测胜率，决定候选生成的优先级
- cases.jsonl   每一次"改了什么 → 分数怎么变"的经验流水，只追加
- cache.json    引擎标签 + 文本哈希 → 有期限的检测观测，同版本短期复用，漂移后失效

CLI:
    python scripts/lab.py calibrate            # 跑探针，对比基线，报漂移
    python scripts/lab.py calibrate --init     # 首次建立基线
    python scripts/lab.py stats                # 算子胜率排行榜 + 经验统计
    python scripts/lab.py check 文稿.txt        # 单篇判定（带 conf 解读）
    python scripts/lab.py clear-cache
"""

import argparse
import hashlib
import io
import json
import os
import sys
import time

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
DATA_DIR = os.path.join(SKILL_DIR, "data")
STRATEGIES_PATH = os.path.join(DATA_DIR, "strategies.json")
PROBES_PATH = os.path.join(DATA_DIR, "probes.json")
CASES_PATH = os.path.join(DATA_DIR, "cases.jsonl")
CACHE_PATH = os.path.join(DATA_DIR, "cache.json")

sys.path.insert(0, HERE)
import zhuque as Z  # noqa: E402
import kb  # noqa: E402

# 贝叶斯平滑强度：先验相当于 k 次虚拟试验，数据越多先验影响越小
PRIOR_WEIGHT = 4


# ---------------- 基础 IO ----------------

def _ensure_dir():
    os.makedirs(DATA_DIR, exist_ok=True)


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    _ensure_dir()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_strategies():
    return load_json(STRATEGIES_PATH, {"version": 1, "operators": [], "thresholds": {}})


def save_strategies(s):
    s["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    save_json(STRATEGIES_PATH, s)


def thresholds():
    t = load_strategies().get("thresholds") or {}
    return {
        "risk_pass": t.get("risk_pass", 0.20),
        "conf_pass": t.get("conf_pass", 0.20),
        "conf_border": t.get("conf_border", 0.40),
        "accept_min_gain": t.get("accept_min_gain", 0.04),
    }


# ---------------- 判定与打分 ----------------

def verdict(risk, conf, chars=None):
    """按当前阈值分类观测，长文沿用历史样本的较宽 conf 档。

    分类用于比较当前检测结果，不证明稳定性、写作质量或新稿通过概率。
    """
    th = thresholds()
    if risk >= th["risk_pass"]:
        return "fail"
    if conf < th["conf_pass"]:
        return "pass"
    if chars and chars >= 300 and conf < 0.50:
        return "pass_long"
    return "edge"


def verdict_label(v):
    return {"pass": "本次观测达阈值", "pass_long": "本次长文观测达阈值", "edge": "本次置信度边缘", "fail": "本次未达阈值"}[v]


def is_done(v):
    return v in ("pass", "pass_long")


def conf_band(conf):
    if conf < 0.10:
        return "本次 conf <10%"
    if conf < 0.20:
        return "本次 conf <20%"
    if conf < 0.40:
        return "本次 conf 20%–40%"
    if conf < 0.60:
        return "本次 conf 40%–60%"
    return "本次 conf ≥60%"


def loss(risk, conf):
    """越小越好。risk 主导，超出 conf_pass 的部分按 0.6 权重折算成惩罚。
    这样 0%/5% 明显优于 0%/45%，而 30%/10% 不会因 conf 低被当成好结果。"""
    th = thresholds()
    return risk + max(0.0, conf - th["conf_pass"]) * 0.6


# ---------------- 检测 + 缓存 ----------------

def _cache_load():
    return load_json(CACHE_PATH, {})


def _cache_save(c):
    save_json(CACHE_PATH, c)


def text_hash(text):
    return hashlib.sha1(text.strip().encode("utf-8")).hexdigest()[:16]


def detect(text, key, rep=1, use_cache=True, verbose=False):
    """返回统一结构：{risk, conf, chars, segments, cached}。
    失败返回 {"error": ...}。rep>1 时取最差（保守）。"""
    text = (text or "").strip()
    if not text:
        return {"error": "文本为空"}

    cfg = kb.load_config()
    scope = [cfg.get("engine", "zhuque"), cfg.get("engine_label", "")]
    h = hashlib.sha256(json.dumps([scope, text], ensure_ascii=False).encode("utf-8")).hexdigest()
    ttl = float(cfg.get("cache_ttl_seconds", 86400))
    now = time.time()
    stored = _cache_load() if use_cache else {}
    # 旧格式没有引擎范围和观测时间，不能沿用。
    cache = stored.get("entries", {}) if stored.get("schema") == 2 else {}
    entry = cache.get(h)
    if use_cache and rep == 1 and entry and entry.get("scope") == scope \
            and isinstance(entry.get("observed_at"), (int, float)) \
            and 0 <= now - entry["observed_at"] < ttl:
        c = dict(entry["result"])
        c["cached"] = True
        return c

    rs, cs, segs, err = [], [], [], None
    for _ in range(max(1, rep)):
        s = Z.detect(text, key, verbose=False)
        if "error" in s:
            err = s["error"]
            break
        rs.append(float(s["综合风险占比"]))
        cs.append(float(s["整体置信度"]))
        if not segs:
            segs = s.get("segments") or []
    if err:
        return {"error": err}

    out = {
        "risk": max(rs),
        "conf": max(cs),
        "chars": len(text),
        "segments": segs,
        "cached": False,
    }
    if use_cache and rep == 1:
        cache[h] = {"scope": scope, "observed_at": now,
                    "result": {k: out[k] for k in ("risk", "conf", "chars", "segments")}}
        # 只保留最近 4000 条，防止无限膨胀。
        if len(cache) > 4000:
            for k in sorted(cache, key=lambda k: cache[k].get("observed_at", 0))[:len(cache) - 4000]:
                cache.pop(k, None)
        _cache_save({"schema": 2, "entries": cache})
    if verbose:
        print(f"  {out['chars']:5d}字  风险{out['risk']*100:5.1f}% "
              f"conf{out['conf']*100:5.1f}%  {verdict(out['risk'], out['conf'], out['chars'])}")
    return out


# ---------------- 经验记录 ----------------

def log_case(record):
    """旧调用兼容入口：保留未知来源，统一校验，不凭空生成稿子身份。"""
    _ensure_dir()
    return kb.append_case(record, path=CASES_PATH, allow_incomplete=True)


def load_cases():
    if not os.path.exists(CASES_PATH):
        return []
    out = []
    with open(CASES_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out


def update_operator(op_id, before, after):
    """把一次"用了某个算子，分数从 before 变成 after"记进策略库。"""
    s = load_strategies()
    for op in s.get("operators", []):
        if op["id"] != op_id:
            continue
        win = loss(after["risk"], after["conf"]) < loss(before["risk"], before["conf"])
        op["trials"] = int(op.get("trials", 0)) + 1
        op["wins"] = int(op.get("wins", 0)) + (1 if win else 0)
        # 增量平均，避免存全量历史
        n = op["trials"]
        op["delta_risk"] = round(
            float(op.get("delta_risk", 0.0)) * (n - 1) / n + (after["risk"] - before["risk"]) / n, 4)
        op["delta_conf"] = round(
            float(op.get("delta_conf", 0.0)) * (n - 1) / n + (after["conf"] - before["conf"]) / n, 4)
        save_strategies(s)
        return win
    return None


def win_rate(op):
    """贝叶斯平滑后的胜率。初始等于 prior，数据多了向实测收敛。"""
    prior = float(op.get("prior", 0.2))
    trials = int(op.get("trials", 0))
    wins = int(op.get("wins", 0))
    return (wins + prior * PRIOR_WEIGHT) / (trials + PRIOR_WEIGHT)


def ranked_operators(only_enabled=True):
    ops = [o for o in load_strategies().get("operators", []) if o.get("enabled", True) or not only_enabled]
    return sorted(ops, key=lambda o: -win_rate(o))


# ---------------- 校准 ----------------

def _probe_text(p):
    if p.get("file"):
        path = p["file"] if os.path.isabs(p["file"]) else os.path.join(SKILL_DIR, p["file"])
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as f:
            return f.read()
    return p.get("text")


def calibrate(init=False, rep=1):
    key, src = Z.load_key()
    if not key:
        print("未配置朱雀密钥，无法校准。先运行 python scripts/zhuque.py --setup")
        return 2

    data = load_json(PROBES_PATH, {"probes": []})
    probes = data.get("probes", [])
    print(f"探针校准（密钥来源：{src}）\n" + "=" * 64)
    print(f"{'探针':<16}{'类型':<7}{'字数':>5}{'风险':>8}{'conf':>8}  {'对照':<18}判定")

    drift, observations, failed = [], [], []
    for p in probes:
        text = _probe_text(p)
        if not text:
            print(f"{p['id']:<16}{p['kind']:<7}  文件缺失：{p.get('file')}")
            failed.append(p["id"])
            continue
        r = detect(text, key, rep=rep, use_cache=False)
        if "error" in r:
            print(f"{p['id']:<16}{p['kind']:<7}  ERR {r['error']}")
            failed.append(p["id"])
            continue

        observations.append({"id": p["id"], "risk": r["risk"], "conf": r["conf"], "chars": r["chars"]})
        base = p.get("baseline")
        if base is None:
            mark = "（建立基线）" if init else "（无基线）"
            if not init:
                drift.append(p["id"])
        else:
            dr = r["risk"] - base["risk"]
            dc = r["conf"] - base["conf"]
            flipped = verdict(r["risk"], r["conf"], r["chars"]) != verdict(base["risk"], base["conf"], base.get("chars", r["chars"]))
            if flipped:
                mark = f"判定改变 {dr*100:+.0f}/{dc*100:+.0f}"
                drift.append(p["id"])
            elif abs(dr) >= 0.15 or abs(dc) >= 0.15:
                mark = f"~ 分数漂移 {dr*100:+.0f}/{dc*100:+.0f}"
                drift.append(p["id"])
            else:
                mark = f"稳定 {dr*100:+.0f}/{dc*100:+.0f}"

        if init:
            p["baseline"] = {"risk": r["risk"], "conf": r["conf"], "chars": r["chars"],
                             "at": time.strftime("%Y-%m-%dT%H:%M:%S")}

        v = verdict(r["risk"], r["conf"], r["chars"])
        flag = verdict_label(v)
        print(f"{p['id']:<16}{p['kind']:<7}{r['chars']:>5}{r['risk']*100:>7.0f}%"
              f"{r['conf']*100:>7.1f}%  {mark:<18}{flag} {conf_band(r['conf'])}")

    data["probes"] = probes
    data["last_attempted_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    data["last_observations"] = observations
    data["last_calibration"] = {"expected": len(probes), "succeeded": len(observations), "failed": failed}
    if observations:
        data["last_calibrated_at"] = data["last_attempted_at"]
    save_json(PROBES_PATH, data)

    # 指纹来自本次成功观测；部分探针失败时不能与全量均值直接比较。
    obs = observations
    fingerprint_drift = False
    if obs:
        fp = {
            "n": len(obs),
            "probe_ids": sorted(o["id"] for o in obs),
            "complete": not failed and len(obs) == len(probes),
            "mean_risk": round(sum(o["risk"] for o in obs) / len(obs), 4),
            "mean_conf": round(sum(o["conf"] for o in obs) / len(obs), 4),
        }
        s = load_strategies()
        old_fp = (s.get("detector") or {}).get("fingerprint")
        s["detector"] = s.get("detector") or {}
        s["detector"]["fingerprint"] = fp
        s["detector"]["calibrated_at"] = data["last_calibrated_at"]
        comparable = old_fp and old_fp.get("probe_ids") == fp["probe_ids"]
        if comparable and (abs(old_fp.get("mean_risk", 0) - fp["mean_risk"]) >= 0.10
                           or abs(old_fp.get("mean_conf", 0) - fp["mean_conf"]) >= 0.10):
            fingerprint_drift = True
            s["detector"]["drift_note"] = (
                f"检测器指纹变化：mean_risk {old_fp.get('mean_risk')}→{fp['mean_risk']}，"
                f"mean_conf {old_fp.get('mean_conf')}→{fp['mean_conf']}")
        save_strategies(s)

    print("=" * 64)
    if drift or fingerprint_drift:
        _cache_save({})
        print(f"观测发生变化：{', '.join(drift) if drift else '指纹均值变化'}；旧检测缓存已清空。")
        print("检测器行为可能变化，需复验已有经验；本次分数不能保证新稿结果。")
    if failed or not observations:
        print(f"校准不完整：成功 {len(observations)}/{len(probes)}，无法判断全部探针稳定。")
        return 1
    if init:
        print("已用本次成功观测建立基线，仍需后续独立稿子复验。")
    elif not drift and not fingerprint_drift:
        print("本次探针与基线未见明显漂移，仅代表当前探针集。")
    return 0


def decay(factor=0.5):
    """检测器变了就把历史胜率打折，让先验重新起作用（避免旧经验锁死搜索）。"""
    s = load_strategies()
    for op in s.get("operators", []):
        op["trials"] = int(round(int(op.get("trials", 0)) * factor))
        op["wins"] = int(round(int(op.get("wins", 0)) * factor))
    save_strategies(s)
    print(f"✓ 已把全部算子的 trials/wins 乘以 {factor}，历史经验权重降低，先验重新生效。")


# ---------------- CLI ----------------

def cmd_stats():
    s = load_strategies()
    det = s.get("detector") or {}
    print("算子胜率排行（贝叶斯平滑，prior 权重 %d）" % PRIOR_WEIGHT)
    print("=" * 78)
    print(f"{'算子':<24}{'胜率':>7}{'试验':>6}{'胜':>5}{'Δ风险':>9}{'Δconf':>9}  依据")
    for op in ranked_operators():
        print(f"{op['id']:<24}{win_rate(op)*100:>6.0f}%{int(op.get('trials',0)):>6}"
              f"{int(op.get('wins',0)):>5}{op.get('delta_risk',0)*100:>+8.0f}%"
              f"{op.get('delta_conf',0)*100:>+8.0f}%  {op.get('basis','')[:22]}")
    print("=" * 78)

    cases = load_cases()
    if not cases:
        print("经验库为空。跑 evolve 或 screen 后会自动积累。")
    else:
        kinds = {}
        for c in cases:
            kinds[c.get("kind", "?")] = kinds.get(c.get("kind", "?"), 0) + 1
        pass_risk = float(kb.load_config().get("pass_risk", 0.2))
        normalized = [kb.normalize(c, i, pass_risk) for i, c in enumerate(cases)]
        wins = sum(1 for c in normalized if c["accepted"])
        print(f"经验库：{len(cases)} 条  " + "  ".join(f"{k}:{v}" for k, v in kinds.items()))
        print(f"  检测阈值通过 {wins} 次，占观测 {wins/len(cases)*100:.0f}%；不代表新稿通过率。")
        last = cases[-5:]
        print("  最近 5 条：")
        for c in last:
            passed = kb.normalize(c, 0, pass_risk)["accepted"]
            b, a = c.get("before") or {}, c.get("after") or {}
            print(f"    [{c.get('kind','?')}] {c.get('operator','-'):<22} "
                  f"{b.get('risk',0)*100:.0f}%/{b.get('conf',0)*100:.0f}% → "
                  f"{a.get('risk',0)*100:.0f}%/{a.get('conf',0)*100:.0f}% "
                  f"{'本次达阈值' if passed else '本次未达阈值'}")

    if det.get("fingerprint"):
        print(f"\n检测器指纹：{det['fingerprint']}  校准于 {det.get('calibrated_at')}")
    if det.get("drift_note"):
        print(f"⚠ 漂移记录：{det['drift_note']}")


def cmd_check(path):
    key, src = Z.load_key()
    if not key:
        print("未配置朱雀密钥")
        return 2
    text = open(path, encoding="utf-8").read() if os.path.exists(path) else path
    r = detect(text, key, rep=1, use_cache=False)
    if "error" in r:
        print("检测失败：", r["error"])
        return 1
    v = verdict(r["risk"], r["conf"], r["chars"])
    print(f"{r['chars']} 字  风险 {r['risk']*100:.1f}%  conf {r['conf']*100:.1f}%")
    print(f"判定：{v}（{verdict_label(v)}）   置信度档：{conf_band(r['conf'])}")
    print("仅为本次检测观测，不保证新稿结果，也不代表写作质量。")
    print(f"综合损失值：{loss(r['risk'], r['conf']):.3f}（越小越好，用于和别的版本比）")
    segs = r.get("segments") or []
    risky = [x for x in segs if x.get("label") in (1, 2)]
    if risky:
        print(f"\n高风险段 {len(risky)}/{len(segs)}：")
        for x in sorted(risky, key=lambda y: -float(y.get("conf", 0)))[:6]:
            t = str(x.get("text", "")).replace("\n", " ")[:50]
            print(f"  [{float(x.get('conf',0))*100:.0f}%] {t}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="朱雀检测校准与经验层")
    sub = ap.add_subparsers(dest="cmd")

    p1 = sub.add_parser("calibrate", help="跑探针校准")
    p1.add_argument("--init", action="store_true", help="建立基线（首次）")
    p1.add_argument("--rep", type=int, default=1)

    p2 = sub.add_parser("stats", help="算子胜率与经验统计")
    p2.add_argument("--decay", action="store_true", help="把历史胜率打折")

    p3 = sub.add_parser("check", help="单篇判定")
    p3.add_argument("target")

    sub.add_parser("clear-cache", help="清空检测缓存")

    args = ap.parse_args()
    if args.cmd == "calibrate":
        return calibrate(init=args.init, rep=args.rep)
    if args.cmd == "stats":
        if args.decay:
            decay()
        cmd_stats()
        return 0
    if args.cmd == "check":
        return cmd_check(args.target)
    if args.cmd == "clear-cache":
        save_json(CACHE_PATH, {})
        print("缓存已清空")
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
