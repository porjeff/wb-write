#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中文文本 AI 痕迹量化诊断。

用法:
    python analyze.py <文件路径>
    python analyze.py <文件路径> --profile xiaohongshu
    python analyze.py --text "直接传入文本"

输出可量化指标 + 阈值判定 + 问题清单。纯标准库，无第三方依赖。
指标依据：朱雀/Turnitin/GPTZero 公开的 perplexity、burstiness、N-gram 特征描述。

局限（使用时须知）：
- 启发式自检工具，不是检测器复刻，不能预测任何平台的真实判定结果。
- 未加引号的"禁用词罗列"（如规则文档里列举"首先/其次"）会被计入统计，属已知误报。
- 文本 <80 字时统计指标不稳定，脚本会提示"仅供参考"。
- 中英混排、大量代码/表格的技术文档建议加 --profile docs。
"""

import argparse
import json
import os
import re
import statistics
import sys

# ---------- 阈值 ----------

# 句长标准差：AI 典型 5-7，人类 12-15（中文按字数计）
STD_AI_MAX = 7.0
STD_HUMAN_MIN = 10.0

# burstiness = std/mean：AI <0.15，人类 >0.3
BURST_AI_MAX = 0.15
BURST_HUMAN_MIN = 0.28

# 破折号密度：每千字允许上限
EMDASH_PER_1000 = 3.3

# 10-20 字句子占比：AI 常 >50%
MID_BAND_AI_MIN = 0.50

# 段落长度均匀度（段字长标准差的相对值）：越低越像 AI
PARA_UNIFORM_AI_MAX = 0.25

# ---------- 词表 ----------

TEMPLATE_CONNECTORS = [
    "首先", "其次", "再次", "最后", "此外", "另外", "综上", "综上所述",
    "总而言之", "总之", "由此可见", "与此同时", "值得注意的是", "值得一提的是",
    "不可否认", "毋庸置疑", "众所周知", "一方面", "另一方面", "因此",
    "从而", "进而", "基于此", "鉴于此", "在此基础上",
]

AI_WORDS = [
    "赋能", "抓手", "闭环", "底层逻辑", "颗粒度", "对标", "沉淀", "拉齐",
    "触达", "心智", "链路", "组合拳", "护城河", "顶层设计", "落地",
    "助力", "提质增效", "精细化", "全方位", "打造", "构建", "引领",
    "驱动", "融合创新", "场景化", "一站式", "智能化", "数字化转型",
    "深度融合", "生态", "矩阵", "势能", "壁垒", "范式", "维度",
    "至关重要", "举足轻重", "显著提升", "极大提升", "充分发挥",
    "有效提升", "不断加强", "持续推进", "深度赋能",
]

HEDGES = [
    "在一定程度上", "某种程度上", "相对而言", "一般来说", "总体而言",
    "客观来说", "应该说", "可以说", "不难发现", "不难看出", "众所周知",
]

BOOSTERS = [
    "极其", "极为", "十分", "非常", "深深地", "真正地", "彻底", "完全",
    "极大地", "显著地", "从根本上", "必然", "势必", "无疑", "毫无疑问",
]

EMPTY_TAILS = [
    "奠定了坚实的基础", "奠定坚实基础", "迈上新台阶", "翻开新篇章",
    "注入新动能", "提供有力支撑", "指明了方向", "具有重要意义",
    "具有深远影响", "未来可期", "让我们共同期待", "拭目以待",
    "写下浓墨重彩的一笔", "交出亮眼答卷", "跑出加速度",
]

FALSE_AGENCY_HINTS = [
    "问题得到解决", "投诉变成了", "数据说明了一切", "市场给出了答案",
    "时间证明", "事实证明", "趋势表明", "需求推动", "技术改变了",
    "决定浮出水面", "共识正在形成", "焦虑蔓延", "信心回归",
]

# 公文/企业文书的四字排比套话（连用即典型 AI 或套模板痕迹）
GOV_CLICHES = [
    "高度重视", "精心组织", "周密部署", "扎实推进", "狠抓落实",
    "聚焦重点", "持续发力", "久久为功", "问题导向", "压实责任",
    "统筹推进", "多措并举", "标本兼治", "举一反三", "压实责任",
    "提质增效", "行稳致远", "蹄疾步稳", "凝心聚力", "砥砺前行",
    "高质量发展", "再上新台阶", "开创新局面", "谱写新篇章",
]

# 机械枚举标记：真人很少连续用"第一/第二/第三"起句
ENUM_MARKERS = ["第一，", "第二，", "第三，", "第四，",
                "一是", "二是", "三是", "四是",
                "其一", "其二", "其三"]

REPORT_ARTIFACTS = [
    "以下是改写", "以下是润色", "以下是优化", "希望对你有帮助",
    "如有疑问", "欢迎随时", "综上所述本文", "本文将从", "接下来我们将",
    "让我们深入", "下面我们来", "如前所述", "上文提到",
]


def split_sentences(text):
    """按中文句末标点切句，保留长度信息。"""
    # 去掉 markdown 代码块与链接目标，避免干扰统计
    cleaned = re.sub(r"```.*?```", "", text, flags=re.S)
    cleaned = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", cleaned)
    cleaned = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", cleaned)
    cleaned = re.sub(r"^#{1,6}\s*", "", cleaned, flags=re.M)
    parts = re.split(r"[。！？!?…]+|\n{2,}", cleaned)
    out = []
    for p in parts:
        p = p.strip()
        p = re.sub(r"\s+", "", p)
        if len(p) >= 2:
            out.append(p)
    return out


def count_cjk(text):
    return len(re.findall(r"[\u4e00-\u9fff]", text))


def strip_quoted(text):
    """把引号内/代码块内的内容替换为等长占位符。

    自引用豁免：文中引用他人原话、举例说明"AI 可能这样写"时，
    不应被判为作者自己的 AI 腔。占位符保持字符数，避免影响句长统计。
    """
    def blank(m):
        inner = m.group(0)
        return "○" * len(inner)

    patterns = [
        r"```.*?```",           # 代码块
        r"「[^」]{0,200}」",      # 直角引号
        r"“[^”]{0,200}”",        # 弯引号
        r"『[^』]{0,200}』",
    ]
    out = text
    for p in patterns:
        out = re.sub(p, blank, out, flags=re.S)
    # 半角双引号：成对出现才豁免（避免把英文缩写当引号）
    out = re.sub(r'"[^"\n]{2,200}"', blank, out)
    return out


def strip_markdown(text):
    """剔除 markdown 结构，避免表格/列表污染句长与密度统计。

    技术文档天然多表格、多短行、多破折号；不做这一步会把正常文档误判为 AI 腔。
    """
    lines = []
    for line in text.split("\n"):
        s = line.strip()
        if not s:
            lines.append("")
            continue
        if s.startswith("|"):            # 表格行
            continue
        if re.match(r"^[-*_]{3,}$", s):  # 分隔线
            continue
        s = re.sub(r"^#{1,6}\s*", "", s)         # 标题符号
        s = re.sub(r"^[-*+]\s+", "", s)          # 无序列表
        s = re.sub(r"^\d+[.)]\s+", "", s)        # 有序列表
        s = re.sub(r"^\s*[-*]\s+\[[ x]\]\s*", "", s)  # 任务列表
        s = s.replace("`", "")
        lines.append(s)
    return "\n".join(lines)


# ---------- 场景阈值 ----------
# 与 references/platform-profiles.md 的容忍度矩阵保持一致。
# 键：是否跳过/放宽某类检查
PROFILE_TUNING = {
    "general":      {},
    "wechat":       {"emdash": 3.3, "bold": 12},
    "xiaohongshu":  {"emdash": 6.6, "bold": 99, "skip": {"缺少短句", "段落长度过匀"}},
    "douyin":       {"emdash": 99, "bold": 99, "skip": {"缺少长句", "段落长度过匀", "破折号过密"}},
    "report":       {"emdash": 3.3, "bold": 10},
    "gov":          {"emdash": 3.3, "bold": 8, "enum_exempt": True,
                     "aiword_exempt": {"抓手", "闭环", "对标", "落地", "赋能", "推进", "落实", "部署"}},
    "academic":     {"emdash": 3.3, "bold": 8,
                     "hedge_exempt": True, "aiword_exempt": {"显著", "生态", "维度", "范式"}},
    "marketing":    {"emdash": 3.3, "bold": 10},
    "docs":         {"emdash": 10, "bold": 99, "skip": {"缺少短句"}, "list_ok": True},
}



def analyze(text, profile="general"):
    text = text.strip()
    tuning = PROFILE_TUNING.get(profile, {})
    skip = tuning.get("skip", set())

    # 句长/密度统计用去结构的正文；字数用原文
    body = strip_markdown(text)

    total_chars = count_cjk(body)
    if total_chars == 0:
        return {"error": "未检测到中文字符"}

    sents = split_sentences(body)
    lens = [len(s) for s in sents] or [0]
    mean_len = statistics.mean(lens)
    std_len = statistics.pstdev(lens) if len(lens) > 1 else 0.0
    burst = (std_len / mean_len) if mean_len else 0.0

    mid_band = sum(1 for l in lens if 10 <= l <= 20) / len(lens) if lens else 0

    # 段落
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    para_lens = [count_cjk(p) for p in paras]
    para_cv = 0.0
    if len(para_lens) > 1:
        pm = statistics.mean(para_lens)
        if pm:
            para_cv = statistics.pstdev(para_lens) / pm

    # 词频（自引用豁免 + 场景词豁免）
    scan = strip_quoted(body)
    exempt = tuning.get("aiword_exempt", set())

    def hits(words):
        found = {}
        for w in words:
            if w in exempt:
                continue
            n = scan.count(w)
            if n:
                found[w] = n
        return found

    conn = hits(TEMPLATE_CONNECTORS)
    aiw = hits(AI_WORDS)
    hedge = {} if tuning.get("hedge_exempt") else hits(HEDGES)
    boost = hits(BOOSTERS)
    tails = hits(EMPTY_TAILS)
    agency = hits(FALSE_AGENCY_HINTS)
    artifacts = hits(REPORT_ARTIFACTS)

    emdash = text.count("—") + text.count("——")
    emdash_limit = tuning.get("emdash", EMDASH_PER_1000)
    emdash_per_1000 = emdash / (total_chars / 1000) if total_chars else 0
    bold = len(re.findall(r"\*\*[^*]+\*\*", text))
    para_list = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    bold_limit = tuning.get("bold", max(6, len(para_list) * 2))

    # 三连排比：顿号/逗号分隔的同构短语连续 3 项（粗略）
    triple = len(re.findall(r"[^，。；！？\n]{2,8}、[^，。；！？\n]{2,8}、[^，。；！？\n]{2,8}", text))

    # 公文四字套话连用
    gov_cliches = hits(GOV_CLICHES)

    # 机械枚举：（一是…二是…三是）或（第一，…第二，…第三，）
    enum_hits = 0
    for group in (ENUM_MARKERS[:4], ENUM_MARKERS[4:8], ENUM_MARKERS[8:]):
        n = sum(scan.count(m) for m in group)
        if n >= 2:                       # 连用两项以上即算
            enum_hits += n

    # 短句/长句
    short_n = sum(1 for l in lens if l <= 8)
    long_n = sum(1 for l in lens if l >= 35)

    issues = []

    def add(level, name, detail):
        if name in skip:
            return
        issues.append({"level": level, "item": name, "detail": detail})

    # ---- 判定 ----
    if std_len <= STD_AI_MAX:
        add("P1", "句长过于均匀", f"句长标准差 {std_len:.1f}（AI 典型 ≤7，真人 ≥10）")
    elif std_len < STD_HUMAN_MIN:
        add("P2", "句长变化偏小", f"句长标准差 {std_len:.1f}，接近真人下限但偏整齐")

    if burst <= BURST_AI_MAX:
        add("P1", "burstiness 过低", f"{burst:.2f}（AI 典型 <0.15，真人 >0.28）")
    elif burst < BURST_HUMAN_MIN:
        add("P2", "burstiness 偏低", f"{burst:.2f}")

    if mid_band >= MID_BAND_AI_MIN and len(lens) >= 8:
        add("P1", "中段句长堆积", f"{mid_band*100:.0f}% 的句子落在 10–20 字（AI 常 >50%）")

    if total_chars >= 400 and para_cv and para_cv <= PARA_UNIFORM_AI_MAX:
        add("P2", "段落长度过匀", f"段长变异系数 {para_cv:.2f}（越低越像模板排版）")

    conn_total = sum(conn.values())
    conn_density = conn_total / (total_chars / 1000) if total_chars else 0
    # 短文本密度不可靠：出现 1 处不算问题，需 ≥2 处或 ≥3 处
    if conn_total >= 3 or (conn_density >= 2 and conn_total >= 2):
        add("P0", "模板连接词", f"{conn_total} 处（{conn_density:.1f}/千字）：" + "、".join(conn))

    aiw_total = sum(aiw.values())
    aiw_density = aiw_total / (total_chars / 1000) if total_chars else 0
    # 误杀纪律的精确口径：
    #   - 单个词只出现 1 次 → 可能正常用词，只提示（P2）
    #   - 但若分散出现 ≥3 个不同 AI 词，说明整篇词汇体系被污染，仍算 P1
    #   - 有词重复出现，或密度 ≥3/千字 → P0/P1
    distinct = len(aiw)
    repeated = {w: n for w, n in aiw.items() if n >= 2}
    # 密度阈值同样要加次数门槛：178 字里 1 个词就 5.6/千字，不能只看密度
    if repeated or distinct >= 3 or (aiw_density >= 3 and aiw_total >= 3):
        top = sorted(aiw.items(), key=lambda x: -x[1])[:10]
        if (repeated and aiw_density >= 3) or (aiw_density >= 3 and aiw_total >= 3):
            lvl = "P0"
            note = ""
        else:
            lvl = "P1"                       # 多个不同词分散出现：词汇体系被污染
            note = "（各出现一次，但种类多，词汇体系受影响）"
        add(lvl, "AI 高频词", f"{aiw_total} 处/{distinct} 种（{aiw_density:.1f}/千字）："
            + "、".join(f"{w}×{n}" for w, n in top) + note)
    elif aiw_total:
        add("P2", "AI 高频词",
            f"{aiw_total} 处/{distinct} 种：" + "、".join(f"{w}×{n}" for w, n in aiw.items())
            + "（零星出现，可保留）")

    if hedge:
        add("P1", "模糊对冲", "、".join(f"{w}×{n}" for w, n in hedge.items()))
    if boost:
        add("P2", "空洞程度副词", "、".join(f"{w}×{n}" for w, n in boost.items()))
    if tails:
        add("P0", "拔高式套话收尾", "、".join(f"{w}×{n}" for w, n in tails.items()))
    if agency:
        add("P1", "假施动（无生命主语做人动作）", "、".join(f"{w}×{n}" for w, n in agency.items()))
    if artifacts:
        add("P0", "对话/草稿残留", "、".join(f"{w}×{n}" for w, n in artifacts.items()))

    if emdash_per_1000 > emdash_limit:
        add("P1", "破折号过密", f"{emdash} 个（{emdash_per_1000:.1f}/千字，本场景上限 {emdash_limit}）")

    if bold > bold_limit:
        add("P2", "加粗过密", f"{bold} 处加粗（本场景上限 {bold_limit}）")

    if triple and not tuning.get("list_ok"):
        add("P2", "三项排比偏多", f"{triple} 处三连并列")

    # 公文四字套话：3 处以上连用即典型模板腔（公文场景下不豁免，因为连用才是问题）
    gov_total = sum(gov_cliches.values())
    if gov_total >= 3:
        add("P0", "四字套话连用",
            f"{gov_total} 处：" + "、".join(f"{w}×{n}" if n > 1 else w for w, n in gov_cliches.items()))

    # 机械枚举：AI 最爱"第一第二第三"，真人很少这么起句
    # 但公文/制度类文本中"一是/二是""一、二、"是标准体例，不算 AI 腔
    if enum_hits >= 2 and not tuning.get("enum_exempt"):
        lvl = "P0" if enum_hits >= 3 else "P1"
        add(lvl, "机械枚举", f"{enum_hits} 处（第一/第二/一是/二是式起句）")

    if short_n == 0 and len(lens) >= 10:
        add("P1", "缺少短句", "全文无 ≤8 字的短句，节奏必然单调")
    if long_n == 0 and len(lens) >= 10:
        add("P2", "缺少长句", "全文无 ≥35 字的长句")

    # ---- 评分 ----
    # 扣分权重（经 18 篇语料校准）：P0 代表明确 AI 指纹，P1 代表节奏异常，P2 只是打磨项。
    weight = {"P0": 14, "P1": 7, "P2": 2}
    raw_deduct = sum(weight[i["level"]] for i in issues)

    # 长度归一化：同样 3 处套话，在 200 字里是重度污染，在 2000 字里是零星。
    # 以 400 字为基准，短文放大扣分，长文不缩小（避免长文漏判）。
    if total_chars < 400:
        length_factor = min(2.0, 400 / max(total_chars, 120))
    else:
        length_factor = 1.0
    score = 100 - raw_deduct * length_factor
    score = int(max(0, min(100, round(score))))

    # 一票否决：这些组合单独出现就足以判定为 AI 腔，不允许高分放行
    veto = []
    # 强指纹1：AI 词重复使用 + 模板连接词连用（A1/A3 类）
    if len(repeated) >= 2 and conn_total >= 3:
        veto.append("AI 词重复 + 模板连接词连用")
    # 强指纹2：句长极端均匀（标准差 ≤4 且 burstiness ≤0.15）（A8 类）
    if std_len <= 4.0 and burst <= 0.15 and len(lens) >= 6:
        veto.append("句长极端均匀（标准差≤4 且 burstiness≤0.15）")
    # 强指纹3：拔高式套话 + 意义拔高同时出现（A7 类公文腔）
    if tails and (gov_total >= 2 or conn_total >= 3):
        veto.append("拔高套话 + 模板腔并存")
    # 强指纹4：机械枚举 + 模板连接词（M3 类伪周报）
    if enum_hits >= 2 and (conn_total >= 2 or aiw_total >= 3):
        veto.append("机械枚举 + 模板/套话并存")
    # 强指纹5：机械枚举 + 句长偏整齐（结构模板化的典型组合）
    if enum_hits >= 2 and std_len < STD_HUMAN_MIN and not tuning.get("enum_exempt"):
        veto.append("机械枚举 + 句长偏整齐")

    if veto:
        score = min(score, 54)          # 直接压到"AI 痕迹重"区间

    order = {"P0": 0, "P1": 1, "P2": 2}
    issues.sort(key=lambda i: order[i["level"]])

    # 灰区识别：唯一命中的是节奏类 P1、分数在高分区时，统计法不可分，必须人工通读。
    # 实测依据：M4（轻度AI味学术稿）与 H3（真人周报）、H4（真人小红书）同为 82 分，
    # 三者都只报了"句长过于均匀/burstiness 偏低"这类节奏信号，物理上无法区分。
    RHYTHM_ITEMS = {"句长过于均匀", "burstiness 过低", "中段句长堆积", "缺少短句",
                    "句长变化偏小", "burstiness 偏低"}
    rhythm_items = [i for i in issues if i["item"] in RHYTHM_ITEMS]
    non_rhythm = [i for i in issues if i["item"] not in RHYTHM_ITEMS]
    # 无词面/结构类 P0，且全部有实质扣分项都是节奏类，且分数落在模糊带 → 灰区
    has_p0_nonrhythm = any(i["level"] == "P0" for i in non_rhythm)
    gray_zone = (bool(rhythm_items) and not has_p0_nonrhythm and 78 <= score <= 90)

    # 短文本保护：统计类指标在 <80 字时不稳定，评分只作参考
    reliable = total_chars >= 80
    if not reliable:
        verdict = "样本过短，统计指标仅供参考（建议 ≥80 字）"
    elif gray_zone:
        verdict = "灰区：节奏偏整齐但无词面指纹，需人工通读判断"
    elif score < 55:
        verdict = "AI 痕迹重，必须重写"
    elif score < 78:
        verdict = "有明显 AI 痕迹，建议改写"
    elif score < 92:
        verdict = "基本自然，局部微调"
    else:
        verdict = "读感接近真人"

    return {
        "profile": profile,
        "总字数(汉字)": total_chars,
        "统计可信": reliable,
        "灰区": gray_zone,
        "句子数": len(lens),
        "平均句长": round(mean_len, 1),
        "句长标准差": round(std_len, 1),
        "burstiness": round(burst, 2),
        "10-20字句占比": round(mid_band, 2),
        "短句(≤8字)数": short_n,
        "长句(≥35字)数": long_n,
        "段落数": len(paras),
        "段长变异系数": round(para_cv, 2),
        "破折号/千字": round(emdash_per_1000, 1),
        "加粗数": bold,
        "去AI分": score,
        "判定": verdict,
        "问题数": {"P0": sum(1 for i in issues if i["level"] == "P0"),
                 "P1": sum(1 for i in issues if i["level"] == "P1"),
                 "P2": sum(1 for i in issues if i["level"] == "P2")},
        "问题清单": issues,
    }


def main():
    ap = argparse.ArgumentParser(description="中文文本 AI 痕迹量化诊断")
    ap.add_argument("path", nargs="?", help="待分析文件（.txt/.md）")
    ap.add_argument("--text", help="直接传入文本")
    ap.add_argument("--profile", default="general",
                    choices=["general", "wechat", "xiaohongshu", "douyin", "report",
                             "academic", "gov", "marketing", "docs"],
                    help="场景（各场景阈值不同，见 platform-profiles.md）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    if args.text:
        text = args.text
    elif args.path:
        if not os.path.exists(args.path):
            print(f"文件不存在: {args.path}", file=sys.stderr)
            return 1
        with open(args.path, "r", encoding="utf-8", errors="ignore") as f:
            text = f.read()
    else:
        text = sys.stdin.read()

    result = analyze(text, args.profile)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if "error" in result:
        print(result["error"])
        return 1

    print("=" * 54)
    print(f"去AI诊断报告  [{result['profile']}]")
    print("=" * 54)
    for k in ["总字数(汉字)", "句子数", "平均句长", "句长标准差", "burstiness",
              "10-20字句占比", "短句(≤8字)数", "长句(≥35字)数", "段落数",
              "段长变异系数", "破折号/千字", "加粗数"]:
        print(f"  {k:<16}{result[k]}")
    print("-" * 54)
    print(f"  去AI分            {result['去AI分']}/100  —  {result['判定']}")
    n = result["问题数"]
    print(f"  问题  P0:{n['P0']}  P1:{n['P1']}  P2:{n['P2']}")
    print("-" * 54)
    if not result["问题清单"]:
        print("  未发现明显 AI 痕迹。")
    for i in result["问题清单"]:
        print(f"  [{i['level']}] {i['item']}")
        print(f"        {i['detail']}")
    print("=" * 54)
    print("说明：启发式自检，不等于任何平台的实际检测结果。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
