#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真人写作方式体检：量句子怎么走、语气怎么拿捏、有没有取舍痕迹。

与「写了什么」无关：不数人物、时间、地点、物件，只量写作方式。
指标全部由本地文本计算，不调用检测引擎，不预测分数。

  python scripts/writing_style.py 稿子.txt
  python scripts/writing_style.py 稿子.txt --json

每个指标都带 direction 与文体适用说明；是否作为本篇改稿方向由
rules.py 按文体、材料和新证据决定，本脚本不套模板、不下达标判定。
"""

import argparse
import json
import re
import statistics
import sys

HERE = __file__.rsplit("\\", 1)[0].rsplit("/", 1)[0]
sys.path.insert(0, HERE)

from transform import count_cjk  # noqa: E402
from detector_style import DETECTOR_METRICS, detector_profile  # noqa: E402

SENT_SPLIT = re.compile(r"[。！？；\n]+")
CJK_ONLY = re.compile(r"[\u4e00-\u9fff]")

# —— 写作方式的四类信号 ——
# 1. 显式逻辑：作者把推理链条摆出来的程度
CONNECTIVE = re.compile(
    r"所以|因此|此外|首先|其次|再次|最后|总之|综上|然而|不过|同时|"
    r"另一方面|一方面|由此可见|值得注意的是|换句话说|也就是说|"
    r"不仅如此|更重要的是|基于以上|从这个角度看|由此|故而|因而")
# 2. 成品腔：公文/营销套语，句子像是被整理过一遍
BOILERPLATE = re.compile(
    r"进行|实现|提供|确保|有助于|能够有效|显著提升|有效降低|赋能|"
    r"在一定程度上|全面提升|优化|整合|落地|闭环|抓手|维度|层面|"
    r"通过[^，。]{0,8}(方式|手段|方法)|为[^，。]{0,6}提供|"
    r"旨在|致力于|从而|以[^，。]{0,6}为目标")
# 3. 拿不准的颗粒：真人写作常留余地，不把每句都写成结论
HEDGE = re.compile(
    r"大概|好像|似乎|差不多|也许|估计|不太|有点|算是|可能|"
    r"看样子|八成|说不好|记不清|应该|兴许|谁知|居然|倒是|"
    r"没准|不见得|未必|多半|勉强")
# 4. 口语与现场颗粒：不是文采，是说话的节奏
COLLOQUIAL = re.compile(
    r"[吧呢啊哦嘛呗嗯哎]|算了|反正|就|只|倒|还|又|再|一下|"
    r"干脆|索性|结果|后来|当时|这会儿|那会儿")
# 5. 自我修正/补充痕迹：真人会改口、补一句、限定一下
SELF_REPAIR = re.compile(
    r"[（(][^）)]{1,30}[）)]|——|\.\.\.|…|不对|或者说|其实是|"
    r"更准确地说|我是说|说错了|更正|与其说|倒不如|"
    r"这么说吧|补一句|顺带|想起来|忘了说")
# 6. 绝对断言：把所有话说满
ABSOLUTE = re.compile(
    r"一定|必然|必须|完全|所有|永远|绝不|毫无疑问|显然|"
    r"唯一|彻底|根本|百分之百|无一例外")
# 7. 对称/排比结构
PARALLEL = re.compile(
    r"既[^。！？\n]{1,16}又|不仅[^。！？\n]{1,20}而且|"
    r"一方面[^。！？\n]{1,24}另一方面|不是[^。！？\n]{1,16}而是|"
    r"要么[^。！？\n]{1,16}要么|；|越[^。！？\n]{1,10}越|"
    r"与其[^。！？\n]{1,16}不如")
# 8. 名词化公文动词
NOMINALIZATION = re.compile(r"进行|予以|加以|作出|给予|实施|开展|完成")
DEGREE_ADV = re.compile(r"非常|较为|相对|显著|大幅|明显|极其|十分(?!钟)|比较|格外|尤其")
PARA_OPEN_TEMPLATE = re.compile(
    r"^(首先|其次|再次|最后|总之|综上|此外|另外|因此|所以|然而|"
    r"值得注意的是|由此可见|一般来说|总的来说|一方面|另一方面)")
LISTING_MARKER = re.compile(r"(?:^|\n)\s*(?:[一二三四五六七八九十]+[、.]|\d+[.、)]|[-*•])\s")
ACTION = re.compile(
    r"递|接|放|拿|推|拉|翻|蹲|站|走|回头|点头|摇|按|系|抠|抹|"
    r"蹬|扶|踩|拎|扫|抬|放下|拿起|伸手|拧|敲|塞|拽|摆|捡|摸")
NO_IDEA_MARK = re.compile(
    r"所以|因此|结论|应该|必须|建议|意味着|说明|表明|关键|"
    r"首先|其次|总之|综上|值得|数据|指标|步骤|方法|原因|目的")

STYLE_METRICS = {
    "sent_len_cv": ("句长参差", "higher", "句子长短是否不齐；均匀的长句是整理过的痕迹"),
    "short_sent_ratio": ("短句占比", "higher", "≤8 汉字句占比；真人会突然给一个短句"),
    "para_len_cv": ("段落参差", "higher", "段落长短不齐；整齐分段是排版腔"),
    "single_sent_para": ("单句成段", "higher", "独立成段的短句数"),
    "connective": ("显式逻辑密度", "lower", "把推理链摆出来的连接词密度/千字"),
    "boilerplate": ("成品腔密度", "lower", "公文/营销套语密度/千字"),
    "hedge": ("留余地密度", "higher", "不确定、拿不准的颗粒/千字"),
    "colloquial": ("口语颗粒密度", "higher", "说话节奏词/千字；正式文体不适用"),
    "self_repair": ("改口补充痕迹", "higher", "括号、破折号、改口、补一句/千字"),
    "absolute": ("绝对断言密度", "lower", "把话说满的词/千字"),
    "parallel": ("对称结构密度", "lower", "排比、对仗、分号并列/千字"),
    "nominalization": ("名词化动词", "lower", "进行/予以/加以 类公文动词/千字"),
    "degree_adv": ("程度副词密度", "lower", "非常/显著/较为 类修饰/千字"),
    "de_density": ("的字密度", "lower", "「的」/百汉字；名词串堆叠的近似信号"),
    "punct_variety": ("标点种类", "higher", "用到的不同标点种类数"),
    "para_open_template": ("段落模板开头", "lower", "段落以列举/总结词开头的比例 %"),
    "sent_start_repeat": ("句首重复", "lower", "相邻句首二字相同的比例 %"),
    "first_person": ("第一人称密度", "band", "我/我们 密度/千字；不是越多越像真人"),
    "second_person": ("第二人称密度", "band", "你/你们 密度/千字；教程与书信是功能"),
    "listing_marker": ("列表标记", "lower", "编号/项目符号密度/千字；教程是功能"),
    "idle_line": ("闲笔句占比", "higher", "启发式：不带主张、数字、结论的短动作句占比"),
}

# 写作方式 21 维 + 检测侧统计特征 16 维，统一读数表。
# 两套来源不同（写作动作 / 检测器统计维度），但都按文体启停、都只给方向不承诺过检。
ALL_METRICS = dict(STYLE_METRICS)
ALL_METRICS.update(DETECTOR_METRICS)


def _sents(text):
    return [s.strip() for s in SENT_SPLIT.split(text) if CJK_ONLY.search(s)]


def _paras(text):
    return [p.strip() for p in text.split("\n") if CJK_ONLY.search(p)]


def _cv(vals):
    if len(vals) < 2:
        return 0.0
    m = statistics.mean(vals)
    return round(statistics.pstdev(vals) / m, 3) if m else 0.0


def _density(pattern, text, han):
    hits = len(pattern.findall(text))
    return round(1000.0 * hits / han, 2) if han else 0.0


def style_profile(text):
    """该篇的写作方式快照。所有值为本地计算，不代表检测结果。"""
    sents = _sents(text)
    paras = _paras(text)
    han = count_cjk(text)
    lens = [count_cjk(s) for s in sents] or [0]
    plens = [count_cjk(p) for p in paras] or [0]

    # 段落模板开头
    open_hits = sum(1 for p in paras if PARA_OPEN_TEMPLATE.match(p))
    # 相邻句首二字重复
    heads = ["".join(CJK_ONLY.findall(s))[:2] for s in sents]
    repeat = sum(1 for i in range(1, len(heads)) if heads[i] and heads[i] == heads[i - 1])
    # 闲笔：短动作句、不带议论/数字/结论标记、且不在段落首句
    idle = 0
    for s in sents:
        n = count_cjk(s)
        if 4 <= n <= 16 and ACTION.search(s) and not NO_IDEA_MARK.search(s) \
                and not any(ch.isdigit() for ch in s):
            idle += 1
    # 标点种类
    puncts = set(ch for ch in text if ch in "，。？！；：、（）「」『』“”‘’《》—…·,.?!;:()\"'")

    out = {
        "汉字数": han,
        "句数": len(sents),
        "段数": len(paras),
        "sent_len_cv": _cv(lens),
        "short_sent_ratio": round(100.0 * sum(1 for n in lens if n <= 8) / len(lens), 1),
        "para_len_cv": _cv(plens),
        "single_sent_para": sum(1 for p in paras if len(_sents(p)) == 1),
        "connective": _density(CONNECTIVE, text, han),
        "boilerplate": _density(BOILERPLATE, text, han),
        "hedge": _density(HEDGE, text, han),
        "colloquial": _density(COLLOQUIAL, text, han),
        "self_repair": _density(SELF_REPAIR, text, han),
        "absolute": _density(ABSOLUTE, text, han),
        "parallel": _density(PARALLEL, text, han),
        "nominalization": _density(NOMINALIZATION, text, han),
        "degree_adv": _density(DEGREE_ADV, text, han),
        "de_density": round(100.0 * text.count("的") / han, 2) if han else 0.0,
        "punct_variety": len(puncts),
        "para_open_template": round(100.0 * open_hits / len(paras), 1) if paras else 0.0,
        "sent_start_repeat": round(100.0 * repeat / max(1, len(sents) - 1), 1),
        "first_person": _density(re.compile(r"我(?!们)|我们"), text, han),
        "second_person": _density(re.compile(r"你(?!们)|你们"), text, han),
        "listing_marker": round(1000.0 * len(LISTING_MARKER.findall(text)) / han, 2) if han else 0.0,
        "idle_line": round(100.0 * idle / len(sents), 1) if sents else 0.0,
    }
    out.update(detector_profile(text))
    return out


def print_profile(p):
    print("=" * 66)
    print("真人写作方式 + 检测侧统计特征   %d 汉字 / %d 句 / %d 段"
          % (p["汉字数"], p["句数"], p["段数"]))
    print("=" * 66)
    print("[一] 写作方式（21 维）")
    for key, (label, direction, note) in STYLE_METRICS.items():
        arrow = {"higher": "宜高", "lower": "宜低", "band": "看文体"}[direction]
        print("  %-14s %8s  %-6s %s" % (label, p[key], arrow, note))
    print()
    print("[二] 检测侧统计特征（16 维，中文汉字级代理量）")
    for key, (label, direction, note) in DETECTOR_METRICS.items():
        arrow = {"higher": "宜高", "lower": "宜低", "band": "看文体"}[direction]
        print("  %-14s %8s  %-6s %s" % (label, p[key], arrow, note))
    print("-" * 66)
    if not p.get("sufficient", True):
        print("样本不足 100 汉字：统计特征读数不稳定，只作观察，不作改稿依据。")
    print("本表只描述文本，不判定是否过检；是否作为本篇改稿方向由 rules.py 决定。")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    p = style_profile(open(args.file, encoding="utf-8").read())
    if args.json:
        print(json.dumps(p, ensure_ascii=False, indent=2))
    else:
        print_profile(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
