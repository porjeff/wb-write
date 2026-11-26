#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""材料台账：非虚构不许编人、编话、编事故。

台账是一份 JSON，把正文里每一句「谁说了什么」和每一句直接引语列出来，
逐条填出处。填不出处，就说明这句是编的，删掉。

审计拿台账核对正文：正文里有、台账里没有的，直接阻断。

用法：
  python scripts/material.py init 稿子.txt --genre explainer   # 生成待核台账
  python scripts/material.py check 稿子.txt --ledger 台账.json  # 核对
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

NONFICTION = ("explainer", "tutorial", "opinion", "review",
              "marketing", "news", "report", "academic")

QUOTE_RE = re.compile(r"[“「『]([^”」』\n]{1,160})[”」』]")
# 只认「有人说话」的句法位置：代词/人名 + 说话动词，或 人名 + 说/问 + 标点。
# 「说明文」「问题」「讲一件事」不算，否则误报压不住。
SPEECH_RE = re.compile(
    r"(?:我|你|他|她|它|我们|你们|他们)(?:说|问|答|回|喊|嚷|讲)"
    # 「对X来说」「据说」「也就是说」「疑问」是固定结构，不是有人在说话。
    r"|([\u4e00-\u9fa5]{2,3})(?<![来看听据按也是疑])(?:说|问|答|喊)(?=[，。！？：、\s「“])")
SENT_RE = re.compile(r"[^。！？\n]+[。！？]?")
TODO = "待填"


def norm(s: str) -> str:
    return re.sub(r"[\s，。！？、；：,.!?;:\"'“”「」『』]", "", s)


def scan(text: str) -> dict:
    """找出所有含说话动作的句子，和所有直接引语。

    引号里的两三个字（「可能」「赋能」）是在提词，不是在引话，不当引语。
    """
    speech = []
    for sent in SENT_RE.findall(text):
        s = sent.strip()
        if len(s) < 3 or not SPEECH_RE.search(s):
            continue
        speech.append(s)
    quotes = []
    for q in QUOTE_RE.findall(text):
        q = q.strip()
        if len(re.findall(r"[\u4e00-\u9fff]", q)) >= 8:
            quotes.append(q)
    return {"speech": speech, "quotes": quotes}


def load(path: str | Path) -> dict:
    p = Path(path)
    if not p.exists():
        return {}
    d = json.loads(p.read_text(encoding="utf-8"))
    for k in ("speech", "quotes", "facts"):
        d.setdefault(k, [])
    return d


def _entries(raw) -> dict[str, str]:
    """台账条目可以是字符串，也可以是 {text, source}。"""
    out = {}
    for item in raw or []:
        if isinstance(item, str):
            out[norm(item)] = TODO
        else:
            out[norm(item.get("text", ""))] = item.get("source") or TODO
    return out


def verify(text: str, ledger: dict, genre: str = "") -> tuple[bool, str]:
    """非虚构核对台账；虚构/叙事不管。"""
    if genre not in NONFICTION:
        return True, "非虚构检查跳过（%s）" % (genre or "未标文体")
    if not ledger:
        return False, "非虚构缺材料台账：先跑 material.py init，逐条填出处"
    found = scan(text)
    have_s = _entries(ledger.get("speech"))
    have_q = _entries(ledger.get("quotes"))
    miss_s = [s for s in found["speech"] if norm(s) not in have_s]
    miss_q = [q for q in found["quotes"] if norm(q) not in have_q]
    present = {norm(x) for x in found["speech"]} | {norm(x) for x in found["quotes"]}
    todo = [k for k, v in list(have_s.items()) + list(have_q.items())
            if v == TODO and k in present]
    bad = []
    if miss_s:
        bad.append("说话句无出处 %d 处（%s）" % (len(miss_s), "／".join(miss_s[:2])))
    if miss_q:
        bad.append("引语无出处 %d 处（%s）" % (len(miss_q), "／".join(miss_q[:2])))
    if todo:
        bad.append("台账未核实 %d 条" % len(todo))
    if bad:
        return False, "；".join(bad)
    return True, "说话句 %d、引语 %d 均已登记出处" % (len(found["speech"]),
                                                    len(found["quotes"]))


def draft(text: str, genre: str) -> dict:
    found = scan(text)
    return {
        "genre": genre,
        "speech": [{"text": s, "source": TODO,
                    "hint": "真实说过就填：谁、在哪、什么时候；编的就删句"} for s in found["speech"]],
        "quotes": [{"text": q, "source": TODO, "hint": "原话出处；转述不算"} for q in found["quotes"]],
        "facts": [],
        "note": "台账只登记真实材料。填不出处的句子，从正文删掉，不要改写成模糊说法。",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="材料台账")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("init")
    a.add_argument("file")
    a.add_argument("--genre", default="")
    a.add_argument("--out", default="")
    b = sub.add_parser("check")
    b.add_argument("file")
    b.add_argument("--ledger", required=True)
    b.add_argument("--genre", default="")
    args = ap.parse_args(argv)

    text = Path(args.file).read_text(encoding="utf-8")
    if args.cmd == "init":
        d = draft(text, args.genre)
        out = Path(args.out) if args.out else Path(args.file).with_suffix(".ledger.json")
        out.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("待核台账：%s（说话句 %d、引语 %d）"
              % (out, len(d["speech"]), len(d["quotes"])))
        return 0

    ok, msg = verify(text, load(args.ledger), args.genre)
    print(("通过 " if ok else "阻断 ") + msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
