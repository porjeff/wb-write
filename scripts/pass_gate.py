#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""过检门禁：把「能不能交付」变成可复核的判定。

两条线，缺一不可：

  结构线  不回收的支线（岔开）条数与占比、解释句、结尾升华、对话格式、篇幅
  证据线  同一份正文的真实检测结果，且提交哈希与当前文件逐字一致

只有证据线能判 pass。结构线再漂亮，没有哈希一致的检测结果，也只能算 candidate。
这不是保守，是唯一能兑现「必过」的地方：判定来自实测，不来自文风推测。

用法：
  python scripts/pass_gate.py 稿子.txt --genre narrative
  python scripts/pass_gate.py 稿子.txt --outline 结构.json --genre narrative
  python scripts/pass_gate.py 稿子.txt --proof-dir . --name 稿子-v2 --threshold 0.5
  python scripts/pass_gate.py 稿子.txt --json

结构清单（--outline，推荐）：
  {
    "main": "配门禁卡失败的经过",
    "digressions": [
      {"text": "塑料凳上垫着前几天的报纸", "chars": 30, "payoff": null},
      {"text": "老板接电话说老家孩子上学", "chars": 45, "payoff": null}
    ]
  }
  payoff 为 null 表示这条支线在后文没有回收——这正是要计数的部分。

退出码：0 可交付 / 1 需返修 / 2 输入或证据有问题
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

HAN = re.compile(r"[\u4e00-\u9fff]")
SENT_SPLIT = re.compile(r"[。！？!?\n]+")
EXPLAIN = re.compile(
    r"因为|所以|因此|由此|从而|可见|这意味着|这说明|也就是说|换句话说|"
    r"原因在于|原因是|值得注意的是|本质上|前提是|取决于|并不等于|"
    r"相比之下|反过来|恰恰|不难看出|归根|说到底|总之|综上|"
    r"前者|后者|一方面|另一方面"
)
CLOSURE = re.compile(
    r"总之|所以|说到底|归根|值得|这才是|不难看出|由此可见|希望|建议|结论|"
    r"都值得|不能混|要回到|前提是|答案是|才算"
)
# 无 --outline 时的启发式：只报候选，不下强判定
DIG_ACTOR = re.compile(
    r"(?:一个|有个|过来个|楼上下来|楼下上来|隔壁|旁边|门口|后面|前面|这时)"
    r"[^，。；]{0,12}(?:人|老太太|老头|大爷|大妈|大姐|师傅|邻居|客户|同事|店员)"
)
DIG_MOVE = re.compile(
    r"手机响了|接起来|接了个电话|先去|没接着|顺口|临走|正好|碰见|"
    r"插了一句|岔开|停了一下|放下手里的|转头去|起身去|让.{0,4}先进"
)
DIG_OBJECT = re.compile(
    r"(?:旁边|边上|墙角|桌上|凳面|盒里|袋里|车斗|台阶)[^，。；]{0,18}"
    r"(?:放着|搁着|还剩|落了灰|锈在一起|卷起来|磨白|撕掉|没盖章|没还)"
)

THRESHOLDS = {
    "min_chars": 700,
    "min_unresolved": 4,
    "min_digression_ratio": 0.15,
    "max_explain": 0.04,
}


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def sentences(text: str) -> list[str]:
    return [s.strip() for s in SENT_SPLIT.split(text) if HAN.search(s)]


SPEECH_TURN = re.compile(
    r"(?:他|她|我|你|对方|老板|师傅|组长|行政|我妈|我姑|老陈|徒弟)"
    r"(?:说|问|答|应|回|接|嘟囔|补)"
)
QUOTED_TURN = re.compile(r"(?:说|问|答|应|回|接|嘟囔|补)[：:]?[“「\"]")


def structural(text: str, outline: dict | None) -> dict:
    chars = len(text)
    han = len(HAN.findall(text))
    sents = sentences(text) or [""]
    paras = [p.strip() for p in text.split("\n") if p.strip()]

    explain = sum(bool(EXPLAIN.search(s)) for s in sents) / len(sents)
    turns = len(SPEECH_TURN.findall(text))
    quoted_turns = len(QUOTED_TURN.findall(text))
    quoted_ratio = (quoted_turns / turns) if turns else None
    last = sents[-1]
    closure = bool(CLOSURE.search(last))

    cand = []
    for i, p in enumerate(paras):
        if len(HAN.findall(p)) < 12:
            continue
        hit = []
        if DIG_ACTOR.search(p):
            hit.append("新角色")
        if DIG_MOVE.search(p):
            hit.append("岔开动作")
        if DIG_OBJECT.search(p):
            hit.append("闲置物件")
        if hit:
            cand.append({"para": i + 1, "kinds": hit, "text": p[:38]})

    out = {
        "chars": chars,
        "han": han,
        "paras": len(paras),
        "sentences": len(sents),
        "explain_ratio": round(explain, 4),
        "dialogue_sentences": turns,
        "quoted_dialogue_ratio": round(quoted_ratio, 3) if quoted_ratio is not None else None,
        "closure": closure,
        "closure_text": last[:40],
        "digression_candidates": cand,
        "outline": None,
        "structure_ready": None,
        "problems": [],
    }

    if outline:
        digs = outline.get("digressions") or []
        unresolved = [d for d in digs if not d.get("payoff")]
        dchars = sum(int(d.get("chars") or 0) for d in digs)
        ratio = dchars / chars if chars else 0.0
        out["outline"] = {
            "main": outline.get("main", ""),
            "digressions": len(digs),
            "unresolved": len(unresolved),
            "digression_chars": dchars,
            "digression_ratio": round(ratio, 3),
        }
        problems = []
        if chars < THRESHOLDS["min_chars"]:
            problems.append("篇幅 %d 字，低于 %d；支线要长在正文里，不能靠提纲" %
                            (chars, THRESHOLDS["min_chars"]))
        if len(unresolved) < THRESHOLDS["min_unresolved"]:
            problems.append("不回收支线 %d 条，少于 %d 条" %
                            (len(unresolved), THRESHOLDS["min_unresolved"]))
        if ratio < THRESHOLDS["min_digression_ratio"]:
            problems.append("支线占比 %.1f%%，低于 %.0f%%" %
                            (ratio * 100, THRESHOLDS["min_digression_ratio"] * 100))
        if explain > THRESHOLDS["max_explain"]:
            problems.append("解释句 %.1f%%，超过 %.0f%%；把「因为/这说明」改成动作" %
                            (explain * 100, THRESHOLDS["max_explain"] * 100))
        if closure:
            problems.append("结尾落在评价句：「%s」；改回物件或动作" % last[:24])
        if turns and quoted_ratio and quoted_ratio > 0.5:
            problems.append("过半对话带引号（%.0f%%）；主线对话改成白描" %
                            (quoted_ratio * 100))
        out["problems"] = problems
        out["structure_ready"] = not problems
    else:
        if explain > THRESHOLDS["max_explain"]:
            out["problems"].append("解释句 %.1f%%，偏高" % (explain * 100))
        if closure:
            out["problems"].append("结尾落在评价句：「%s」" % last[:24])
        if len(cand) < THRESHOLDS["min_unresolved"]:
            out["problems"].append(
                "启发式只找到 %d 处候选，仅作提示；支线计数必须用 --outline 标注" %
                len(cand))
    return out


def load_proof(proof_dir: Path, name: str) -> dict:
    res_p = proof_dir / f"{name}-朱雀结果.json"
    call_p = proof_dir / f"{name}-朱雀调用记录.json"
    if not res_p.exists() or not call_p.exists():
        raise FileNotFoundError("缺少 %s 或 %s" % (res_p.name, call_p.name))
    res = json.loads(res_p.read_text(encoding="utf-8"))
    call = json.loads(call_p.read_text(encoding="utf-8"))
    return {
        "risk": res.get("综合风险占比"),
        "conf": res.get("整体置信度"),
        "human": res.get("人工占比"),
        "sha256": call.get("submitted_sha256"),
        "chars": call.get("submitted_chars"),
        "at": call.get("completed_at"),
        "endpoint": call.get("endpoint"),
        "piece": call.get("piece"),
    }


def judge(st: dict, proof: dict | None, threshold: float) -> tuple[str, list[str]]:
    notes = []
    if proof is None:
        notes.append("未提供同版检测证据：结构可通过，但不得标记为已过检")
        return "UNVERIFIED", notes
    if proof["risk"] is None:
        notes.append("检测结果里没有「综合风险占比」")
        return "UNVERIFIED", notes
    if proof["sha256"] != st["sha256"]:
        notes.append("检测哈希与当前正文不一致：这份结果不属于这一版")
        return "UNVERIFIED", notes
    if proof["chars"] != st["chars"]:
        notes.append("提交字数 %s 与当前 %d 不一致" % (proof["chars"], st["chars"]))
        return "UNVERIFIED", notes
    if proof["risk"] <= threshold:
        notes.append("risk %.4f ≤ 阈值 %.2f，判定来自同版实测" % (proof["risk"], threshold))
        return "DELIVER", notes
    notes.append("risk %.4f > 阈值 %.2f；换骨架重写或回译后重新送检" %
                 (proof["risk"], threshold))
    return "REVISE", notes


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="过检门禁：结构线 + 哈希绑定的实测证据线",
        epilog="没有 --proof-dir 时只做结构体检，结果不构成过检结论。",
    )
    ap.add_argument("file", help="正文文件")
    ap.add_argument("--outline", help="结构清单 JSON（推荐，支线可精确计数）")
    ap.add_argument("--proof-dir", help="存放 <name>-朱雀结果.json 与调用记录的目录")
    ap.add_argument("--name", help="检测记录前缀")
    ap.add_argument("--threshold", type=float, default=0.5, help="可交付的 risk 上限，默认 0.5")
    ap.add_argument("--genre", default="", help="文体，仅用于输出标注")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)

    path = Path(args.file)
    if not path.exists():
        print("找不到文件：%s" % path, file=sys.stderr)
        return 2
    text = read_text(path)
    if not text:
        print("文件是空的", file=sys.stderr)
        return 2

    outline = None
    if args.outline:
        op = Path(args.outline)
        if not op.exists():
            print("找不到结构清单：%s" % op, file=sys.stderr)
            return 2
        outline = json.loads(op.read_text(encoding="utf-8"))

    st = structural(text, outline)
    st["sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    st["file"] = str(path)
    st["genre"] = args.genre

    proof = None
    if args.proof_dir or args.name:
        if not (args.proof_dir and args.name):
            print("--proof-dir 与 --name 必须同时给出", file=sys.stderr)
            return 2
        try:
            proof = load_proof(Path(args.proof_dir), args.name)
        except (FileNotFoundError, json.JSONDecodeError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
    st["proof"] = proof

    verdict, notes = judge(st, proof, args.threshold)
    st["verdict"] = verdict
    st["notes"] = notes

    if args.json:
        print(json.dumps(st, ensure_ascii=False, indent=2))
    else:
        print("文件      %s%s" % (path.name, "  [%s]" % args.genre if args.genre else ""))
        print("正文      %d 字符 / %d 汉字 / %d 段 / %d 句" %
              (st["chars"], st["han"], st["paras"], st["sentences"]))
        print("解释句    %.1f%%（上限 %.0f%%）" % (st["explain_ratio"] * 100,
                                              THRESHOLDS["max_explain"] * 100))
        if st["dialogue_sentences"]:
            print("对话      %d 句，其中带引号 %s" %
                  (st["dialogue_sentences"],
                   "%.0f%%" % (st["quoted_dialogue_ratio"] * 100)
                   if st["quoted_dialogue_ratio"] is not None else "—"))
        print("结尾      %s「%s」" % ("评价句" if st["closure"] else "非评价句",
                                  st["closure_text"]))
        if st["outline"]:
            o = st["outline"]
            print("支线      %d 条 / 不回收 %d 条 / 占 %.1f%%（%d 字）" %
                  (o["digressions"], o["unresolved"], o["digression_ratio"] * 100,
                   o["digression_chars"]))
        else:
            print("支线      未标注；启发式候选 %d 处" % len(st["digression_candidates"]))
            for c in st["digression_candidates"][:6]:
                print("          p%-3d %s  %s" % (c["para"], "/".join(c["kinds"]), c["text"]))
        if st["structure_ready"] is None:
            print("结构      未判定（需 --outline 才能计数支线）")
        else:
            print("结构      %s" % ("可写" if st["structure_ready"] else "偏薄"))
        for p in st["problems"]:
            print("          - %s" % p)
        if proof:
            print("实测      risk %.4f / conf %.4f / %s" %
                  (proof["risk"] if proof["risk"] is not None else -1,
                   proof["conf"] if proof["conf"] is not None else -1,
                   proof["at"] or ""))
            print("哈希      %s…%s" % (st["sha256"][:12],
                                   "一致" if proof["sha256"] == st["sha256"] else "不一致"))
        print("结论      %s" % verdict)
        for n in notes:
            print("          %s" % n)
        if verdict == "DELIVER":
            print("\n可以交付。别再加形容词，别补总结句——改一个字都要重新送检。")
        elif verdict == "REVISE":
            print("\n不能交付。按顺序试：删解释句 → 加不回收支线 → 换骨架 → 回译核对。")
        else:
            print("\n不能声称过检。先送同版检测，拿到哈希一致的结果再判。")

    return 0 if verdict == "DELIVER" else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    sys.exit(main())
