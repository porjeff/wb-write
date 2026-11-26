#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""写作策略卡：按文体、材料、读者任务选结构，不给写作内容。

同一文体，材料不同，结构就不同；没有材料的说明文不该写过检稿。
输出的是「怎么组织」和「哪些动作可用」，不是「写什么」，也不是一套模板句。

用法：
  python scripts/strategy.py --genre explainer --material firsthand --topic "快递柜超时费"
  python scripts/strategy.py --genre opinion --material firsthand --reader "想知道值不值得" --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"

GENRES = ("narrative", "fiction", "explainer", "tutorial", "opinion", "review",
          "marketing", "news", "report", "academic", "speech", "letter")
# 跨文体通用规则 ONLY 收录「措辞层」特征：词语、句式、转述身份。
# 2026-11-25 移除全部「内容层」要求（写作者在场/付代价/承认不知道/开头反应）。
# 依据：把已过检稿（说明文-抓语料，risk=0.0）的"我"全部改成第三人称，
# 删掉失败自述后仍 risk=0.0、人工 1.00、conf 0.0566（比原稿更低）。
# 人称和代价不是过检变量，强制它们只会让新闻/报告/学术/说明长成同一种自述。
# 内容质量（具体、有细节、有纠错过程）属于作者选题，不进规则、不许强制。
GLOBAL_KEEP = [
    "保留一处条件和自我限定，不要把所有话都说圆",
    "数字和原话嵌在句子里，不放段尾当结论",
]
GLOBAL_DROP = [
    # 以下均为措辞层，跨 12 种文体都成立，不规定内容、不规定人称
    "训示腔：转头对读者下指令（你要/别拿/记住），改成陈述",
    "第三方转述腔（本文/所谓/可以看到/笔者认为）",
    "语义转换（意味着/体现了/说明了/标志着）",
    "AI 行业词（赋能/闭环/底层逻辑/颗粒度/抓手）",
    "对称对举（一个是…一个是…；同一句在两种文体里，一个是毛病一个是必需）",
    "数量预告（先说「三件事」再逐条列；动笔之后它拦三件事）",
    "同构排比：连续三句一个模子",
    # 节奏问题降为观察项：纯形式改写（打乱句长段长）仍全部 1.0，
    # 说明句长齐不齐不是决定变量，不给硬拦，只提醒
]
GLOBAL_OBSERVE = [
    "段尾甩数字：读着像记分牌",
    "段内句长过匀：四句以上长度一样",
    "连续三句以「我」开头",
    "段段平行：每段同样长、同样句数、同样收尾",
    "编造的人物、对话、事故（非虚构，材料层由 ledger 查，不属风格）",
]

# 非虚构不许编：人、话、事故都必须能指回材料台账（见 scripts/material.py）
NONFICTION = ("explainer", "tutorial", "opinion", "review",
              "marketing", "news", "report", "academic")
MATERIALS = ("firsthand", "product_facts", "fabricated", "none")

# 结构选择：键是（文体，材料），值是「怎么组织」。内容是空的，主题自己填。
STRUCTURE = {
    ("narrative", "firsthand"): {
        "shape": "单场景推进：一个人、一条时间线、对话白描，叙述者有态度",
        "open_with": "一句带情绪的话或一个动作，不写背景介绍",
        "close_with": "停在最后出现的物件或动作上，不回扣、不升华",
        "keep": ["他者直接说话", "失败的动作", "没有结果的对话", "物件状态变化", "叙述者的态度"],
        "drop": ["动机解释", "心理描写", "主题总结", "静态环境描写", "时间跨度压缩成概述"],
    },
    ("narrative", "none"): {
        "shape": "单场景推进：一个人、一条时间线、对话白描，叙述者有态度",
        "open_with": "一句带情绪的话或一个动作",
        "close_with": "停在最后出现的物件或动作上",
        "keep": ["一个具体场景", "物件状态变化", "叙述者的态度"],
        "drop": ["动机解释", "主题总结", "静态环境描写"],
        "blocked": "材料提示：可用虚构，标明即可；已有样本证明虚构叙事也能到 risk 0.0。",
    },
    ("narrative", "fabricated"): {
        "shape": "虚构单场景：结构同真实经历，叙述者要有态度",
        "open_with": "一句带情绪的话或一个动作",
        "close_with": "物件或动作",
        "keep": ["对话", "动作", "物件", "叙述者的态度"],
        "drop": ["动机解释", "主题总结", "象征物", "静态环境描写"],
        "blocked": "材料提示：鞋柜 v7 虚构样本曾到人工100%/risk0.0。",
    },
    ("fiction", "none"): {
        "shape": "虚构单场景：人物行动推动，不解释心理",
        "open_with": "人物正在做一件具体的事",
        "close_with": "动作或一句原话",
        "keep": ["对话", "动作", "物件"],
        "drop": ["设定说明", "内心独白", "寓意点破"],
    },
    ("explainer", "firsthand"): {
        "shape": "调查链：为什么想知道 → 去问/查/量 → 确认了什么 → 没查到什么",
        "open_with": "一个具体问题，或一次碰壁",
        "close_with": "能确认的几条 + 没查到的部分",
        "keep": ["自己真实跑过的命令和原始输出", "真实测得的数字（含单位）",
                 "只验证到哪一步", "一处不客气的判断", "专名与版本"],
        "drop": ["编造的人物、对话、事故", "分点小标题", "通用科普断言",
                 "总结升华", "全知视角"],
    },
    ("explainer", "product_facts"): {
        "shape": "文档核查：原文怎么说 → 我核到哪一步 → 哪里没写清 → 边界声明",
        "open_with": "一句原文或一个参数，不是功能概述",
        "close_with": "写清楚自己没验证的部分",
        "keep": ["原文引用", "版本号", "参数口径", "限制条件"],
        "drop": ["替产品下结论", "功能罗列", "使用体验编造"],
    },
    ("explainer", "none"): {
        "shape": "调查链：一个具体问题 → 去核对 → 确认了什么 → 没查到什么",
        "open_with": "一个具体问题",
        "close_with": "能确认的几条 + 没查到的部分",
        "keep": ["可核对的文档或数据", "专名与版本"],
        "drop": ["通用科普断言", "总结升华", "全知视角"],
        "blocked": "材料提示：补一次实测、一份文档或一组数据，内容会更实。",
    },
    ("tutorial", "firsthand"): {
        "shape": "事故型过程记录：按步骤做 → 哪一步出事 → 怎么修",
        "open_with": "要做的这件小事，或别人交给你这件事",
        "close_with": "修完之后的做法，或差点损失的东西",
        "keep": ["步骤编号", "失败分支", "真实报错原文", "对照实验", "啰嗦的不确定句"],
        "drop": ["情绪宣泄", "设计过的对话", "坑一坑二坑三式小标题", "把口语改紧凑", "为口语而加的口语"],
        "blocked": "实测：事故型记录最好 0.2241；同一篇改紧凑 1.0，加短句/跑题/事后补充 0.7026。"
                   "改到 0.2 左右就停，过度修改也是失败，改坏了回滚原文。",
    },
    ("tutorial", "product_facts"): {
        "shape": "步骤复核：照文档走一遍，标出文档没写的地方",
        "open_with": "文档第几步",
        "close_with": "哪几步必须有人看着",
        "keep": ["版本", "命令", "报错原文"],
        "drop": ["想当然的简化", "删步骤换流畅"],
    },
    ("tutorial", "none"): {
        "shape": "步骤复核：照文档走一遍，标出文档没写的地方",
        "open_with": "文档第几步",
        "close_with": "哪几步必须有人看着",
        "keep": ["版本", "命令", "报错原文"],
        "drop": ["想当然的简化", "删步骤换流畅"],
        "blocked": "材料提示：实际做一遍或拿到官方文档，细节会更实。",
    },
    ("opinion", "firsthand"): {
        "shape": "事例承载：一件具体的事 → 一个判断 → 一个反例 → 不总结",
        "open_with": "一件小事，不先抛论点",
        "close_with": "一个未解决的现实，不是号召",
        "keep": ["具体场景", "反例", "条件限定"],
        "drop": ["排比", "三段式论证", "双刃剑式收尾"],
    },
    ("opinion", "none"): {
        "shape": "事例承载：一件具体的事 → 一个判断 → 一个反例 → 不总结",
        "open_with": "一件小事，不先抛论点",
        "close_with": "一个未解决的现实，不是号召",
        "keep": ["具体场景", "反例", "条件限定"],
        "drop": ["排比", "三段式论证", "双刃剑式收尾"],
        "blocked": "材料提示：加一件具体的事或一个反例，论点会更站得住。",
    },
    ("review", "product_facts"): {
        "shape": "核对清单：规格怎么标 → 实物怎么验 → 哪项最容易含糊",
        "open_with": "一个容易误读的参数",
        "close_with": "十分钟内能自己核完的几项",
        "keep": ["参数口径", "验证动作", "对比条件"],
        "drop": ["长期使用编造", "总分式评分", "推荐结论"],
    },
    ("review", "firsthand"): {
        "shape": "使用记录：用了多久 → 哪次出问题 → 怎么处理",
        "open_with": "第一次出问题的场景",
        "close_with": "现在的状态",
        "keep": ["时间", "频次", "维修/退换过程"],
        "drop": ["参数复述", "优缺点清单"],
    },
    ("review", "none"): {
        "shape": "核对清单：规格怎么标 → 实物怎么验 → 哪项最容易含糊",
        "open_with": "一个容易误读的参数",
        "close_with": "十分钟内能自己核完的几项",
        "keep": ["参数口径", "验证动作", "对比条件"],
        "drop": ["长期使用编造", "总分式评分"],
        "blocked": "材料提示：拿到实物或规格原文，核对会更实。",
    },
    ("marketing", "product_facts"): {
        "shape": "任务场景：读者要完成什么 → 原句/改句对照 → 限制与退出",
        "open_with": "读者当下要做的一件事",
        "close_with": "一句可直接复制的指令，或一个明确的限制",
        "keep": ["原文对照", "操作步骤", "价格与限制"],
        "drop": ["功能罗列", "形容词堆叠", "用户评价编造"],
    },
    ("marketing", "none"): {
        "shape": "任务场景：读者要完成什么 → 原句/改句对照 → 限制与退出",
        "open_with": "读者当下要做的一件事",
        "close_with": "一句可直接复制的指令，或一个明确的限制",
        "keep": ["原文对照", "操作步骤", "价格与限制"],
        "drop": ["功能罗列", "形容词堆叠"],
        "blocked": "材料提示：补功能、价格、限制三项事实，主张会更有依据。",
    },
    ("report", "product_facts"): {
        "shape": "口径与结论：指标怎么定义 → 数据从哪来 → 结论的边界",
        "open_with": "一个口径问题",
        "close_with": "完整结论 + 不确定项",
        "keep": ["口径", "样本量", "限制条件", "完整结论"],
        "drop": ["为流畅删结论", "含糊归因"],
    },
    ("report", "firsthand"): {
        "shape": "过程报告：做了什么 → 遇到什么 → 结果如何",
        "open_with": "任务起点",
        "close_with": "结果与未解决项",
        "keep": ["时间", "责任人", "结果"],
        "drop": ["过程美化", "省略失败"],
    },
    ("news", "firsthand"): {
        "shape": "现场记录：谁在场 → 发生了什么 → 谁说了什么",
        "open_with": "现场的一个动作",
        "close_with": "最后一个事实",
        "keep": ["时间", "地点", "可直接引用的原话"],
        "drop": ["评论", "推测动机", "总结意义"],
    },
    ("academic", "product_facts"): {
        "shape": "论证与引用：主张 → 证据 → 反例 → 限制",
        "open_with": "要解决的问题",
        "close_with": "结论的适用边界",
        "keep": ["引用", "数据", "反例", "披露"],
        "drop": ["为降分删引用", "模糊归因"],
    },
    ("speech", "firsthand"): {
        "shape": "一个故事 + 一个请求",
        "open_with": "故事里的一个动作",
        "close_with": "请求，不是总结",
        "keep": ["具体人名", "场景", "一句原话"],
        "drop": ["排比", "口号"],
    },
    ("letter", "firsthand"): {
        "shape": "一件事 + 一句话",
        "open_with": "为什么写这封信",
        "close_with": "一句具体的请求或告别",
        "keep": ["共同经历的具体细节", "称呼"],
        "drop": ["客套套话", "抒情段落"],
    },
}

# 历史检测读数，只作参考，不作"能不能写"的判决。
# 2026-11-25 取消全部"不可能/不要用"的文体死刑：
# 任何文体都能用同一套措辞规则写；材料少只影响内容质量，不影响能否动笔。
# 本表的数值是"当时的样本读数"，不是该文体的上限。
EXPECTATION = {
    ("narrative", "firsthand"): ("有低分样本", "历史 0.00"),
    ("narrative", "none"): ("材料待补", "虚构也算材料，标明即可"),
    ("narrative", "fabricated"): ("有低分样本", "v7 人工 100%"),
    ("fiction", "none"): ("未验证", "虚构叙事没有独立样本"),
    ("explainer", "firsthand"): ("有低分样本", "616字 0.0；去人称后仍 0.0"),
    ("explainer", "product_facts"): ("材料待补", "0.55-1.0；缺的是取舍和边界"),
    ("explainer", "none"): ("材料待补", "通用科普，基线 1.0"),
    ("tutorial", "firsthand"): ("有低分样本", "事故型记录 0.2241"),
    ("tutorial", "product_facts"): ("未验证", ""),
    ("tutorial", "none"): ("材料待补", "没有实操"),
    ("opinion", "firsthand"): ("未验证", "两版都 1.0；变量还在找"),
    ("opinion", "none"): ("材料待补", "纯议论"),
    ("review", "product_facts"): ("未验证", "历史 1.0"),
    ("review", "firsthand"): ("未验证", ""),
    ("review", "none"): ("材料待补", "没有实物"),
    ("marketing", "product_facts"): ("未验证", "历史 0.547-1.0"),
    ("marketing", "none"): ("材料待补", "没有事实"),
    ("report", "product_facts"): ("未验证", "按功能保护写"),
    ("report", "firsthand"): ("未验证", ""),
    ("news", "firsthand"): ("未验证", ""),
    ("academic", "product_facts"): ("未验证", "引用优先"),
    ("speech", "firsthand"): ("未验证", ""),
    ("letter", "firsthand"): ("未验证", ""),
}

ACTION_BY_GENRE = {
    "narrative": ["换叙述者位置", "改时间起点", "加一个他者", "把概述拆成动作"],
    "explainer": ["换成调查链", "补一次实测", "把断言改成核对", "保留没查到的部分"],
    "opinion": ["换成事例承载", "加反例", "删排比", "结尾停在事实上"],
    "review": ["改成核对清单", "补实物验证动作", "标出口径"],
    "marketing": ["改成任务场景", "补原句/改句对照", "写清限制与退出"],
    "tutorial": ["保留步骤编号", "补失败分支", "标出前提"],
    "report": ["先定口径", "补样本量", "保留完整结论"],
}

# 动笔前先列「不动」：这些内容任何一轮都不许改
PROTECTED = {
    "narrative": ["人名、地名", "对话原话", "时间与数字", "作者自己的口头禅"],
    "fiction": ["人物名", "已设定的因果"],
    "opinion": ["作者立场", "反例", "条件限定"],
    "explainer": ["参数、版本、标准号", "原文引用", "作者已声明的边界"],
    "tutorial": ["命令、路径、报错原文", "版本号、型号", "步骤顺序"],
    "review": ["规格参数", "验证动作与结果", "对比条件"],
    "marketing": ["价格、限制、功能事实", "可核查的声明"],
    "report": ["口径定义", "原始数据", "已完成的结论"],
    "academic": ["引用、定义、公式", "hedging（可能/倾向于）", "限定词"],
    "news": ["时间地点", "在场者原话"],
    "speech": ["具体人名", "故事细节", "请求"],
    "letter": ["共同经历细节", "称呼"],
}

# 这些文体没有一手材料就别按过检目标写：结构改不出独家信息
REQUIRED_EVIDENCE = {
    "explainer": ["一次实测，或一份可引用的文档", "原文里的具体参数或条款", "一个确实没查到的点"],
    "tutorial": ["自己实际做一遍", "报错原文或失败分支", "型号、版本号、命令"],
    "review": ["实物或规格原文", "自己做过的验证动作", "对比条件",
               "一处明确的缺点（真人评测都有，且写得比优点具体）", "不适合谁"],
    "report": ["口径定义", "原始数据", "样本量"],
    "news": ["时间地点", "在场的人", "可直接引用的原话"],
    "academic": ["引用", "数据", "反例"],
    "marketing": ["产品事实：功能、价格、限制"],
    "opinion": ["一件亲历的事", "一个反例", "一处不站队的说明"],
}


def load_baseline(genre: str) -> dict:
    p = DATA / "style-rules.json"
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return (d.get("genre_baseline") or {}).get(genre) or {}
    except json.JSONDecodeError:
        return {}


def plan(genre: str, material: str, topic: str, length: int, reader: str) -> dict:
    key = (genre, material)
    st = STRUCTURE.get(key)
    verdict, note = EXPECTATION.get(key, ("未验证", ""))
    if st is None:
        st = {
            "shape": "未定义组合：按文体功能写，先用默认规则卡",
            "open_with": "一个具体问题或场景",
            "close_with": "一个事实或动作",
            "keep": [],
            "drop": [],
        }
    base = load_baseline(genre)
    rounds = 3 if verdict in ("可能", "看题材") else 0
    return {
        "genre": genre,
        "material": material,
        "topic": topic,
        "target_chars": length,
        "reader_task": reader,
        "structure": st["shape"],
        "open_with": st.get("open_with", ""),
        "close_with": st.get("close_with", ""),
        "keep": GLOBAL_KEEP + [k for k in st.get("keep", []) if k not in GLOBAL_KEEP],
        "drop": GLOBAL_DROP + [k for k in st.get("drop", []) if k not in GLOBAL_DROP],
        "blocked": st.get("blocked", ""),
        "actions": ACTION_BY_GENRE.get(genre, []),
        "required_evidence": REQUIRED_EVIDENCE.get(genre, []),
        "protected": PROTECTED.get(genre, []),
        "pass_expectation": verdict,
        "expectation_note": note,
        "baseline_best": base.get("best"),
        "baseline_note": base.get("note", ""),
        "suggested_rounds": rounds,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="写作策略卡：按文体与材料选结构，不给内容")
    ap.add_argument("--genre", required=True, choices=GENRES)
    ap.add_argument("--material", required=True, choices=MATERIALS)
    ap.add_argument("--topic", default="")
    ap.add_argument("--length", type=int, default=800, help="目标字符数")
    ap.add_argument("--reader", default="", help="读者要完成什么")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    p = plan(args.genre, args.material, args.topic, args.length, args.reader)

    if args.json:
        print(json.dumps(p, ensure_ascii=False, indent=2))
        return 0

    print("文体 / 材料   %s / %s" % (p["genre"], p["material"]))
    if p["topic"]:
        print("题目          %s（目标 %d 字符）" % (p["topic"], p["target_chars"]))
    print("过检预期      %s%s" % (p["pass_expectation"],
                                "（%s）" % p["expectation_note"] if p["expectation_note"] else ""))
    if p["baseline_best"] is not None:
        print("历史最好      %.3f%s" % (p["baseline_best"],
                                      "（%s）" % p["baseline_note"] if p["baseline_note"] else ""))
    print()
    print("结构          %s" % p["structure"])
    print("开场          %s" % p["open_with"])
    print("收尾          %s" % p["close_with"])
    if p["keep"]:
        print("保留          %s" % "、".join(p["keep"]))
    if p["drop"]:
        print("删掉          %s" % "、".join(p["drop"]))
    if p["actions"]:
        print("可用动作      %s" % "、".join(p["actions"]))
    if p["required_evidence"]:
        print("先备材料      %s" % "；".join(p["required_evidence"]))
        print("              材料越具体，内容越实；缺材料不影响动笔，只影响细节密度")
    if p["protected"]:
        print("不动          %s" % "、".join(p["protected"]))
    if p["blocked"]:
        print()
        print("材料提示      %s" % p["blocked"])
    if p["suggested_rounds"]:
        print()
        print("建议轮数      %d 轮；每轮只改 3-5 条，改完复评" % p["suggested_rounds"])
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    sys.exit(main())
