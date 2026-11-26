#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""语义重构体检 + 回译保真审计。

两个用途，都是纯本地，不耗朱雀额度：

  1. semantic  找出"该做语义转换而不只是换词"的位置，输出段落级工单
  2. fidelity  比对改写/回译前后的硬事实，抓数字、单位、专名、否定的丢失

用法：
  python scripts/transform.py semantic 稿子.txt
  python scripts/transform.py fidelity 原稿.txt 回译稿.txt
  python scripts/transform.py bt-prompt 稿子.txt --via ja
"""

import argparse
import json
import os
import re
import sys
from collections import Counter

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
GLOSSARY_PATH = os.path.join(ROOT, "data", "glossary.json")

# ---------------- 词法 ----------------

# 抽象名词：只认常见后缀，且要求前后是汉字
ABSTRACT = re.compile(
    r"[\u4e00-\u9fa5]{0,3}(?:性|化|度|力|机制|体系|维度|层面|路径|逻辑|格局|生态|"
    r"范式|矩阵|链路|闭环|抓手|颗粒度|方法论|底层|顶层|顶层设计)"
)
# 抽象词里的误报大户：这些是真具体名词，遇到就剔除
ABSTRACT_WHITELIST = {
    "温度", "湿度", "浓度", "亮度", "速度", "角度", "力度", "额度", "高度", "长度",
    "宽度", "深度", "厚度", "密度", "强度", "难度", "进度", "精度", "频率", "概率",
    "压力", "能力", "电力", "人力", "财力", "物力", "精力", "活力", "潜力", "引力",
    "重力", "磁力", "阻力", "动力", "影响力", "注意力", "记忆力", "免疫力",
}

# 具体锚：有这些词，句子就算"落地"了
NUMBER = re.compile(r"\d+(?:\.\d+)?")
UNIT = re.compile(
    r"(?:元|块|万|亿|千|百|年|月|日|天|小时|分钟|秒|岁|个|次|人|台|件|条|页|"
    r"公里|米|厘米|毫米|kg|g|mg|GB|MB|TB|G|M|T|W|V|mAh|%|％|℃|寸|英寸)"
)
PROPER = re.compile(
    r"[A-Za-z][A-Za-z0-9_\-\.]{1,}|[《【][^》】]{1,24}[》】]|[\u4e00-\u9fa5]{2,8}(?:公司|集团|部门|"
    r"银行|医院|大学|研究院|工作室)"
)
TIME_ANCHOR = re.compile(
    r"\d{4}\s*年|\d{1,2}\s*月|\d{1,2}\s*[点日号]|周[一二三四五六日末]|昨天|今天|明天|"
    r"早上|上午|中午|下午|晚上|凌晨|深夜|那天|当时|那年|去年|今年|上个月|这周"
)
# 引号里的内容一律算具体（引用、原话、示例）
QUOTED = re.compile(r"[“\"「『]([^”\"」』]{1,60})[”\"」』]")
QUOTE_OPEN = re.compile(r"[“\"「『]")
QUOTE_CLOSE = re.compile(r"[”\"」』]")

# 假施动：无生命主语 + 人类动作谓语
FAKE_SUBJECT = (
    "问题|数据|市场|技术|方案|举措|政策|趋势|结果|成绩|经验|做法|模式|项目|工作|"
    "会议|报告|分析|研究|平台|系统|产品|服务|流程|机制|行业|时代|需求|价值|"
    "创新|改革|转型|升级|建设|发展"
)
FAKE_VERB = (
    "得到|获得|实现|带来|说明|表明|证明|给出|推动|促进|提升|改善|完成|成为|"
    "变成|解决|回答|告诉|见证|诠释|承载|赋能|驱动|引领|塑造"
)
FAKE_AGENT = re.compile(
    r"(?:%s)[^，。；！？\n]{0,8}(?:%s)" % (FAKE_SUBJECT, FAKE_VERB)
)

# 否定框架 / 对偶模板
NEG_FRAME = re.compile(
    r"不仅(?:仅)?(?:是)?[^，。！？\n]{1,28}[，,]\s*(?:更|还|也)(?:是)?|"
    r"不只是[^，。！？\n]{1,28}[，,]\s*(?:而是|更是)|"
    r"与其说[^，。！？\n]{1,28}不如说|"
    r"这不是[^，。！？\n]{1,28}[，,]\s*而是|"
    r"不在于[^，。！？\n]{1,28}而在于"
)

# 名词化：进行/开展 + 动词
NOMINAL = re.compile(
    r"(?:进行|开展|实施|加以|予以|给予|做出)(?:了)?(?:一[个次步轮])?[\u4e00-\u9fa5]{2}"
)

# 枚举模板（"第一次"这类序数词不算，只认后面跟标点或"点是"的）
ENUM = re.compile(
    r"(?:^|[。；！？\n])\s*(?:首先|其次|再次|最后一点|其一|其二|其三|"
    r"第[一二三][，、,点是]|一是|二是|三是|一方面|另一方面)"
)

# 系动词回避
COPULA_AVOID = re.compile(
    r"(?:作为|体现出|彰显出?|起到了[^，。！？\n]{0,10}作用|发挥着[^，。！？\n]{0,10}作用|"
    r"具有[^，。！？\n]{0,8}(?:意义|价值|优势|特点)|是.{0,6}的重要(?:组成|一环|抓手))"
)

# 拔高收尾
INFLATE = re.compile(
    r"(?:奠定|注入|迈上|谱写|翻开|开启)[^。！？\n]{0,12}(?:基础|动能|新篇|新台阶|新篇章|序幕)|"
    r"未来可期|值得期待|让我们(?:一起|共同)|相信在.{0,10}(?:下|中)"
)

# 条件强度：把“只有…才”写成“即可”，是必要条件被当成充分条件
NECESSARY = re.compile(r"只有|唯有|除非|必须|务必|方可|方能")
SUFFICIENT = re.compile(r"只要|一旦|即可|就能|便能|就可以")

# 量化范围：至少/至多/全部这类词承载口径，丢失后数字含义会变
QUANT_SCOPE = re.compile(r"至少|至多|最多|最少|超过|不足|所有|全部|部分|一律|仅仅|仅")

# 受保护内容：URL、代码片段、绝对路径、带连字符的标识、版本号
PROTECTED = re.compile(
    r"https?://[^\s，。；、）)】]+|`[^`\n]{1,80}`|[A-Za-z]:\\[^\s，。；]+|"
    r"(?:/[\w.\-]+){2,}/?|\b[A-Z]{2,}-\d+\b|\bv?\d+\.\d+\.\d+\b"
)

# 语义转换类型 → 对应 rewrite-playbook 配方编号
KIND_LABEL = {
    "abstract": ("抽象无锚", "配方 1：抽象→具体场景（要数字/地点/物件，不许造数）"),
    "fake_agent": ("施动语境待审阅", "配方 5：按语境审阅无生命主语；表达合理则保留，仅在施动关系不清时补明主体或改成状态描述"),
    "neg_frame": ("否定框架", "配方 6：直接说它是什么，别用「不是X而是Y」"),
    "nominal": ("名词化", "配方 9：进行+动词 还原成动词"),
    "enum": ("枚举待审阅", "配方 10：检查重复与真实逻辑；保留教程步骤、时间或因果等有功能的顺序，仅局部简化冗余"),
    "copula": ("系动词回避", "改成「是」或直接陈述"),
    "inflate": ("收尾待审阅", "配方 4/10：按语境删去空泛赞美，保留有依据的结论、行动与情绪，收尾应完整"),
}

# ---------------- 工具 ----------------


def split_paras(text):
    return [p.strip() for p in re.split(r"\n\s*\n|\n", text) if p.strip()]


def split_sentences(text):
    parts = re.split(r"(?<=[。！？!?；;])", text)
    return [s.strip() for s in parts if s.strip()]


def count_cjk(text):
    return len(re.findall(r"[\u4e00-\u9fa5]", text))


def strip_quoted(text):
    """把引号内容抹成等长占位，避免引用被当成正文统计。"""
    return QUOTED.sub(lambda m: "□" * len(m.group(0)), text)


def concrete_hits(sent):
    """一句里有多少个具体锚。"""
    n = 0
    n += len(NUMBER.findall(sent))
    n += len(PROPER.findall(sent))
    n += len(TIME_ANCHOR.findall(sent))
    return n


def abstract_hits(sent):
    hits = []
    for m in ABSTRACT.finditer(sent):
        w = m.group(0)
        if w in ABSTRACT_WHITELIST:
            continue
        if len(w) < 2:
            continue
        hits.append(w)
    return hits


def audit_sentence(sent):
    """返回这一句命中的类型列表。"""
    tags = []
    s = sent

    ab = abstract_hits(s)
    if ab and concrete_hits(s) == 0:
        tags.append(("abstract", "、".join(ab[:3])))

    m = FAKE_AGENT.search(s)
    if m:
        tags.append(("fake_agent", m.group(0)))

    m = NEG_FRAME.search(s)
    if m:
        tags.append(("neg_frame", m.group(0)[:24]))

    m = NOMINAL.search(s)
    if m:
        tags.append(("nominal", m.group(0)))

    m = COPULA_AVOID.search(s)
    if m:
        tags.append(("copula", m.group(0)[:20]))

    m = INFLATE.search(s)
    if m:
        tags.append(("inflate", m.group(0)[:20]))

    return tags


def audit_text(text):
    """段落级体检。"""
    paras = split_paras(text)
    rows = []
    for i, p in enumerate(paras, 1):
        body = strip_quoted(p)
        tags = []
        for s in split_sentences(body):
            tags.extend(audit_sentence(s))
        enums = len(ENUM.findall(body))
        if enums:
            tags.append(("enum", "%d 处枚举" % enums))
        cjk = count_cjk(body)
        con = concrete_hits(body)
        density = con / cjk * 100 if cjk else 0
        # 段落分：命中越多越可疑；具体锚越多越可信
        score = len(tags) * 10 - min(30, density * 20)
        rows.append({
            "idx": i,
            "chars": cjk,
            "tags": tags,
            "concrete": con,
            "density": round(density, 1),
            "score": round(score, 1),
        })
    return rows


# ---------------- 保真审计 ----------------

NEG_WORD = re.compile(r"(?:不|没|未|无|非|别|勿|莫)(?![\u4e00-\u9fa5]{0,1}比)")
MODAL = re.compile(
    r"可能|也许|或许|大概|大致|约|左右|似乎|看起来|差不多|应该|据说|听说|不一定|未必|恐怕"
)


def _num_unit_pairs(text):
    """提取 数字+单位 组合，用来抓 mg→g 这类单位被改写的灾难。"""
    out = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*([^\s，。；、）)]{0,3})", text):
        num, tail = m.group(1), m.group(2)
        u = UNIT.match(tail.lstrip())
        if u:
            out.append(num + u.group(0))
        elif tail:
            out.append(num + "[" + tail[:1] + "]")
    return out


def facts(text):
    body = text
    nums = [m.group(0) for m in NUMBER.finditer(body)]
    pairs = _num_unit_pairs(body)
    return {
        "数字": Counter(nums),
        "数字单位": Counter(pairs),
        "专名": Counter(PROPER.findall(body)),
        "引号内容": Counter(QUOTED.findall(body)),
        "否定词": len(NEG_WORD.findall(body)),
        "情态词": len(MODAL.findall(body)),
        "必要条件": Counter(NECESSARY.findall(body)),
        "充分条件": Counter(SUFFICIENT.findall(body)),
        "范围词": Counter(QUANT_SCOPE.findall(body)),
        "受保护": Counter(PROTECTED.findall(body)),
        "汉字数": count_cjk(body),
    }


def load_glossary():
    if not os.path.exists(GLOSSARY_PATH):
        return []
    with open(GLOSSARY_PATH, encoding="utf-8") as f:
        return json.load(f).get("terms", [])


def fidelity(before, after):
    a, b = facts(before), facts(after)
    issues = []

    lost_nums = a["数字"] - b["数字"]
    new_nums = b["数字"] - a["数字"]
    if lost_nums:
        issues.append(("严重", "数字丢失", "、".join(sorted(lost_nums.elements())[:8])))
    if new_nums:
        issues.append(("严重", "数字新增（可能是翻译臆造）", "、".join(sorted(new_nums.elements())[:8])))

    lost_pairs = a["数字单位"] - b["数字单位"]
    new_pairs = b["数字单位"] - a["数字单位"]
    if lost_pairs:
        issues.append(("严重", "数字+单位 变了", "、".join(sorted(lost_pairs.elements())[:6])))
    if new_pairs:
        issues.append(("严重", "数字+单位 新增", "、".join(sorted(new_pairs.elements())[:6])))

    lost_proper = a["专名"] - b["专名"]
    if lost_proper:
        issues.append(("严重", "专名丢失", "、".join(sorted(lost_proper.elements())[:6])))

    lost_quotes = a["引号内容"] - b["引号内容"]
    if lost_quotes:
        issues.append(("中", "引号原话被改写", "、".join(list(lost_quotes.elements())[:3])))

    dn = b["否定词"] - a["否定词"]
    if dn < 0:
        issues.append(("严重", "否定被删除 %d 处" % (-dn),
                       "原文 %d → 改写后 %d，「不保证」变「保证」就是事实翻转" % (a["否定词"], b["否定词"])))
    elif dn > 0:
        issues.append(("中", "否定增多 %d 处" % dn,
                       "原文 %d → 改写后 %d，检查是否多加了否定" % (a["否定词"], b["否定词"])))

    dm = b["情态词"] - a["情态词"]
    if dm < 0:
        issues.append(("中", "情态词减少 %d 个" % (-dm),
                       "原文 %d → 改写后 %d，不确定度被抹平成断言" % (a["情态词"], b["情态词"])))

    lost_cond = sum((a["必要条件"] - b["必要条件"]).values())
    added_cond = sum((b["充分条件"] - a["充分条件"]).values())
    if lost_cond and added_cond:
        issues.append(("严重", "条件强度被改写",
                       "必要条件减少 %d 处、充分条件增加 %d 处；核对“只有…才”是否被写成“即可”" % (lost_cond, added_cond)))
    elif lost_cond:
        issues.append(("中", "必要条件减少 %d 处" % lost_cond,
                       "核对发布前提、门槛或授权条件是否仍然成立"))
    elif added_cond:
        issues.append(("中", "充分条件增加 %d 处" % added_cond,
                       "核对是否把可能性写成了保证"))

    lost_scope = sum((a["范围词"] - b["范围词"]).values())
    added_scope = sum((b["范围词"] - a["范围词"]).values())
    if lost_scope:
        issues.append(("中", "范围词减少 %d 处" % lost_scope,
                       "如“至少3项”变“3项”，数量口径可能改变"))
    elif added_scope:
        issues.append(("中", "范围词增加 %d 处" % added_scope,
                       "核对是否新增了原文没有的限定或扩大了范围"))

    lost_protected = a["受保护"] - b["受保护"]
    added_protected = b["受保护"] - a["受保护"]
    if lost_protected:
        issues.append(("严重", "受保护内容丢失",
                       "、".join(sorted(lost_protected.elements())[:5])))
    if added_protected:
        issues.append(("中", "受保护内容新增",
                       "、".join(sorted(added_protected.elements())[:5])))

    for t in load_glossary():
        src, bad = t["src"], t.get("bad", [])
        if src in before:
            hits = [w for w in bad if w in after]
            if hits:
                issues.append(("严重", "术语被回译错乱", "%s → %s" % (src, "、".join(hits))))
            elif src not in after:
                issues.append(("中", "术语原形消失", src))

    return issues, a, b


# ---------------- 结构指标（不给分数，只给可对比的量） ----------------

CONNECT_HEAD = (
    "首先", "其次", "再次", "此外", "然而", "因此", "所以", "综上", "总之",
    "总的来说", "换句话说", "值得注意的是", "不可否认", "毫无疑问", "与此同时",
)
EMPTY_WORD = (
    "赋能", "闭环", "抓手", "维度", "生态", "助力", "彰显", "奠定", "注入",
    "打造", "全方位", "深层次", "新台阶", "新高度", "高质量发展",
)

# 参考区间。**来自外部项目 ai-patina 的经验阈值，未经本机朱雀验证**，
# 只用来判断"往人的一侧走了没有"，不要当通过标准。
TARGET = {
    "句长CV": (0.45, "越高越好", "≥0.45"),
    "短句占比%": (12.0, "越高越好", "≥12%"),
    "长句占比%": (5.0, "越高越好", "≥5%"),
    "段落CV": (0.40, "越高越好", "≥0.40"),
    "段首连接词%": (10.0, "越低越好", "≤10%"),
    "空转大词": (0, "越低越好", "=0"),
    "枚举标记": (0, "越低越好", "=0"),
}


def _stats(vals):
    if not vals:
        return 0.0, 0.0
    mean = sum(vals) / len(vals)
    var = sum((v - mean) ** 2 for v in vals) / len(vals)
    return mean, (var ** 0.5) / mean if mean else 0.0


def structure_metrics(text):
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    flat = re.sub(r"\s+", "", text)
    sents = [s for s in re.split(r"(?<=[。！？；!?;])", flat) if len(s) > 1]
    lens = [len(s) for s in sents]
    _, len_cv = _stats(lens)
    n = len(sents) or 1
    short = sum(1 for x in lens if x <= 10) / n * 100
    long_ = sum(1 for x in lens if x >= 45) / n * 100
    plens = [len(p) for p in paras]
    _, para_cv = _stats(plens)
    head_conn = sum(1 for p in paras if p.startswith(CONNECT_HEAD)) / (len(paras) or 1) * 100
    empty = sum(flat.count(w) for w in EMPTY_WORD)
    enum = len(ENUM.findall(flat))
    return {
        "句长CV": round(len_cv, 2),
        "短句占比%": round(short, 1),
        "长句占比%": round(long_, 1),
        "段落CV": round(para_cv, 2),
        "段首连接词%": round(head_conn, 1),
        "空转大词": empty,
        "枚举标记": enum,
        "_句数": len(sents),
        "_段数": len(paras),
        "_字数": count_cjk(text),
    }


def _better(key, val):
    tgt, _, _ = TARGET[key]
    if key in ("句长CV", "短句占比%", "长句占比%", "段落CV"):
        return val >= tgt
    return val <= tgt


def print_metrics(one, two=None):
    if two is None:
        print("=" * 62)
        print("结构指标：%d 字 / %d 段 / %d 句" % (one["_字数"], one["_段数"], one["_句数"]))
        print("=" * 62)
        for k, (tgt, _, desc) in TARGET.items():
            ok = "达标" if _better(k, one[k]) else "偏低" if k not in ("段首连接词%", "空转大词", "枚举标记") else "偏高"
            print("  %-12s %8s   参考 %-8s %s" % (k, one[k], desc, ok))
    else:
        print("=" * 62)
        print("结构指标对比   %d 字 → %d 字" % (one["_字数"], two["_字数"]))
        print("=" * 62)
        print("  %-14s %8s %8s %8s   %s" % ("", "改前", "改后", "差值", "方向"))
        good = bad = 0
        for k in TARGET:
            a, b = one[k], two[k]
            d = b - a
            if abs(d) < 0.01:
                mark = "持平"
            elif _better(k, b) and not _better(k, a):
                mark, good = "改善", good + 1
            elif _better(k, a) and not _better(k, b):
                mark, bad = "退步", bad + 1
            else:
                mark = "改善" if (d > 0) == (_better(k, 1e9)) else "退步"
                if mark == "改善":
                    good += 1
                else:
                    bad += 1
            print("  %-14s %8s %8s %+8.2f   %s" % (k, a, b, d, mark))
        print()
        print("%d 项改善 / %d 项退步" % (good, bad))
        if bad > good:
            print("结构信号在往机器的一侧走，别测，先回头重改。")
        else:
            print("方向对。但这只是结构信号，不是通过率——最终以朱雀为准。")
    print()


# ---------------- 输出 ----------------


def print_semantic(rows, chars):
    total = sum(r["score"] for r in rows if r["score"] > 0)
    bad = [r for r in rows if r["tags"]]
    print("=" * 60)
    print("语义重构体检：%d 字 / %d 段 / 命中 %d 段" % (chars, len(rows), len(bad)))
    print("体检总分 %0.1f（越低越好；>60 说明问题在结构层，换词没用）" % total)
    print("=" * 60)
    for r in sorted(bad, key=lambda x: -x["score"])[:12]:
        print("\n段 %-3d %3d 字  分 %5.1f  具体锚 %d" % (r["idx"], r["chars"], r["score"], r["concrete"]))
        for kind, ev in r["tags"][:4]:
            name, fix = KIND_LABEL.get(kind, (kind, ""))
            print("  · %-8s %s" % (name, ev))
        kinds = {k for k, _ in r["tags"]}
        for k in kinds:
            if k in KIND_LABEL:
                print("    → " + KIND_LABEL[k][1])
    if not bad:
        print("\n结构层没找到可下手的地方。")
    print()


def print_fidelity(issues, a, b):
    print("=" * 60)
    print("保真审计：%d 字 → %d 字（%+d）" % (a["汉字数"], b["汉字数"], b["汉字数"] - a["汉字数"]))
    print("=" * 60)
    if not issues:
        print("硬事实全部对齐：数字、单位、专名、引号、否定、情态、条件、范围与受保护内容都没有变化。")
    else:
        sev = [i for i in issues if i[0] == "严重"]
        for lvl, name, detail in issues:
            mark = "!!" if lvl == "严重" else "  "
            print("%s [%s] %s" % (mark, lvl, name))
            if detail:
                print("      " + detail)
        print()
        if sev:
            print("有 %d 处严重问题，这一版不能交付。" % len(sev))
        else:
            print("没有严重问题，但有几处要人工看一眼。")
    print()


BT_VIA = {
    "ja": ("日语", "语序与中文差异最大，打散结构最彻底；术语错乱率中等"),
    "de": ("德语", "长句复合结构，能拉开句长分布；术语错乱率低"),
    "ru": ("俄语", "格变化带来大量语序重排；可读性损失最大"),
    "en": ("英语", "不推荐：中英训练语料重合度高，去指纹效果差"),
}


def print_bt_prompt(path, via):
    text = open(path, encoding="utf-8").read()
    lang, note = BT_VIA.get(via, (via, ""))
    print("把下面这段发给任意翻译通道（模型/翻译软件都行），要求：")
    print("1) 逐段翻译成%s，保留段落顺序与编号；2) 不要润色、不要补全、不要解释；" % lang)
    print("3) 拿回译文后，再让同一个通道译回中文，同样不加修饰；")
    print("4) 译回来的中文用 fidelity 子命令对原稿核一遍，再按 S1–S4 重写。")
    print()
    print("注意：%s" % note)
    print("-" * 60)
    for i, p in enumerate(split_paras(text), 1):
        print("[%02d] %s" % (i, p))
    print("-" * 60)


# ---------------- 经验锚体检 ----------------
# 校准来源：6 篇真实过线样本（综合风险 0.0 / 0.0 / 0.0 / 0.186）与 4 篇未过线样本
# （1.0 / 1.0 / 1.0 / 0.5474）。属小样本阈值，不是保证；指标全部可复现。
# 两条路线互不相同：经验锚靠唯一时空与人物，反推荐骨架靠条件判断与直接表态。

ANCHOR_TIME = re.compile(
    r"(那天|这天|当天|那天下午|那天晚上|上个|上周|去年|今年|前年|周[一二三四五六日末]|"
    r"\d+月|\d+日|\d+号|\d+点|上午|下午|中午|傍晚|晚上|凌晨|后来|"
    r"第[一二三四五六七八九十\d]+天|半[个天]?钟头|一会儿)")
ANCHOR_DIALOG = re.compile(
    r"[“\"「][^”\"」]{2,}[”\"」]|(他说|我说|她说|问他|问我|问她|跟我说|"
    r"说这个|没说话|没接话|没答应|说的是)")
ANCHOR_PERSON = re.compile(
    r"(表哥|表姐|姑姑|舅舅|嫂子|师傅|老板|同事|同学|朋友|邻居|客户|领导|队长|"
    r"老师|医生|司机|徒弟|女方|男方|儿子|女儿|父亲|母亲|老婆|老公|孩子|组长|"
    r"用户|对方|编辑|审稿人|负责人|代理|小[周王李张刘陈杨黄赵吴])")
ANCHOR_OBJECT = re.compile(
    r"(杯子|水杯|椅子|桌子|桌腿|抽屉|纸箱|手机|钥匙|雨伞|饭盒|电脑|盒子|铁盒|"
    r"袋子|瓶子|刀子|笔|本子|衬衫|扣子|鞋|轮胎|内胎|闸|锁|窗户|门|台灯|床|"
    r"沙发|碗|筷子|盘子|锅|胶水|撬棍|气门芯|数据线|打火机|药盒|指甲|抹布|毛巾|"
    r"屏幕|显示器|窗口|文件夹|文件|终端|命令行|键盘|鼠标|浏览器|输入框|"
    r"截图|日志|备份包|通知|按钮|表格|页面|链接|目录|脚本|压缩包)")
ANCHOR_ABSTRACT = re.compile(
    r"(应该|建议|需要|可以|往往|通常|容易|值得|关键|重要|核心|本质|意味着|体现|"
    r"反映|有助于|有利于|总之|综上|整体上|一般来说|值得注意的是|不难发现)")
ANCHOR_ANTI = re.compile(
    r"(先说|先说清楚|先说不用|不用装|别装|别买|不要买|不适合|不建议|没必要|"
    r"别(?:折腾|用|急|慌|担心|指望|买|装)|不需要|如果.{0,12}就别|指望.{0,12}的|"
    r"这三种|这两种|除此之外)")
ANCHOR_COND = re.compile(
    r"(如果|要是|假如|只要|除非|凡是|一旦|不管|无论|这[一二三四五]种|两种|三种|"
    r"只有.{0,15}才|前提是|前提|否则|之外|还有一种|剩下的)")

ANCHOR_REF = {
    "经验锚": {"时间": 5.0, "对话": 5.0, "具体合计": 35.0, "抽象句占比": 8.0, "均句长": 22.0},
    "反推荐骨架": {"抽象句占比": 10.0, "反推荐": 1.0, "条件": 2.0, "均句长": 26.0},
}


def anchors(text):
    """统计经验锚指标。密度按汉字数折算到每千字。"""
    body = re.sub(r"\s+", "", text)
    n = max(count_cjk(body), 1)
    per_k = n / 1000.0
    sents = [s for s in re.split(r"[。！？；\n]", body) if s.strip()]
    hits = {
        "时间": len(ANCHOR_TIME.findall(body)),
        "对话": len(ANCHOR_DIALOG.findall(body)),
        "人物": len(ANCHOR_PERSON.findall(body)),
        "物件": len(ANCHOR_OBJECT.findall(body)),
        "抽象句": len(ANCHOR_ABSTRACT.findall(body)),
        "反推荐": len(ANCHOR_ANTI.findall(body)),
        "条件": len(ANCHOR_COND.findall(body)),
    }
    return {
        "汉字数": n,
        "句数": len(sents),
        "时间": round(hits["时间"] / per_k, 1),
        "对话": round(hits["对话"] / per_k, 1),
        "人物": round(hits["人物"] / per_k, 1),
        "物件": round(hits["物件"] / per_k, 1),
        "具体合计": round((hits["时间"] + hits["人物"] + hits["物件"]) / per_k, 1),
        "抽象句占比": round(100.0 * hits["抽象句"] / max(len(sents), 1), 1),
        "反推荐": hits["反推荐"],
        "条件": hits["条件"],
        "均句长": round(n / max(len(sents), 1), 1),
    }


def anchor_verdict(m):
    """判定该走哪条路线、是否达标、缺什么。"""
    narrative_gap = []
    if m["时间"] < ANCHOR_REF["经验锚"]["时间"]:
        narrative_gap.append("时间锚 %.1f/千字（参考 ≥%.0f）" % (m["时间"], ANCHOR_REF["经验锚"]["时间"]))
    if m["对话"] < ANCHOR_REF["经验锚"]["对话"]:
        narrative_gap.append("对话标记 %.1f/千字（参考 ≥%.0f）" % (m["对话"], ANCHOR_REF["经验锚"]["对话"]))
    if m["具体合计"] < ANCHOR_REF["经验锚"]["具体合计"]:
        narrative_gap.append("具体合计 %.1f/千字（参考 ≥%.0f：时间＋人物＋物件，"
                             "只有操作时间不算场景）" % (m["具体合计"], ANCHOR_REF["经验锚"]["具体合计"]))
    if m["抽象句占比"] > ANCHOR_REF["经验锚"]["抽象句占比"]:
        narrative_gap.append("抽象句占比 %.1f%%（参考 ≤%.0f%%）" % (m["抽象句占比"], ANCHOR_REF["经验锚"]["抽象句占比"]))
    if m["均句长"] > ANCHOR_REF["经验锚"]["均句长"]:
        narrative_gap.append("均句长 %.1f（参考 ≤%.0f）" % (m["均句长"], ANCHOR_REF["经验锚"]["均句长"]))

    info_gap = []
    if m["抽象句占比"] > ANCHOR_REF["反推荐骨架"]["抽象句占比"]:
        info_gap.append("抽象句占比 %.1f%%（参考 ≤%.0f%%）" % (m["抽象句占比"], ANCHOR_REF["反推荐骨架"]["抽象句占比"]))
    if m["反推荐"] < ANCHOR_REF["反推荐骨架"]["反推荐"]:
        info_gap.append("反推荐表态 %d 处（参考 ≥1）" % m["反推荐"])
    if m["条件"] < ANCHOR_REF["反推荐骨架"]["条件"]:
        info_gap.append("条件判断 %d 处（参考 ≥2）" % m["条件"])
    if m["均句长"] > ANCHOR_REF["反推荐骨架"]["均句长"]:
        info_gap.append("均句长 %.1f（参考 ≤%.0f）" % (m["均句长"], ANCHOR_REF["反推荐骨架"]["均句长"]))

    if not narrative_gap:
        return {"route": "经验锚", "ok": True, "gap": [], "other_gap": info_gap,
                "narrative_gap": 0, "info_gap": len(info_gap)}
    if not info_gap:
        return {"route": "反推荐骨架", "ok": True, "gap": [], "other_gap": narrative_gap,
                "narrative_gap": len(narrative_gap), "info_gap": 0}
    closer = "经验锚" if len(narrative_gap) <= len(info_gap) else "反推荐骨架"
    return {"route": closer, "ok": False,
            "gap": narrative_gap if closer == "经验锚" else info_gap,
            "other_gap": info_gap if closer == "经验锚" else narrative_gap,
            "narrative_gap": len(narrative_gap), "info_gap": len(info_gap)}


def print_anchors(m, v):
    print("=" * 62)
    print("经验锚体检：%d 字 / %d 句" % (m["汉字数"], m["句数"]))
    print("=" * 62)
    print("  时间锚        %6.1f /千字      对话标记      %6.1f /千字" % (m["时间"], m["对话"]))
    print("  人物称谓      %6.1f /千字      具体物件      %6.1f /千字" % (m["人物"], m["物件"]))
    print("  具体合计      %6.1f /千字" % m["具体合计"])
    print("  抽象句占比    %6.1f %%          均句长        %6.1f" % (m["抽象句占比"], m["均句长"]))
    print("  反推荐表态    %6d 处            条件判断      %6d 处" % (m["反推荐"], m["条件"]))
    print("-" * 62)
    if v["ok"]:
        print("判定：%s 路线达标（按 %s 的参考区间）" % (v["route"], v["route"]))
        if v["other_gap"]:
            print("另一条路线未达标，正常：")
            for g in v["other_gap"]:
                print("  · " + g)
    else:
        print("判定：两条路线都未达标（经验锚缺 %d 项，反推荐骨架缺 %d 项）"
              % (v["narrative_gap"], v["info_gap"]))
        print("较接近：%s，缺口：" % v["route"])
        for g in v["gap"]:
            print("  · " + g)
        if v["other_gap"]:
            print("另一条路线缺口：")
            for g in v["other_gap"]:
                print("  · " + g)
        print()
        print("说明：这些是密度参考，不是分数预测。补锚点必须用真实材料，")
        print("      编造经历会违反合同，也不能解决指称不唯一的问题。")
        print("      两条都接近时，看手上有没有第一手材料：有就走经验锚，")
        print("      只有产品事实就走反推荐骨架。")
    print("=" * 62)


# ---------------- 场景白描 / 复盘讲述 ----------------
# 校准来源（真实检测，见 data/cases.jsonl）：
#   过线 0.0：tests/longform/L5_相亲、L6_辞职、W2_修车摊_单场景
#   未过线 1.0：2026-11-17 同题复盘稿（两版）、评测稿、说明文、评论、宣传稿
# 复盘稿把具体合计从 13.5 堆到 34.2、抽象句占比压到 0，仍是 100%。
# 差别不在密度，在作者有没有站出来解释、评价、总结：过线稿几乎只写
# 动作、对话、物件和沉默，复盘稿写的是"我当时怎么想、这说明什么"。
# 本检查只服务 firsthand / narrative 路线；product_facts 路线请用
# anchors 的反推荐判定，不要拿本命令否决它。

TELL_COGNITION = re.compile(
    r"(我(?:当时|后来|现在)?(?:意识到|才明白|才发现|才知道|没意识到|"
    r"以为|觉得|想明白|看出来|盯着|停下来|把.{0,12}当成)|"
    r"当时我没|后来我(?:发现|才)|我没想|我这才)")
TELL_REASON = re.compile(
    r"(所以|因此|这说明|这意味着|原因是|差别(?:在|不在)|问题(?:在|是|问错了)|"
    r"这不算|不是.{0,14}而是|换句话说|也就是说|结论(?:是|很清楚|只限)|"
    r"总之|综上|回到|该看的是|其实|实际上|本质上|答案是|"
    r"说明(?:了|的是)|表明|证明|由此可见|两个维度|把.{0,10}当成|"
    r"回答的是|描述的是|指的是|前提是|前提是|换句话说)")
TELL_JUDGE = re.compile(
    r"(应该|值得|重要的是|关键(?:在|是)|错了|不对|不够|更准|更好|"
    r"更有效|没意义|没用|白花|划算|不成立|"
    r"最先被|往往会|并不|恰恰|正是|几乎|通常|一般来说|不难发现)")
TELL_ABSTRACT = re.compile(
    r"(指标|观测|置信度|概率|结论|前提是|前提条件|口径|维度|层面|角度|"
    r"评价标准|质量|证据|线索|特征|判定|样本|阈值|模型|引擎|"
    r"本质上|整体(?:上|来看)|从.{0,8}看)")
TELL_WORK = re.compile(
    r"(日志|脚本|终端|JSON|json|txt|送检|检测|检测器|风险|置信度|"
    r"版本|定稿|改稿|原稿|合同|字段|审阅|阈值|cases|朱雀|字节数|输入框)")
TELL_CLOSING = re.compile(
    r"(总之|综上|回到|该看的是|结论|这两件事|我不会|值得|说明|"
    r"分数|区别|差别|所以|因此|答案是|能不能当)")

RESPONSE = re.compile(
    r"[“\"「][^”\"」]{2,}[”\"」]|(点头|没接话|没吭声|没说话|没答应|"
    r"接过|接过去|放下|站起来|蹲下|蹲回去|看了.{0,6}一眼|抬了下下巴|"
    r"搬正|抱回家|递给|说了声|说了句|应了|回身|错过去|没动|"
    r"一一答|答得|没接|踢了|夹了|摆桌上|放回去|合上)")
OTHER = re.compile(
    r"(他|她|对方|表哥|表姐|姑姑|师傅|老板|同事|组长|小周|老陈|徒弟|"
    r"女方|客户|那个人|邻居|朋友|用户|编辑|审稿人|女方|男方|队长)")
UNIQUE_PLACE = re.compile(
    r"(腿上|椅子上|桌腿朝上|最上面一颗|墙边|最后一行|最后一句|"
    r"朝上|底下|角上|椅子旁边|工位上|门口|桌下|盒子里)")

SCENE_REF = {"讲述句占比": 12.0, "他者反应句": 3, "唯一指称": 1}


def scene(text):
    """判定 firsthand 路线是场景白描还是复盘讲述，并列出可改的句子。"""
    sents = [s for s in re.split(r"[。！？；\n]", text) if s.strip()]
    sents = [s.strip() for s in sents]
    tell = []
    response = 0
    for s in sents:
        hit = [name for name, rx in
               (("元认知", TELL_COGNITION), ("推论/总结", TELL_REASON),
                ("评价", TELL_JUDGE), ("抽象议论", TELL_ABSTRACT))
               if rx.search(s)]
        if hit:
            tell.append((s, hit))
        if OTHER.search(s) and RESPONSE.search(s):
            response += 1
    tail = "".join(sents[-2:])
    return {
        "句数": len(sents),
        "讲述句": len(tell),
        "讲述句占比": round(100.0 * len(tell) / max(len(sents), 1), 1),
        "他者反应句": response,
        "唯一指称": len(UNIQUE_PLACE.findall(text)),
        "结尾收束": bool(TELL_CLOSING.search(tail)),
        "稿务自指": len(TELL_WORK.findall(text)),
        "讲述样例": [s[:46] for s, _ in tell[:6]],
    }


def scene_verdict(m):
    gap = []
    if m["讲述句占比"] > SCENE_REF["讲述句占比"]:
        gap.append("讲述句占比 %.1f%%（参考 ≤%.0f%%）：删掉解释、评价、因果和总结，只留动作与对话"
                   % (m["讲述句占比"], SCENE_REF["讲述句占比"]))
    if m["他者反应句"] < SCENE_REF["他者反应句"]:
        gap.append("他者反应句 %d（参考 ≥%d）：补一个在场的人，让他做一件有后果的事，别人再作出反应"
                   % (m["他者反应句"], SCENE_REF["他者反应句"]))
    if m["唯一指称"] < SCENE_REF["唯一指称"]:
        gap.append("唯一指称 %d（参考 ≥%d）：把品类换成位置与状态，如「她把包放在腿上，没放椅子上」"
                   % (m["唯一指称"], SCENE_REF["唯一指称"]))
    if m["结尾收束"]:
        gap.append("结尾在收束：删掉最后一段的总结/回扣，停在一个人做完的动作上")
    return {
        "kind": "场景白描" if not gap else "复盘讲述",
        "ok": not gap,
        "gap": gap,
        "note": ("写稿、改稿、送检过程本身是高危题材：历史同类稿全部 1.0。"
                 if m["稿务自指"] >= 3 else ""),
    }


def print_scene(m, v):
    print("=" * 62)
    print("场景体检（仅用于 firsthand / narrative 路线）：%d 句" % m["句数"])
    print("=" * 62)
    print("  讲述句        %3d 句 / %5.1f %%      他者反应句    %3d 句"
          % (m["讲述句"], m["讲述句占比"], m["他者反应句"]))
    print("  唯一指称      %3d 处              结尾收束      %s"
          % (m["唯一指称"], "是" if m["结尾收束"] else "否"))
    print("  稿务自指      %3d 处" % m["稿务自指"])
    print("-" * 62)
    print("判定：%s" % v["kind"])
    if v["ok"]:
        print("按样本校准区间达标。仍需实测定稿，本命令不预测分数。")
    else:
        for g in v["gap"]:
            print("  · " + g)
        if m["讲述样例"]:
            print()
            print("  讲述句样例（逐句改成动作或对话，或整句删）：")
            for s in m["讲述样例"]:
                print("    - " + s)
        if v["note"]:
            print()
            print("  " + v["note"])
    print("  说明：product_facts 路线请看 anchors 的反推荐判定，不用本门禁。")
    print("=" * 62)


def main():
    ap = argparse.ArgumentParser(description="语义重构体检 / 回译保真审计 / 经验锚体检 / 场景体检")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("semantic", help="段落级语义重构体检")
    s.add_argument("file")

    f = sub.add_parser("fidelity", help="比对改写/回译前后的硬事实；有严重问题时退出码为1")
    f.add_argument("before")
    f.add_argument("after")
    f.add_argument("--json", action="store_true", help="输出机器可读 JSON，便于脚本做发布门禁")

    b = sub.add_parser("bt-prompt", help="生成小语种回译的翻译指令")
    b.add_argument("file")
    b.add_argument("--via", default="ja", choices=list(BT_VIA))

    m = sub.add_parser("metrics", help="结构指标（不给分数，可两版对比）")
    m.add_argument("before")
    m.add_argument("after", nargs="?")

    a = sub.add_parser("anchors", help="经验锚体检：判定走叙事路线还是反推荐骨架，列出缺口")
    a.add_argument("file")
    a.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    a.add_argument("--strict", action="store_true", help="未达标时退出码为1，可做交付门禁")

    sc = sub.add_parser("scene", help="场景体检：firsthand 路线区分场景白描与复盘讲述")
    sc.add_argument("file")
    sc.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    sc.add_argument("--strict", action="store_true", help="判定为复盘讲述时退出码为1")

    args = ap.parse_args()

    if args.cmd == "semantic":
        text = open(args.file, encoding="utf-8").read()
        rows = audit_text(text)
        print_semantic(rows, count_cjk(text))

    elif args.cmd == "fidelity":
        before = open(args.before, encoding="utf-8").read()
        after = open(args.after, encoding="utf-8").read()
        issues, a, b2 = fidelity(before, after)
        if args.json:
            payload = {"before_chars": a["汉字数"], "after_chars": b2["汉字数"],
                       "delta": b2["汉字数"] - a["汉字数"],
                       "issues": [{"level": lvl, "type": name, "detail": detail}
                                  for lvl, name, detail in issues],
                       "severe": sum(1 for lvl, _, _ in issues if lvl == "严重")}
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 1 if payload["severe"] else 0
        print_fidelity(issues, a, b2)
        return 1 if any(lvl == "严重" for lvl, _, _ in issues) else 0

    elif args.cmd == "bt-prompt":
        print_bt_prompt(args.file, args.via)

    elif args.cmd == "metrics":
        one = structure_metrics(open(args.before, encoding="utf-8").read())
        if args.after:
            two = structure_metrics(open(args.after, encoding="utf-8").read())
            print_metrics(one, two)
        else:
            print_metrics(one)

    elif args.cmd == "anchors":
        mt = anchors(open(args.file, encoding="utf-8").read())
        vd = anchor_verdict(mt)
        if args.json:
            print(json.dumps({"metrics": mt, "verdict": vd}, ensure_ascii=False, indent=2))
        else:
            print_anchors(mt, vd)
        return 1 if (args.strict and not vd["ok"]) else 0

    elif args.cmd == "scene":
        mt = scene(open(args.file, encoding="utf-8").read())
        vd = scene_verdict(mt)
        if args.json:
            print(json.dumps({"metrics": mt, "verdict": vd}, ensure_ascii=False, indent=2))
        else:
            print_scene(mt, vd)
        return 1 if (args.strict and not vd["ok"]) else 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
