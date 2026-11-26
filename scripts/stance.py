#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""立场体检：查四件事，这四件决定一篇稿子像人还是像 AI。

1. 结构：段落是不是都用概括句开头（总—分—总的痕迹）
2. 语义转换：是不是把事转成了抽象判断（意味着、体现了、说明）
3. AI 高频词：赋能、闭环、底层逻辑这一路
4. 描述者身份：是「本文介绍」的第三方，还是「我选了」的写作者

用法：
  python scripts/stance.py 稿子.txt --genre explainer
  python scripts/stance.py 稿子.txt --json
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

HAN = re.compile(r"[\u4e00-\u9fff]")
SENT_SPLIT = re.compile(r"[。！？!?\n]+")

# 第三方表述：把自己写成了介绍者、转述者
THIRD = re.compile(
    r"本文|本篇|这篇文章|笔者|可以看到|可以看出|由此可见|所谓|"
    r"指的是|需要注意的是|值得注意的是|综上|总的来说|"
    r"下面(?:介绍|说|讲|看|分|列)|"
    r"据悉|据了解|数据显示|有研究表明|从.{0,8}来看|被认为|被称为|"
    r"不得不说|应该说|客观来讲"
)
# 第一人称参与：写作者本人在场。叙事里是动作，说明里是决定。
FIRST = re.compile(r"我")
DECISION = re.compile(
    r"我(?:选|改|删|砍|换|留|定|拒|试|量|跑|记|算|写|挑|拆|加|停|"
    r"退回|改成|删掉|留下|试过|量过|跑过|记下|不认|不服|不要)"
)
# 语义转换：把具体的事说成抽象的意义
TRANSFER = re.compile(
    r"意味着|说明了|表明|体现出|反映出|代表了|构成了|形成了|实现了|"
    r"带来了|起到了|有助于|有利于|本质上|核心是|关键在于|价值在于|"
    r"标志着|彰显|凸显"
)
# AI 高频词：行业腔，人写东西时想不到这些
AI_STRONG = re.compile(
    r"赋能|闭环|抓手|底层逻辑|颗粒度|组合拳|护城河|势能|范式|全链路|"
    r"心智|对齐|打法|心智模型|第一性原理"
)
AI_WEAK = re.compile(
    r"维度|生态|迭代|沉淀|价值|本质|变量|方法论|锚点|取舍|边界|"
    r"系统性|结构化|洞察|落地|打通|协同|复用|场景化|认知"
)
# 训示腔：作者转头对读者下指令。措辞层特征，统一提醒，不按文体放行。
# 2026-11-25 撤销 ALLOW_INSTRUCT 白名单：文体不等于豁免，教程/书信里也少用训示。
INSTRUCT = re.compile(
    r"别(?:拿|用|去|把|急着|再)|记住|一定要|你会发现|如果你|你要是|"
    r"你得|你要|别忘|建议你|劝你|不妨|下次再看到|先问一句"
)
# 数量预告：先报数量再逐条列，提纲式写作的典型开口。
# 2026-11-25 收紧：仅"以下/接下来/下面 + 数量词"或"拦/说/讲/有/解决 + 数量 + 件事"
# 才算预告。裸的"两件事/三个问题"是普通数量短语（如"两件事之间隔着推断"），不误报。
PRE_ANNOUNCE = re.compile(
    r"(?:以下|接下来|下面)(?:说|讲|看|介绍|谈)?(?:一|二|三|四|五|几|若干)(?:件|点|个)"
    r"|(?:拦|说|讲|谈|列出|解决|有)(?:了)?(?:一|二|三|四|五|几|若干)(?:件|点|个)(?:事|方法|步骤|问题|原因|方向|办法)"
    r"|(?:三|两|四|五|几)(?:件事|个点)(?:是|：|:)"
)
# 对称对举：两句结构一样、字数差不多，读着像对联
SYMMETRY = re.compile(
    r"一个是[^。！？\n]{1,12}，一个是|一半是[^。！？\n]{1,12}，一半是|"
    r"一边是[^。！？\n]{1,12}，一边是"
)
# 同构排比：连续三句一个模子（都要…／越…越…／都是…）
SHAPES = (
    re.compile(r"^[^，。]{2,10}要[^。]{2,20}$"),
    re.compile(r"越[^。]{0,10}越"),
    re.compile(r"^[^，。]{2,10}是[^。]{2,20}$"),
)
# 代价：写作者为这件事付出过什么（失误、损失、白干、返工）
COST = re.compile(
    r"删掉|重来|白干|白花|浪费|搞错|弄错|错在|错了|失败|差点|返工|"
    r"退回去|白忙|重做|踩坑|误删|删除|赔|补了|改了三遍|跑了两小时"
)
# 具体锚：数字、专名、时间、引语；用来判断首句是不是概括句
ANCHOR = re.compile(
    r"\d|[A-Za-z]{2,}|[“「『]|"
    r"那天|这天|昨天|今天|上午|下午|晚上|凌晨|去年|前年|上个月|"
    r"我(?:选|改|删|砍|换|留|定|拒|试|量|跑|记|算|写)"
)


def sents(text: str) -> list[str]:
    return [s.strip() for s in SENT_SPLIT.split(text) if HAN.search(s)]


def paras(text: str) -> list[str]:
    return [p.strip() for p in text.split("\n") if p.strip()]


def topic_paragraphs(text: str) -> tuple[int, int, list[int]]:
    """首句不含具体锚的段落，算概括句开头。"""
    ps = paras(text)
    counted, hit, idx = 0, 0, []
    for i, p in enumerate(ps, 1):
        ss = sents(p)
        if len(ss) < 2:
            continue
        counted += 1
        if not ANCHOR.search(ss[0]):
            hit += 1
            idx.append(i)
    return hit, counted, idx


def parallel_sent_run(text: str) -> int:
    """连续三句同构，读着像排比。"""
    ss = [x.strip() for x in SENT_SPLIT.split(text) if x.strip()]
    run = best = 0
    last = -1
    for x in ss:
        idx = next((i for i, pat in enumerate(SHAPES) if pat.search(x)), -1)
        run = run + 1 if (idx >= 0 and idx == last) else (1 if idx >= 0 else 0)
        last = idx
        best = max(best, run)
    return best


def noun_list_run(text: str) -> int:
    """连续三段以上，都以「编人。」这种短名词句开头，就是把清单写成了散文。"""
    ps = [p.strip() for p in text.split("\n") if p.strip()]
    run = best = 0
    for p in ps:
        head = re.split(r"[。！？]", p)[0]
        short_noun = len(HAN.findall(head)) <= 6 and len(p) > 20 and "，" not in head
        run = run + 1 if short_noun else 0
        best = max(best, run)
    return best


def rhythm_flaws(text: str) -> dict:
    """节奏类毛病：段尾甩数字、段内句长过匀、连续三句以「我」开头。"""
    ps = [p.strip() for p in text.split("\n") if p.strip()]
    num_tail, even, per_para = 0, 0, []
    for p in ps:
        # 这里不能用 sents()，它会把「0.96。」这种纯数字句过滤掉，
        # 段尾甩数字恰好就是这种句子。
        ss = [x.strip() for x in SENT_SPLIT.split(p) if x.strip()]
        if len(ss) < 2:
            continue
        last = ss[-1]
        if len(HAN.findall(last)) <= 6 and re.search(r"\d", last):
            num_tail += 1
        if len(ss) >= 4:
            ls = [len(HAN.findall(x)) for x in ss]
            mu = sum(ls) / len(ls)
            if mu and statistics.pstdev(ls) / mu < 0.15:
                even += 1
        per_para.append(ss)
    chain = 0
    for ss in per_para:
        run = 0
        for x in ss:
            run = run + 1 if x.startswith("我") else 0
            if run >= 3:
                chain += 1
                break
    return {"num_tail": num_tail, "even_rhythm": even, "i_chain": chain}


def report(text: str, genre: str = "") -> dict:
    han = len(HAN.findall(text)) or 1
    third = THIRD.findall(text)
    first = len(FIRST.findall(text))
    decision = DECISION.findall(text)
    transfer = TRANSFER.findall(text)
    cost = COST.findall(text)
    instruct = INSTRUCT.findall(text)
    plain = re.sub(r"[「“『`][^」”』`]{0,60}[」”』`]", "□", text)
    strong = AI_STRONG.findall(plain)
    weak = AI_WEAK.findall(plain)
    hit, counted, idx = topic_paragraphs(text)

    ry = rhythm_flaws(text)
    ry["pre_announce"] = len(PRE_ANNOUNCE.findall(text))
    ry["symmetry"] = len(SYMMETRY.findall(text))
    ry["parallel_sent"] = parallel_sent_run(text)
    ry["noun_list"] = noun_list_run(text)
    return {
        "genre": genre,
        "han": han,
        **ry,
        "third_party": len(third),
        "third_hits": third,
        "first_person": first,
        "first_per_100": round(first * 100 / han, 2),
        "decision_moves": len(decision),
        "decision_hits": decision,
        "transfer": len(transfer),
        "transfer_hits": transfer,
        "instruct": len(instruct),
        "instruct_hits": instruct,
        "cost": len(cost),
        "cost_hits": cost,
        "ai_strong": len(strong),
        "ai_weak": len(weak),
        "topic_paras": hit,
        "multi_sent_paras": counted,
        "topic_ratio": round(hit / counted, 2) if counted else 0.0,
        "topic_idx": idx,
    }


def verdict(r: dict) -> tuple[bool, list[str], list[str]]:
    bad, warn = [], []
    if r["instruct"]:
        warn.append("训示腔 %d 处（%s）：转头对读者下指令，措辞层提醒（不按文体豁免）"
                    % (r["instruct"], "、".join(r["instruct_hits"][:3])))
    if r["third_party"]:
        bad.append("第三方表述 %d 处（%s）" % (r["third_party"],
                                        "、".join(r["third_hits"][:4])))
    if r["ai_strong"]:
        bad.append("AI 高频词（强）%d 处" % r["ai_strong"])
    if r["ai_weak"] >= 6:
        bad.append("AI 高频词（弱）%d 处，密度偏高" % r["ai_weak"])
    if r.get("num_tail"):
        warn.append("段尾甩数字 %d 处：读着像记分牌，把数字嵌回句子里"
                    % r["num_tail"])
    if r.get("even_rhythm"):
        warn.append("段内句长过匀 %d 段：四句以上几乎一样长"
                    % r["even_rhythm"])
    if r.get("symmetry", 0) >= 2:
        warn.append("对称对举 %d 处：两句结构对得太齐" % r["symmetry"])
    if r.get("pre_announce"):
        warn.append("数量预告 %d 处：先报「三件事」再列，提纲腔"
                    % r["pre_announce"])
    if r.get("parallel_sent", 0) >= 3:
        warn.append("同构排比：连续 %d 句一个模子" % r["parallel_sent"])
    if r.get("noun_list", 0) >= 3:
        warn.append("清单骨架：连续 %d 段用短名词句开头，像条列" % r["noun_list"])
    if r.get("i_chain"):
        warn.append("连续三句以「我」开头 %d 处" % r["i_chain"])
    if r["transfer"] >= 3:
        bad.append("语义转换 %d 处，把事说成了意义" % r["transfer"])
    return not bad, bad, warn


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="立场体检")
    ap.add_argument("file")
    ap.add_argument("--genre", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    p = Path(args.file)
    if not p.exists():
        print("找不到文件：%s" % p, file=sys.stderr)
        return 2
    text = p.read_text(encoding="utf-8")
    r = report(text, args.genre)
    ok, bad, warn = verdict(r)

    if args.json:
        print(json.dumps({**r, "ok": ok, "issues": bad, "warnings": warn},
                         ensure_ascii=False, indent=2))
    else:
        print("文件      %s" % p.name)
        print("第三方表述  %d 处" % r["third_party"])
        print("第一人称    %d 处，%.2f/百字（含决定动作 %d 处）"
              % (r["first_person"], r["first_per_100"], r["decision_moves"]))
        print("语义转换    %d 处" % r["transfer"])
        print("代价       %d 处" % r["cost"])
        print("训示腔     %d 处" % r["instruct"])
        print("节奏       段尾数字 %d / 句长过匀 %d / 我字连排 %d"
              % (r["num_tail"], r["even_rhythm"], r["i_chain"]))
        print("结构腔     预告 %d / 清单 %d / 对举 %d / 排比 %d"
              % (r["pre_announce"], r["noun_list"], r["symmetry"], r["parallel_sent"]))
        print("AI 高频词   %d 强 / %d 弱" % (r["ai_strong"], r["ai_weak"]))
        print("段首概括句  %d/%d（%.0f%%）" % (r["topic_paras"], r["multi_sent_paras"],
                                          r["topic_ratio"] * 100))
        print("结论      %s" % ("OK" if ok else "REVISE"))
        for b in bad:
            print("  - %s" % b)
        for w in warn:
            print("  提醒  %s" % w)

    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    sys.exit(main())
