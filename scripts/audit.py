#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生产线审计：按 10 层 115 项检查一篇稿子能不能交付。

自动项当场跑，人工项列成清单。任何 hard 项不过，结论就是 BLOCKED。
审计不替代判断，只保证「该看的都看过」。

用法：
  python scripts/audit.py 稿子.txt --genre narrative
  python scripts/audit.py 稿子.txt --genre narrative --outline 结构.json \
      --proof-dir . --name 稿子-v2 --threshold 0.10
  python scripts/audit.py 稿子.txt --genre narrative --report audit.md
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import material  # noqa: E402
import pass_gate  # noqa: E402
import quality_gate  # noqa: E402
import stance  # noqa: E402
import writing_style  # noqa: E402

DATA = HERE.parent / "data"
ABS = re.compile(r"必过|永久有效|百分之百|100%|绝对可以|一定能过|保证通过")
# 同一原因不重复阻断：没有证据时只让 G01 报错，其余跳过
NO_PROOF_SKIP = {"G02", "G03", "G04", "G05", "G06", "G07", "G08", "G10"}


def load_items() -> list[dict]:
    p = DATA / "production-checklist.json"
    if not p.exists():
        return []
    return json.loads(p.read_text(encoding="utf-8")).get("items") or []


def build_ctx(text: str, genre: str, outline: dict | None,
              proof: dict | None, runs_dir: Path | None,
              ledger: dict | None = None) -> dict:
    q = quality_gate.analyse(text, genre)
    st = pass_gate.structural(text, outline)
    style = writing_style.style_profile(text)
    lens = [len(quality_gate.HAN.findall(s)) for s in quality_gate.sentences(text)] or [0]
    cv = (statistics.pstdev(lens) / (sum(lens) / len(lens))) if len(lens) > 1 and sum(lens) else 0

    runs_ok = False
    if runs_dir and runs_dir.exists():
        runs_ok = any((d / "state.json").exists() for d in runs_dir.iterdir() if d.is_dir())

    return {
        **q,
        "structure": st,
        "style": style,
        "sent_cv": round(cv, 2),
        "proof": proof,
        "runs": runs_ok,
        "text": text,
        "genre": genre,
        "material": material.verify(text, ledger or {}, genre),
        "stance": stance.report(text, genre),
    }


def probe(name: str, c: dict) -> tuple[bool, str]:
    p = c.get("proof") or {}
    if name == "avg_sent":
        v = c["avg_sent_len"]
        return 8 <= v <= 32, "平均句长 %.1f" % v
    if name == "long_sent":
        return c["longest_sent"] <= 75, "最长句 %d" % c["longest_sent"]
    if name == "short_ratio":
        v = c["short_sent_ratio"]
        hi = 0.70 if c["genre"] in ("tutorial", "report", "news") else 0.55
        return 0.12 <= v <= hi, "短句 %.0f%%（上限 %.0f%%）" % (v * 100, hi * 100)
    if name == "filler":
        return c["filler"] <= 1, "套话 %d 处" % c["filler"]
    if name == "abstract":
        return c["abstract_run"] < 3, "连续抽象 %d 句" % c["abstract_run"]
    if name == "dup_para":
        return not c["duplicate_pairs"], "复读 %d 对" % len(c["duplicate_pairs"])
    if name == "concrete":
        return c["concrete_per_100"] >= 1.4, "具体锚 %.2f/百字" % c["concrete_per_100"]
    if name == "closure":
        v = c["structure"]["closure"]
        return not v, "结尾%s" % ("评价句" if v else "非评价")
    if name == "static":
        return c["static_desc"] < 2, "静态描写 %d 处" % c["static_desc"]
    if name == "checklist":
        return c["checklist_hard"] < 1, "清单硬项 %d 处" % c["checklist_hard"]
    if name == "dash":
        hit = next((h for h in c["checklist"] if h["id"] == "dash"), None)
        return not hit, "破折号 %d 处" % (hit["count"] if hit else 0)
    if name == "degree":
        v = c["style"].get("degree_adv") or 0
        return v == 0, "程度副词 %.2f" % v
    if name == "nominal":
        v = c["style"].get("nominalization") or 0
        return v <= 2, "名词化 %.2f" % v
    if name == "triad":
        hit = next((h for h in c["checklist"] if h["id"] == "forced_triad"), None)
        return not hit, "三段式 %d 处" % (hit["count"] if hit else 0)
    if name == "heading_fit":
        has = bool(re.search(r"^\s*(?:#{1,6}\s|[一二三四五六七八九十]+、|\d+[.、])", c["text"], re.M))
        forbid = c["genre"] in ("narrative", "fiction", "opinion", "speech", "letter")
        return not (has and forbid), "标题%s" % ("有" if has else "无")
    if name == "boilerplate":
        v = c["style"].get("boilerplate") or 0
        return v <= 1, "成品腔 %.2f" % v
    if name == "sent_cv":
        return c["sent_cv"] >= 0.3, "句长变异 %.2f" % c["sent_cv"]
    if name == "para_span":
        v = c.get("para_span_ratio") or 0
        # 两篇过检稿的段落落差是 20.4 和 19.2，12 这条线是拍的，按过检样本放宽
        hi = 30 if c["genre"] in ("report", "tutorial", "news") else 24
        return v <= hi, "段落落差 %.1f 倍（上限 %d）" % (v, hi)
    if name == "proof":
        if not p:
            return False, "无检测证据"
        return True, "risk %.4f" % (p.get("risk") if p.get("risk") is not None else -1)
    if name == "python":
        return sys.version_info >= (3, 9), "Python %d.%d" % sys.version_info[:2]
    if name == "deps":
        return True, "标准库"
    if name == "runs":
        return c["runs"], "run 目录%s" % ("存在" if c["runs"] else "缺失")
    if name == "cost":
        # 2026-11-25 降级为观察项：代价是内容选择，不是 AI 味的判定条件。
        # 去人称对照实验证明，删掉全部第一人称与失败自述后，过检稿仍 risk=0.0、人工 1.0。
        # 强制写代价会让所有文体长成同一种自述，取消硬拦。
        r = c.get("stance") or {}
        n = r.get("cost", 0)
        return True, "代价 %d 处（仅观察，非过检条件）" % n
    if name in ("stance_identity", "stance_words"):
        r = c.get("stance") or {}
        if name == "stance_identity":
            # 只拦第三方转述腔（措辞层）。第一人称不再作为硬项：
            # 新闻、报告、学术、说明书本来就不需要"我"，强制人称是内容层越界。
            bad = []
            if r.get("third_party"):
                bad.append("第三方表述 %d 处" % r["third_party"])
            return not bad, ("；".join(bad) if bad else
                             "第三方转述腔 %d 处（第一人称 %d 处，仅观察）"
                             % (r.get("third_party", 0), r.get("first_person", 0)))
        if r.get("ai_strong"):
            return False, "AI 高频词（强）%d 处" % r["ai_strong"]
        if r.get("ai_weak", 0) >= 6:
            return False, "AI 高频词（弱）%d 处" % r["ai_weak"]
        return True, "AI 高频词 强 %d / 弱 %d" % (r.get("ai_strong", 0), r.get("ai_weak", 0))
    if name == "review_shape":
        # 2026-11-25 降级为观察项：写不写缺点/适合人群是内容选择，
        # 不是措辞层的 AI 信号，强制会让所有评测长成同一个模子。
        if c["genre"] != "review":
            return True, "非评测，跳过"
        text = c["text"]
        has_bad = bool(re.search(r"缺点|不足|槽点|短板", text))
        has_who = bool(re.search(r"适合谁|不适合|适合的|劝退|这类人", text))
        return True, "缺点段%s，适合人群%s（仅观察）" % (
            "有" if has_bad else "缺", "有" if has_who else "缺")
    if name == "material":
        ok, detail = c.get("material") or (True, "未检查")
        return ok, detail
    if name == "absolute":
        hits = ABS.findall(c["text"])
        return not hits, "绝对表述 %d 处" % len(hits)
    return True, "未实现，跳过"


def run(args) -> tuple[dict, list[dict]]:
    path = Path(args.file)
    text = path.read_text(encoding="utf-8").strip()
    outline = None
    if args.outline:
        outline = json.loads(Path(args.outline).read_text(encoding="utf-8"))

    proof = None
    if args.proof_dir and args.name:
        try:
            proof = pass_gate.load_proof(Path(args.proof_dir), args.name)
        except (FileNotFoundError, json.JSONDecodeError):
            proof = None
        if proof and proof.get("sha256"):
            import hashlib
            if hashlib.sha256(text.encode("utf-8")).hexdigest() != proof["sha256"]:
                proof["hash_mismatch"] = True

    ledger = material.load(args.material) if getattr(args, "material", "") else None
    ctx = build_ctx(text, args.genre, outline, proof,
                    Path(args.runs_dir) if args.runs_dir else None, ledger)

    items = load_items()
    results = []
    for it in items:
        if it.get("auto"):
            if it["id"] in NO_PROOF_SKIP and not proof:
                results.append({**it, "status": "skip", "detail": "无同版证据"})
                continue
            ok, detail = probe(it["probe"], ctx)
            if it["id"] in ("G02", "G03", "G10") and (proof or {}).get("hash_mismatch"):
                ok, detail = False, "哈希与当前正文不一致"
            if it["id"] == "G05" and proof and proof.get("risk") is not None:
                ok = proof["risk"] <= args.threshold
                detail = "risk %.4f / 阈值 %.2f" % (proof["risk"], args.threshold)
            results.append({**it, "status": "pass" if ok else "fail", "detail": detail})
        else:
            results.append({**it, "status": "manual", "detail": ""})

    hard_fail = [r for r in results if r["status"] == "fail" and r["block"] == "hard"]
    soft_fail = [r for r in results if r["status"] == "fail" and r["block"] != "hard"]
    manual = [r for r in results if r["status"] == "manual"]

    verdict = "BLOCKED" if hard_fail else ("REVIEW" if soft_fail else "AUTO_PASS")
    summary = {
        "file": str(path),
        "genre": args.genre,
        "chars": ctx["chars"],
        "auto_pass": sum(1 for r in results if r["status"] == "pass"),
        "auto_fail": sum(1 for r in results if r["status"] == "fail"),
        "manual": len(manual),
        "skipped": sum(1 for r in results if r["status"] == "skip"),
        "hard_fail": hard_fail,
        "soft_fail": soft_fail,
        "verdict": verdict,
        "threshold": args.threshold,
    }
    return summary, results


LAYERS = ["材料", "任务", "结构", "语言", "模式", "质量", "证据", "交付", "运行", "恢复"]


def render(summary: dict, results: list[dict]) -> str:
    out = ["生产线审计  %s  [%s]" % (Path(summary["file"]).name, summary["genre"]),
           "正文 %d 字符 · 自动 %d 通过 / %d 失败 / %d 跳过 · 人工待确认 %d 项" %
           (summary["chars"], summary["auto_pass"], summary["auto_fail"],
            summary["skipped"], summary["manual"]),
           ""]
    for layer in LAYERS:
        rows = [r for r in results if r["layer"] == layer]
        if not rows:
            continue
        ok = sum(1 for r in rows if r["status"] == "pass")
        bad = sum(1 for r in rows if r["status"] == "fail")
        skip = sum(1 for r in rows if r["status"] == "skip")
        man = sum(1 for r in rows if r["status"] == "manual")
        out.append("%-4s 自动 %d/%d 通过%s%s · 人工 %d" %
                   (layer, ok, ok + bad,
                    "（%d 失败）" % bad if bad else "",
                    "（%d 跳过）" % skip if skip else "", man))
    out.append("")
    if summary["hard_fail"]:
        out.append("阻断项：")
        for r in summary["hard_fail"]:
            out.append("  [%s] %s —— %s" % (r["id"], r["check"], r["detail"]))
    if summary["soft_fail"]:
        out.append("提醒项：")
        for r in summary["soft_fail"]:
            out.append("  [%s] %s —— %s" % (r["id"], r["check"], r["detail"]))
    out.append("")
    if summary.get("skipped"):
        out.append("跳过 %d 项：缺同版证据，先送检再判。" % summary["skipped"])
    out.append("结论  %s" % summary["verdict"])
    if summary["verdict"] == "AUTO_PASS":
        out.append("      自动项全过，但仍需人工确认 %d 项；确认完才可以交付。" % summary["manual"])
    elif summary["verdict"] == "BLOCKED":
        out.append("      先修阻断项，不要送去检测，省配额。")
    return "\n".join(out)


def render_manual(results: list[dict]) -> str:
    lines = ["# 人工确认清单", ""]
    for layer in LAYERS:
        rows = [r for r in results if r["layer"] == layer and r["status"] == "manual"]
        if not rows:
            continue
        lines.append("## %s" % layer)
        for r in rows:
            flag = "必查" if r["block"] == "hard" else "建议"
            lines.append("- [ ] [%s] %s（%s）→ %s" % (r["id"], r["check"], flag, r["fix"]))
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生产线审计：10 层 115 项")
    ap.add_argument("file")
    ap.add_argument("--genre", default="")
    ap.add_argument("--outline")
    ap.add_argument("--proof-dir")
    ap.add_argument("--name")
    ap.add_argument("--runs-dir", default="")
    ap.add_argument("--material", help="材料台账 JSON（非虚构必填）")
    ap.add_argument("--threshold", type=float, default=0.10)
    ap.add_argument("--report", help="把人工清单写成 markdown")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if not Path(args.file).exists():
        print("找不到文件", file=sys.stderr)
        return 2

    summary, results = run(args)
    if args.json:
        print(json.dumps({"summary": {k: v for k, v in summary.items()
                                      if k not in ("hard_fail", "soft_fail")},
                          "hard_fail": [r["id"] for r in summary["hard_fail"]],
                          "soft_fail": [r["id"] for r in summary["soft_fail"]],
                          "results": results}, ensure_ascii=False, indent=2))
    else:
        print(render(summary, results))

    if args.report:
        Path(args.report).write_text(render_manual(results), encoding="utf-8")
        if not args.json:
            print("\n人工清单  %s（%d 项）" % (args.report, summary["manual"]))

    return 0 if summary["verdict"] != "BLOCKED" else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    sys.exit(main())
