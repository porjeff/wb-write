#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""特征画像：从低风险稿提取写作特征，生成「生成约束卡」。

和检测相反：检测是写完判，这里是写之前给约束。
输入几篇已验证的低风险稿，输出一份可以直接交给 AI 的写作 brief。

用法：
  python scripts/profile.py extract 稿1.txt 稿2.txt --out profile.json
  python scripts/profile.py brief profile.json --topic 楼道鞋柜 --genre narrative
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

import pass_gate  # noqa: E402
import quality_gate  # noqa: E402
import writing_style  # noqa: E402

KEYS = ["chars", "paras", "avg_sent_len", "longest_sent", "short_sent_ratio",
        "dialogue_ratio", "concrete_per_100", "time_per_100", "explain_ratio",
        "abstract_ratio", "attitude", "static_desc", "idle_line"]

SPEECH = re.compile(
    r"^(?:他|她|我|你|对方|老板|师傅|组长|行政|我妈|我姑|老陈|徒弟|老太太|邻居|同事|小刘|小斌)"
    r"(?:说|问|答|应|回|接)")
TIME = re.compile(
    r"那天|后来|第二天|第三天|到月底|过完年|三月份|五月|上个月|上礼拜|上周|当天|"
    r"中午|下午|晚上|回去的路上|出门的时候|这次|第一次|第二次|第三次|有一回|有天|"
    r"昨天|今天|早上|傍晚|先|再|然后|接着")


def dialogue_ratio(text: str) -> float:
    sents = quality_gate.sentences(text)
    n = len(sents) or 1
    return round(sum(1 for s in sents if SPEECH.search(s)) / n, 3)


def time_density(text: str) -> float:
    han = len(quality_gate.HAN.findall(text)) or 1
    return round(100 * len(TIME.findall(text)) / han, 2)


def abstract_ratio(text: str) -> float:
    sents = quality_gate.sentences(text)
    n = len(sents) or 1
    return round(sum(1 for s in sents if quality_gate.ABSTRACT.search(s)) / n, 3)


def measure(path: Path) -> dict:
    text = path.read_text(encoding="utf-8").strip()
    q = quality_gate.analyse(text)
    s = writing_style.style_profile(text)
    st = pass_gate.structural(text, None)
    return {
        "file": path.name,
        "chars": q["chars"],
        "paras": q["paras"],
        "avg_sent_len": q["avg_sent_len"],
        "longest_sent": q["longest_sent"],
        "short_sent_ratio": q["short_sent_ratio"],
        "dialogue_ratio": dialogue_ratio(text),
        "concrete_per_100": q["concrete_per_100"],
        "time_per_100": time_density(text),
        "explain_ratio": st["explain_ratio"],
        "abstract_ratio": abstract_ratio(text),
        "attitude": q["attitude"],
        "static_desc": q["static_desc"],
        "idle_line": s.get("idle_line", 0) or 0,
    }


def agg(rows: list[dict]) -> dict:
    out = {}
    for k in KEYS:
        vals = [r[k] for r in rows]
        out[k] = {
            "min": round(min(vals), 3),
            "median": round(statistics.median(vals), 3),
            "max": round(max(vals), 3),
        }
    return out


def cmd_extract(args) -> int:
    paths = [Path(p) for p in args.files]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        print("找不到：%s" % "、".join(missing), file=sys.stderr)
        return 2
    rows = [measure(p) for p in paths]
    profile = {
        "version": "1.0.0",
        "sources": [{"file": r["file"], "chars": r["chars"]} for r in rows],
        "features": agg(rows),
        "raw": rows,
    }
    out = Path(args.out)
    out.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    print("画像  %s（%d 篇）" % (out, len(rows)))
    for k in KEYS:
        f = profile["features"][k]
        print("  %-18s %.3f - %.3f（中位 %.3f）" % (k, f["min"], f["max"], f["median"]))
    return 0


def pct(x: float) -> str:
    return "%.0f%%" % (x * 100)


def cmd_brief(args) -> int:
    d = json.loads(Path(args.profile).read_text(encoding="utf-8"))
    f = d["features"]
    lo = lambda k: f[k]["min"]
    hi = lambda k: f[k]["max"]

    lines = []
    lines.append("# 写作约束卡")
    lines.append("")
    if args.topic:
        lines.append("题目：%s" % args.topic)
    lines.append("文体：%s" % args.genre)
    lines.append("")
    lines.append("按下面的范围写，不要超出，也不要刻意贴边。")
    lines.append("")
    lines.append("## 篇幅与段落")
    lines.append("")
    lines.append("- 全文 %d-%d 字符（参考中位 %d）" % (lo("chars"), hi("chars"), f["chars"]["median"]))
    lines.append("- 段落 %d-%d 段，每段 1-2 句" % (lo("paras"), hi("paras")))
    lines.append("")
    lines.append("## 句子")
    lines.append("")
    lines.append("- 平均句长 %.0f-%.0f 汉字，最长不超过 %d" %
                 (lo("avg_sent_len"), hi("avg_sent_len"), hi("longest_sent")))
    lines.append("- 短句（≤10 汉字）占 %s-%s" % (pct(lo("short_sent_ratio")), pct(hi("short_sent_ratio"))))
    lines.append("")
    lines.append("## 具体性")
    lines.append("")
    lines.append("- 数字与专名每百字 %.1f-%.1f 个" % (lo("concrete_per_100"), hi("concrete_per_100")))
    lines.append("- 时间锚每百字 %.1f-%.1f 个" % (lo("time_per_100"), hi("time_per_100")))
    lines.append("- 对话占句数 %s-%s，用「他说／我说」推进，不加引号" %
                 (pct(lo("dialogue_ratio")), pct(hi("dialogue_ratio"))))
    lines.append("")
    lines.append("## 硬性禁止")
    lines.append("")
    lines.append("- 解释句 %s：不要「因为／所以／因此／这说明」" % pct(hi("explain_ratio")))
    lines.append("- 抽象句 %s：不要「应该／往往／大多数人／一般来说」" % pct(hi("abstract_ratio")))
    lines.append("- 静态描写最多 %d 处：不要「有股味／泛着／仿佛」" % int(hi("static_desc")))
    lines.append("")
    lines.append("## 结构")
    lines.append("")
    lines.append("- 开头：一个动作或一个时间点，不写背景")
    lines.append("- 结尾：停在最后出现的物件或动作上，不回扣、不升华")
    lines.append("- 段间不要均匀，长短交错，允许一句成段")
    lines.append("- 闲笔（不带主张、不推事的短动作句）占 %.0f%%-%.0f%%" %
                 (lo("idle_line"), hi("idle_line")))
    if args.genre in ("narrative", "fiction", "opinion", "speech", "letter"):
        lines.append("- 叙述者要有态度：开头带一句情绪，对人有称呼")
    lines.append("")
    lines.append("## 叙述技术")
    lines.append("")
    lines.append("- 他者原话：直接写他说的话，不要全转述；他者原话占对话的一半以上")
    lines.append("- 信息落差：允许答非所问、答一半、不回答，不要每问必答")
    lines.append("- 未闭合：文末留一件没交代完的事，不解释、不回收")
    lines.append("- 细节选择：至少三成细节与主线无关（天气、别家的声音、手上的东西）")
    lines.append("- 叙述距离：写动作和原话，不写「我感到」「我意识到」「我明白」")
    lines.append("- 时间处理：按发生顺序写，不用「后来」「平时」把过程压成概述")
    lines.append("- 视角：至少一处写他者在做什么，而不只是我看到了什么")
    lines.append("")
    lines.append("## 写完自查（只查不改）")
    lines.append("")
    lines.append("- 上面每个范围是否都在界内，超了就重写那一段，不要整篇重来")
    lines.append("- 有没有为了凑数加的东西，有就删")
    text = "\n".join(lines)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print("约束卡  %s" % args.out)
    else:
        print(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="从低风险稿提取特征，生成写作约束卡")
    sub = ap.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("extract", help="提取特征")
    e.add_argument("files", nargs="+")
    e.add_argument("--out", default="profile.json")
    e.set_defaults(func=cmd_extract)

    b = sub.add_parser("brief", help="生成写作约束卡")
    b.add_argument("profile")
    b.add_argument("--topic", default="")
    b.add_argument("--genre", default="narrative")
    b.add_argument("--out")
    b.set_defaults(func=cmd_brief)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    sys.exit(main())
