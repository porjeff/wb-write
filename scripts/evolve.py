#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""evolve —— 长文过关搜索引擎。

为什么是搜索而不是"写法"：
实验（e58/e59）证明朱雀的长文判定不可迁移——把通过稿的首尾框架搬到别的正文上全部失效，
同一篇稿子开头或结尾加一句话就从 0% 跳到 26%。既然没有稳定写法，能稳定拿分的只剩搜索：
用检测器当目标函数，一步步找更低的损失点。

搜索只用**删除类与重排类**算子：
不生成任何新事实，不编造经历，符合保真铁律。需要"改写具体化"的部分交给人工/模型，
脚本负责把该改的段定位出来并给出诊断。

用法:
    python scripts/evolve.py 稿子.md --form             # 只做形态诊断（纯本地，不花额度）
    python scripts/evolve.py 稿子.md                    # 跑一轮看诊断 + 一轮搜索
    python scripts/evolve.py 稿子.md --rounds 4 --beam 4
    python scripts/evolve.py 稿子.md --diagnose          # 诊断 + 一次检测
    python scripts/evolve.py 稿子.md --out 稿子.v2.md     # 指定输出

判读形态分（校准结果见 references/longform-recipe.md 第六节）：
    >= 45  形态错（"我按步骤把事办完"）→ 改单段无用，做 pov_shift + flow_compress
    <  30  形态可接受 → 挂因在局部，用 attribute.py 找毒段
"""

import argparse
import io
import os
import re
import sys

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lab as L  # noqa: E402
import zhuque as Z  # noqa: E402

ABSTRACT_MARKERS = [
    "折射", "本质上", "不仅是", "更是", "意味着", "由此可见", "说明了", "这表明",
    "背后", "彰显", "体现", "某种程度上", "归根结底", "说到底", "可以说",
    "总而言之", "综上所述", "值得注意", "不难看出", "在一定程度上",
]
ENUM_PAT = re.compile(
    r"(第[一二三四五六七八九十]个?[，,、]?\s*|首先[，,]?\s*|其次[，,]?\s*|再次[，,]?\s*"
    r"|此外[，,]?\s*|最后[，,]?\s*|一是|二是|三是|四是|头一个[，,]?\s*|下一个[，,]?\s*)"
)


# ---------------- 文本结构 ----------------

def split_paragraphs(text):
    text = text.replace("\r\n", "\n").strip()
    if "\n\n" in text:
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    else:
        paras = [p.strip() for p in text.split("\n") if p.strip()]
    return paras


def join_paragraphs(paras):
    return "\n\n".join(paras)


def split_sents(p):
    parts = re.findall(r"[^。！？!?…；;\n]+[。！？!?…；;]?", p)
    return [x for x in parts if x.strip()]


# ---------------- 算子（只删/重排，不生成事实） ----------------

def op_strip_abstract(paras, idx):
    sents = split_sents(paras[idx])
    kept = [s for s in sents if not any(m in s for m in ABSTRACT_MARKERS)]
    if len(kept) == len(sents) or not kept:
        return None
    return _replace(paras, idx, "".join(kept))


def op_drop_tail_sentence(paras, idx):
    sents = split_sents(paras[idx])
    if len(sents) < 2:
        return None
    return _replace(paras, idx, "".join(sents[:-1]))


def op_drop_head_sentence(paras, idx):
    sents = split_sents(paras[idx])
    if len(sents) < 2:
        return None
    return _replace(paras, idx, "".join(sents[1:]))


def op_drop_longest_sentence(paras, idx):
    sents = split_sents(paras[idx])
    if len(sents) < 2:
        return None
    i = max(range(len(sents)), key=lambda k: len(sents[k]))
    return _replace(paras, idx, "".join(sents[:i] + sents[i + 1:]))


def op_cut_tail_40(paras, idx):
    sents = split_sents(paras[idx])
    if len(sents) < 3:
        return None
    keep = max(1, int(round(len(sents) * 0.6)))
    return _replace(paras, idx, "".join(sents[:keep]))


def op_strip_enum(paras, idx):
    p = paras[idx]
    new = ENUM_PAT.sub("", p)
    if new.strip() == p.strip():
        return None
    return _replace(paras, idx, new)


def op_split_long_sentence(paras, idx):
    p = paras[idx]
    out, changed = [], False
    for s in split_sents(p):
        if s.count("，") >= 3:
            pos = [m.start() for m in re.finditer("，", s)]
            cut = pos[2]
            s = s[:cut] + "。" + s[cut + 1:]
            changed = True
        out.append(s)
    if not changed:
        return None
    return _replace(paras, idx, "".join(out))


def op_move_to_end(paras, idx):
    if len(paras) < 2:
        return None
    p = paras[idx]
    rest = paras[:idx] + paras[idx + 1:]
    return rest + [p]


def op_drop_paragraph(paras, idx):
    if len(paras) < 2:
        return None
    return paras[:idx] + paras[idx + 1:]


def _replace(paras, idx, new_p):
    new_p = new_p.strip()
    if not new_p or new_p == paras[idx].strip():
        return None
    out = list(paras)
    out[idx] = new_p
    return out


# 文本级算子（会改变段数，必须最后做）
TEXT_LEVEL = {"move_to_end", "drop_paragraph"}

OP_FUNCS = {
    "strip_abstract": op_strip_abstract,
    "drop_tail_sentence": op_drop_tail_sentence,
    "drop_head_sentence": op_drop_head_sentence,
    "drop_longest_sentence": op_drop_longest_sentence,
    "cut_tail_40": op_cut_tail_40,
    "strip_enum": op_strip_enum,
    "split_long_sentence": op_split_long_sentence,
    "move_to_end": op_move_to_end,
    "drop_paragraph": op_drop_paragraph,
}


# ---------------- 定位最差段 ----------------

def para_heuristic(p, idx=0, total=1):
    """段落可疑度：抽象标记、枚举编号、长度过长都加分；末段再加一点
    （e35：缺最后一句就挂，结尾是最敏感的落点）。"""
    s = 0.0
    s += 2.0 * sum(1 for m in ABSTRACT_MARKERS if m in p)
    s += 1.5 * len(ENUM_PAT.findall(p))
    if len(p) > 150:
        s += 0.5 + (len(p) - 150) / 300.0
    for sent in split_sents(p):
        if len(sent) > 60:
            s += 0.5
            break
    if total > 1 and idx == total - 1:
        s += 1.0
    return s


def pick_target(paras, segments):
    """优先用接口返回的高风险段做交叉定位，否则用启发式。
    全部同分时退化为"最长段"（信息量最大，删改收益最高），仍同分取靠后的段。"""
    n = len(paras)
    scores = [para_heuristic(p, i, n) for i, p in enumerate(paras)]
    if segments:
        risky = [s for s in segments if s.get("label") in (1, 2)]
        risky.sort(key=lambda x: -float(x.get("conf", 0)))
        for seg in risky[:3]:
            t = str(seg.get("text", "")).strip()
            if not t:
                continue
            head = t[:24]
            for i, p in enumerate(paras):
                if head and head[:12] in p:
                    scores[i] += 3.0 * float(seg.get("conf", 0.5))
                    break
    if max(scores) <= 0:
        # 无任何标记：挑最长段，同长度取靠后
        best = max(range(n), key=lambda i: (len(paras[i]), i))
    else:
        best = max(range(n), key=lambda i: (scores[i], len(paras[i]), i))
    return best, scores


# ---------------- 叙述形态诊断（e74/e75 的结论落地） ----------------
#
# 为什么单列一套诊断：
# 长文挂的原因有两类，改法完全相反——
#   A. 局部毒段：某一两段加进去分数就抬 20 点以上 → 只改那一段（用 attribute.py 定位）
#   B. 形态错误：整篇是"我按步骤把一件事办完" → 改哪段都没用，必须动视角和流程
# 把 B 误判成 A，会白改十轮（F1–F6 就是这么挂的）。
# 下面这套纯本地正则，用来判断"是不是 B"。

SELF_VERB = re.compile(
    r"我(?!们)(?:说|问|答|道|走|去|来|看|买|打|跑|找|办|填|交|签|站|坐|拿|把|给|让|"
    r"想|觉得|试|换|修|退|请|叫|收|放|翻|搜|挂|念|等|付|约|改)"
)
OTHER_VERB = re.compile(
    r"(?:他|她|我爸|我妈|我姐|我哥|我姑|我舅|我叔|我姨|我爷|我奶|我表哥|我同事|"
    r"老[王李张刘陈杨黄赵周吴徐孙马朱胡林郭何高罗]|小[王李张刘陈杨黄赵周吴])"
    r"(?!们)(?:说|问|答|道|走|去|来|看|买|打|跑|找|办|填|交|签|站|坐|拿|把|给|让|"
    r"想|觉得|试|换|修|退|请|叫|收|放|翻|搜|挂|念|等|付|约|改)"
)
SPEECH_VERB = re.compile(r"(?:说|问|答|道|喊|嘟囔|念叨)")
QUESTION = re.compile(r"[？?]")

FLOW_WORDS = ["手续", "流程", "预约", "登记", "办理", "面签", "材料", "审批",
              "合同", "条款", "报价", "对接", "客服", "工单", "表格",
              "账号", "密码", "验证", "申请", "提交", "审核", "回执", "按合同",
              "会员", "办卡", "退卡", "开卡", "续费", "缴费", "充值", "套餐",
              "到期", "有效期", "身份证", "发票", "凭证", "退款", "订单",
              "付款", "支付", "签收", "流水号", "编号", "单据", "营业", "门店",
              "前台", "系统里", "查一下", "查到了"]
DONE_WORDS = ["办好了", "办成了", "办完了", "签了", "批了", "退了", "换成了",
              "修好了", "拿到了", "装好了", "送到了", "解决了", "通过了",
              "结项了", "到账了", "回本了", "搞定了", "总算"]
UNDONE_WORDS = ["没办成", "没退成", "没换成", "还是没", "不了了之", "没下文",
                "一直没", "没去", "没走", "没换", "就不了了之", "拉倒"]


# ------------------------------------------------------------------
# 编年体风险：与"执行形态"完全独立的第二类挂因。
# 证据（W1 vs W2，同题材同细节对照）：
#   W1 编年体，跨 20 年，时间锚点 1.06/百字，概述句 10% → 疑似 AI 100%
#   W2 单场景，一个下午，时间锚点 0.00，概述句 0%       → 人工 100%
# W1 的执行形态分只有 7，按老模型会被判"形态没问题"，然后白改十轮。
# 所以必须单列一轴：跨时间线的传记式叙述是独立的挂因。
TIME_ANCHOR = re.compile(
    r"二十年|十几年|十多年|头一年|那年|去年|前年|今年|明年|开春|入冬|入秋|"
    r"这些年|从那以后|后来有一年|上个月|上周|上礼拜|月底|月初|小时候|年轻的时候|"
    # 序数日：日记体/复盘体最常见的跨度标记。2026-11-16 补——
    # 一篇按"第一天/第二天/第三天"推进的稿子被判 100%，而诊断器算出 0.00/百字，
    # 因为它只认"去年/那年"这类，不认"第N天"。
    r"第[一二三四五六七八九十两\d]+(?:天|日|周|个?星期|晚|夜|次|版|稿|轮)"
)
FREQ_ADV = re.compile(
    r"话很少|不怎么说话|很少说话|不大说话|一言不发|从来不|从不|总是|"
    r"每次|经常|一向|向来|平时不|平日里"
)
SPAN_RE = re.compile(
    r"(?:干|修|学|住|待|做|开|跑|守|摆|教|跟)了[一二三四五六七八九十百千两半几\d]+"
    r"(?:个)?(?:月|年|天|周|礼拜|年半|年多)"
)
TIME_SPAN_TH = 0.8      # 时间锚点密度阈值（每百字）
SUMMARY_RATIO_TH = 0.08  # 概述句占比阈值


def span_profile(text):
    """编年体风险：一篇跨了多少个时间点、有多少概述句。

    这两个指标衡量的是"叙述跨度"而不是"写得像不像 AI"。
    阈值来自 6 篇已知判定的样本（W1/W2/L5/L6/L1/L3），样本很小，
    方向明确但不要当精确刻度用。
    """
    paras = split_paragraphs(text)
    flat = "\n".join(paras)
    n = max(len(flat), 1)
    sents = [s for s in split_sents(flat) if s.strip()]

    anchors = TIME_ANCHOR.findall(flat)
    density = 100.0 * len(anchors) / n

    summ = [s for s in sents if FREQ_ADV.search(s) or SPAN_RE.search(s)]
    ratio = len(summ) / max(len(sents), 1)

    hit_d = density >= TIME_SPAN_TH
    hit_s = ratio >= SUMMARY_RATIO_TH
    risk = "high" if (hit_d and hit_s) else ("mid" if (hit_d or hit_s) else "low")

    return {
        "anchors": anchors, "density": density,
        "summary_sents": summ, "summary_ratio": ratio,
        "hit_density": hit_d, "hit_summary": hit_s, "risk": risk,
    }


def form_profile(text):
    """纯本地统计，不调接口。返回叙述形态的四个维度。

    评分的主思路：这篇有多像"一条办事流程"。
    最强的信号是**连续短对话链**（办事必然有问有答、且句子短），
    其次是第一人称动词密度，再次是流程/交易词汇，最后看结尾有没有"办成了"。
    """
    paras = split_paragraphs(text)
    flat = "\n".join(paras)
    n = max(len(flat), 1)

    self_v = len(SELF_VERB.findall(flat))
    other_v = len(OTHER_VERB.findall(flat))
    total_v = self_v + other_v or 1
    self_ratio = self_v / total_v

    # 对话段：段长 < 32 且含说话动词；连续多少段是这种段，就是一串问答链
    flags = [1 if (len(p) < 32 and SPEECH_VERB.search(p)) else 0 for p in paras]
    longest, cur = 0, 0
    for f in flags:
        cur = cur + 1 if f else 0
        longest = max(longest, cur)

    flow_hits = [w for w in FLOW_WORDS if w in flat]
    flow_density = 100.0 * sum(flat.count(w) for w in flow_hits) / n

    tail = "".join(paras[-3:]) if paras else ""
    done_tail = [w for w in DONE_WORDS if w in tail]
    undone_tail = [w for w in UNDONE_WORDS if w in tail]
    undone_all = [w for w in UNDONE_WORDS if w in flat]

    # 三个归一化分量（0–1）
    chain_norm = min(1.0, max(0.0, (longest - 1) / 6.0))      # 7 段对话链即满
    self_norm = min(1.0, max(0.0, (self_ratio - 0.4) / 0.4))  # 80% 即满
    flow_norm = min(1.0, flow_density / 1.5)

    # 问答链的危险度要和"谁在参与"联动：
    # 证据是 L4 改成旁观态后，链长仍有 6 段（他问→她答→他说→她说），
    # 但检测已经是 0%。所以旁观的问答链不算毒，只有"我自己在问、我自己在办"才算。
    chain_eff = chain_norm * (0.30 + 0.70 * self_norm)

    score = 100 * (0.45 * chain_eff + 0.30 * self_norm + 0.25 * flow_norm)
    score += 12 if done_tail else 0
    score -= 20 if undone_tail else 0        # 只有"结尾"没办成才减分
    score = max(0, min(100, score))

    return {
        "paras": len(paras), "chars": len(flat),
        "self_verbs": self_v, "other_verbs": other_v, "self_ratio": self_ratio,
        "longest_chain": longest,
        "flow_hits": flow_hits, "flow_density": flow_density,
        "done_tail": done_tail, "undone": undone_all, "undone_tail": undone_tail,
        "score": score,
        "span": span_profile(text),
    }


def print_form(fp, indent="  "):
    print(f"{indent}执行主体：我 {fp['self_verbs']} 处 / 他人 {fp['other_verbs']} 处"
          f"（我占 {fp['self_ratio']*100:.0f}%）")
    print(f"{indent}最长问答链：连续 {fp['longest_chain']} 段短对话")
    if fp["flow_hits"]:
        print(f"{indent}流程词：{'、'.join(fp['flow_hits'][:8])}"
              f"（{fp['flow_density']:.1f}/百字）")
    else:
        print(f"{indent}流程词：无")
    if fp["done_tail"]:
        print(f"{indent}结尾完成语：{'、'.join(fp['done_tail'])}")
    if fp["undone"]:
        print(f"{indent}未完成语：{'、'.join(fp['undone'][:8])}")
    print(f"{indent}执行形态分：{fp['score']:.0f}/100 "
          f"（{'偏高，优先改形态' if fp['score'] >= 45 else '偏低'}）")

    sp = fp.get("span") or {}
    if sp:
        mark_d = "超阈值" if sp["hit_density"] else "正常"
        mark_s = "超阈值" if sp["hit_summary"] else "正常"
        print(f"{indent}编年体跨度：时间锚点 {sp['density']:.2f}/百字（{mark_d}）"
              f"  概述句 {sp['summary_ratio']*100:.0f}%（{mark_s}）"
              f"  → {sp['risk']}")
        if sp["anchors"]:
            print(f"{indent}  时间点：{'、'.join(sp['anchors'][:10])}")



# ---------------- 诊断 ----------------

def diagnose(text, result=None):
    paras = split_paragraphs(text)
    segs = (result or {}).get("segments") or []
    fp = form_profile(text)
    idx, scores = pick_target(paras, segs)
    p = paras[idx]
    sents = split_sents(p)
    print("=" * 68)
    print(f"段落数 {len(paras)}  总字数 {len(text)}")
    print("=" * 68)

    print("【叙述形态】先看这个，它决定改法")
    print_form(fp)
    sp = fp.get("span") or {}
    if sp.get("risk") == "high":
        print('  → 编年体高危：整篇跨了多个时间点、概述句多，这是"人物小传"的骨架。')
        print('     改法：压成单场景。只写其中一天，把其余时间全部删掉，')
        print('     过去的经历只允许通过一场对话带出一句。')
        print('     改句子没用：W1 执行形态分只有 7，照样 100% 挂。')
        print('     依据：W1 编年体 = 疑似AI 100%｜W2 单场景 = 人工 100%（同题材同细节）')
    elif sp.get("risk") == "mid":
        print('  → 编年体中危：有一项超阈值，建议砍掉一半时间点再测。')
    if fp["score"] >= 45:
        print('  → 执行形态分偏高：整篇是我在按步骤办事。改任何单段都没用，先做两件事：')
        print('     ① 视角外移：把执行主体从我换成别人，我退到旁边看')
        print('     ② 流程压缩：连续问答链压成一句结果陈述')
        print('     依据见 references/longform-recipe.md（e74/e75）')
    elif sp.get("risk") != "high":
        print('  → 两项都偏低：形状没问题，挂因更可能在局部。用 attribute.py 定位毒段：')
        print('     python scripts/attribute.py 稿子.md')
    print()
    print(f"当前最可疑的段 #{idx+1}（{len(p)} 字）")
    hits = [m for m in ABSTRACT_MARKERS if m in p]
    enum_hits = ENUM_PAT.findall(p)
    print("诊断：")
    if hits:
        print(f"  ❌ 抽象升华标记：{'、'.join(hits)} → 删掉含这些词的整句")
    if enum_hits:
        print(f"  ❌ 枚举编号：{enum_hits} → 去掉编号，句子拆散")
    if len(p) > 150:
        print(f"  ⚠ 该段偏长（{len(p)} 字）→ 可删尾部 30–40%")
    if not hits and not enum_hits and len(p) <= 150:
        print("  无明显标记，挂因可能在内容层（字串记忆或整体形态）")
    print("\n该段原文：")
    print("  " + p.replace("\n", "\n  "))
    print("\n可自动尝试的算子（按历史胜率排序）：")
    for op in L.ranked_operators()[:5]:
        ok = OP_FUNCS[op["id"]](list(paras), idx) is not None
        print(f"  {'可用' if ok else '不适用'}  {op['id']:<22} 胜率 {L.win_rate(op)*100:>3.0f}%  {op['name']}")
    print("\n需要人工/模型改写的动作（脚本不代劳，避免编造事实）：")
    print("  · 把抽象议论句换成具体观察（某个人、某个动作、某个数字）")
    print("  · 段末补一句物件下落，前提是原文已有该物件")
    print("  · 长解释句拆成两个短句，删掉解释性从句")
    print("=" * 68)
    return idx


# ---------------- 搜索主循环 ----------------

def evolve(text, key, rounds=3, beam=4, rep=1, min_chars=100, verbose=True):
    hist = []
    cur_text = text
    cur = L.detect(cur_text, key, rep=rep)
    if "error" in cur:
        print("初始检测失败：", cur["error"])
        return None, hist

    if verbose:
        print(f"初始：{cur['chars']}字  风险{cur['risk']*100:.1f}% conf{cur['conf']*100:.1f}% "
              f"→ {L.verdict(cur['risk'], cur['conf'], cur['chars'])}")

    for rnd in range(1, rounds + 1):
        if L.is_done(L.verdict(cur["risk"], cur["conf"], cur["chars"])):
            if verbose:
                print(f"第 {rnd-1} 轮后已稳过，停止搜索。")
            break

        paras = split_paragraphs(cur_text)
        idx, _ = pick_target(paras, cur.get("segments"))
        ops = [o for o in L.ranked_operators() if o["id"] in OP_FUNCS][:beam]
        if verbose:
            print(f"\n第 {rnd} 轮 · 目标段 #{idx+1}（{len(paras[idx])}字）· 试 {len(ops)} 个算子")

        best = None
        for op in ops:
            new_paras = OP_FUNCS[op["id"]](list(paras), idx)
            if new_paras is None:
                if verbose:
                    print(f"  {op['id']:<22} 不适用")
                continue
            cand_text = join_paragraphs(new_paras)
            if len(cand_text) < min_chars:
                if verbose:
                    print(f"  {op['id']:<22} 跳过（结果 {len(cand_text)} 字 < {min_chars}）")
                continue
            r = L.detect(cand_text, key, rep=rep)
            if "error" in r:
                print(f"  {op['id']:<22} ERR {r['error']}")
                break
            gain = L.loss(cur["risk"], cur["conf"]) - L.loss(r["risk"], r["conf"])
            accepted = gain >= L.thresholds()["accept_min_gain"]
            L.update_operator(op["id"], cur, r)
            L.log_case({
                "kind": "evolve", "round": rnd, "operator": op["id"],
                "para": idx + 1, "chars": r["chars"],
                "before": {"risk": cur["risk"], "conf": cur["conf"]},
                "after": {"risk": r["risk"], "conf": r["conf"]},
                "gain": round(gain, 4), "accepted": accepted,
            })
            if verbose:
                flag = "✅" if accepted else ("~" if gain > 0 else " ")
                print(f"  {flag} {op['id']:<22} {r['risk']*100:5.1f}% / {r['conf']*100:5.1f}%  "
                      f"gain {gain*100:+.1f}pp   {L.conf_band(r['conf'])}")
            if best is None or L.loss(r["risk"], r["conf"]) < L.loss(best[1]["risk"], best[1]["conf"]):
                best = (cand_text, r, op["id"])

        if best is None:
            if verbose:
                print("  没有可用的候选，停止。")
            break

        gain = L.loss(cur["risk"], cur["conf"]) - L.loss(best[1]["risk"], best[1]["conf"])
        if gain < L.thresholds()["accept_min_gain"]:
            if verbose:
                print(f"  最优候选仅 gain {gain*100:+.1f}pp，未达到接受阈值，停止。")
            break

        cur_text, cur, best_op = best
        hist.append({"round": rnd, "operator": best_op, "risk": cur["risk"], "conf": cur["conf"]})
        if verbose:
            print(f"  → 采纳 {best_op}：{cur['chars']}字 "
                  f"{cur['risk']*100:.1f}% / {cur['conf']*100:.1f}%")

    return {"text": cur_text, "result": cur}, hist


# ---------------- 语义改写算子（由人工/模型执行，脚本只记账） ----------------

SEMANTIC_TAGS = {
    "concretize": ("抽象改具体", "把议论句换成具体的人/动作/数字"),
    "ground_ending": ("补物件下落", "段末补一句东西现在的状态"),
    "drop_conclusion": ("删总结句", "删掉收束全段的结论或金句"),
    "shorten": ("删冗段", "整段压缩，只留动作与对话"),
    "restructure": ("重排叙述", "调整句序，把结论提到前面或埋到中间"),
    "rewrite_whole": ("整篇重写", "按诊断整体重写一版"),
}


def register_semantic(tag):
    """确保策略库里有这个语义算子的记录，返回算子 id。"""
    op_id = f"semantic_{tag}"
    s = L.load_strategies()
    for op in s.get("operators", []):
        if op["id"] == op_id:
            return op_id
    name, desc = SEMANTIC_TAGS.get(tag, (tag, tag))
    s.setdefault("operators", []).append({
        "id": op_id, "name": name, "desc": desc, "loss": "medium",
        "prior": 0.55, "trials": 0, "wins": 0,
        "delta_risk": 0.0, "delta_conf": 0.0, "enabled": True,
        "basis": "人工/模型语义改写，非机械删除",
    })
    L.save_strategies(s)
    return op_id


def apply_patches(text, patches):
    """支持两种补丁：
    - 段级：{"para": 3, "text": "...", "tag": "concretize"}
    - 整篇：{"text": "...", "tag": "rewrite_whole"}
    """
    if isinstance(patches, dict):
        patches = [patches]
    if len(patches) == 1 and patches[0].get("text") and "para" not in patches[0]:
        return patches[0]["text"].strip(), [0]
    paras = split_paragraphs(text)
    applied = []
    for pt in patches:
        i = int(pt.get("para", 0)) - 1
        new = (pt.get("text") or "").strip()
        if new and 0 <= i < len(paras):
            paras[i] = new
            applied.append(i + 1)
    return join_paragraphs(paras), applied


def run_apply(text, key, patch_path, out_path=None, rep=1):
    import json as _json
    with open(patch_path, encoding="utf-8") as f:
        data = _json.load(f)
    if isinstance(data, dict) and "edits" in data:
        patches = data["edits"]
    elif isinstance(data, dict):
        patches = [data]
    else:
        patches = data
    if not patches:
        print('补丁文件为空。格式：{"edits":[{"para":1,"text":"...","tag":"concretize"}]} '
              '或整篇 {"text":"...","tag":"rewrite_whole"}')
        return 1

    before = L.detect(text, key, rep=rep)
    if "error" in before:
        print("检测失败：", before["error"])
        return 1
    new_text, applied = apply_patches(text, patches)
    after = L.detect(new_text, key, rep=rep)
    if "error" in after:
        print("检测失败：", after["error"])
        return 1

    gain = L.loss(before["risk"], before["conf"]) - L.loss(after["risk"], after["conf"])
    accepted = gain >= L.thresholds()["accept_min_gain"]
    print(f"应用补丁，改写段：{applied}")
    print(f"  改前 {before['chars']}字  风险{before['risk']*100:.1f}% conf{before['conf']*100:.1f}%")
    print(f"  改后 {after['chars']}字  风险{after['risk']*100:.1f}% conf{after['conf']*100:.1f}%")
    print(f"  gain {gain*100:+.1f}pp → {'接受' if accepted else '未达阈值'}   "
          f"{L.conf_band(after['conf'])}")

    for pt in patches:
        tag = pt.get("tag") or "rewrite_whole"
        op_id = register_semantic(tag)
        L.update_operator(op_id, before, after)
        L.log_case({
            "kind": "semantic", "operator": op_id, "para": pt.get("para"),
            "chars": after["chars"],
            "before": {"risk": before["risk"], "conf": before["conf"]},
            "after": {"risk": after["risk"], "conf": after["conf"]},
            "gain": round(gain, 4), "accepted": accepted,
        })

    dst = out_path or re.sub(r"(\.\w+)$", r".patched\1", "patched.txt")
    with open(dst, "w", encoding="utf-8") as f:
        f.write(new_text)
    print(f"\n新版已写入：{dst}")
    return 0


def write_workorder(text, result, path):
    """生成改写工单：告诉模型该改哪段、改什么方向。"""
    import json as _json
    paras = split_paragraphs(text)
    idx, scores = pick_target(paras, (result or {}).get("segments"))
    p = paras[idx]
    hits = [m for m in ABSTRACT_MARKERS if m in p]
    suggests = []
    if hits:
        suggests.append({"tag": "concretize",
                         "why": f"含抽象标记 {'/'.join(hits)}，换成具体观察"})
    if ENUM_PAT.findall(p):
        suggests.append({"tag": "restructure", "why": "含枚举编号，拆散句序"})
    if len(p) > 150:
        suggests.append({"tag": "shorten", "why": f"该段 {len(p)} 字，压到 100 字以内"})
    if not suggests:
        suggests.append({"tag": "ground_ending", "why": "无明显标记，先给结尾补物件下落"})
        suggests.append({"tag": "concretize", "why": "再把解释性句子换成动作描写"})
    order = {
        "text_chars": len(text),
        "current": (None if (not result or result.get("offline"))
                    else {"risk": result.get("risk"), "conf": result.get("conf")}),
        "target_para": idx + 1,
        "target_para_chars": len(p),
        "target_para_text": p,
        "suggests": suggests,
        "rules": [
            "只改这一段，其他段不要动",
            "不改事实、数字、时间、人物关系",
            "不新增原文没有的物件或事件（保真铁律）",
            "不要加对话、语气词、自我更正（实测无效）",
        ],
        "next": "改完把 {para, text, tag} 写进补丁文件，运行 --apply",
    }

    # 形态有问题时，改单段是无效的。工单必须先把这件事说清楚，
    # 否则执行者会老老实实按 suggests 改一段，然后发现没用。
    fp = form_profile(text)
    sp = fp.get("span") or {}
    order["form"] = {
        "score": round(fp["score"], 1),
        "self_ratio": round(fp["self_ratio"], 2),
        "longest_chain": fp["longest_chain"],
        "flow_density": round(fp["flow_density"], 2),
        "span_risk": sp.get("risk"),
        "time_anchor_density": round(sp.get("density", 0), 2),
        "summary_ratio": round(sp.get("summary_ratio", 0), 3),
        "verdict": (
            "编年体高危，改句子无用" if sp.get("risk") == "high"
            else "形态错，改单段无用" if fp["score"] >= 45
            else "形态可接受，按段修改"),
    }

    if sp.get("risk") == "high":
        order["form_tasks"] = [{
            "tag": "span_to_scene",
            "why": (f"全篇跨了 {len(sp['anchors'])} 个时间点"
                    f"（{'、'.join(sp['anchors'][:8])}），时间锚点密度 "
                    f"{sp['density']:.2f}/百字、概述句 {sp['summary_ratio']*100:.0f}%，"
                    "这是人物小传的骨架。压成单场景：只保留其中一天，"
                    "其余时间全部删掉，早年经历最多通过一句对话带出。"),
            "evidence": "W1 编年体（20 年跨度）= 疑似AI 100%；"
                        "W2 单场景（一个下午）= 人工 100%。同题材、同人物、细节八成重合。",
        }]
        order["rules"] = [
            "先做 span_to_scene，这是独立挂因，改句子救不了",
            "只保留一个场景/一天，其余时间点删除，不要改成倒叙或插叙",
            "被删掉的过去只允许通过对话里的一句话带出，不允许写成概述句",
            "不新增原文没有的人物或事件（保真铁律）",
        ]
        order["next"] = ("压成单场景后整篇复测；若仍挂，再看执行形态分决定"
                         "是否做 pov_shift / flow_compress")
    elif fp["score"] >= 45:
        form_tasks = [
            {"tag": "pov_shift",
             "why": f"当前「我」占执行动词的 {fp['self_ratio']*100:.0f}%，"
                    "把行动主体换成文中的另一个人，让「我」退到旁边看"},
            {"tag": "flow_compress",
             "why": f"存在连续 {fp['longest_chain']} 段短问答，压成一句结果陈述"
                    "（如「对方说要去店里办」），删掉中间来回"},
        ]
        if fp["flow_hits"]:
            form_tasks.append({"tag": "flow_compress",
                               "why": f"流程词密集：{'、'.join(fp['flow_hits'][:6])}，"
                                      "这些交易环节整段压成一句"})
        order["form_tasks"] = form_tasks
        order["rules"] = [
            "先做 form_tasks，再做 suggests；不做 form_tasks 的话，suggests 基本无效",
            "视角外移只换行动主体，事件、顺序、细节都不要改",
            "流程压缩只删来回问答，不删结果本身",
            "不新增原文没有的人物或事件（保真铁律）",
        ]
        order["next"] = ("先按 form_tasks 做形态改写并整篇复测；"
                         "仍挂再回到 suggests 逐段改")

    with open(path, "w", encoding="utf-8") as f:
        _json.dump(order, f, ensure_ascii=False, indent=2)
    print(f"工单已写入：{path}")
    print(f"  诊断：{order['form']['verdict']}"
          f"（执行形态 {fp['score']:.0f}/100，编年体 {sp.get('risk', '?')}）")
    if sp.get("risk") == "high":
        print("  优先做：span_to_scene —— 压成单场景，只留一天")
    elif fp["score"] >= 45:
        print("  优先做形态改写：" + "；".join(t["tag"] for t in order["form_tasks"]))
    print(f"  目标段 #{idx+1}（{len(p)} 字），建议方向："
          + "；".join(s["tag"] for s in suggests))
    return 0


def main():
    ap = argparse.ArgumentParser(description="长文过关搜索")
    ap.add_argument("path", help="稿件路径（或直接传文本，需 --text）")
    ap.add_argument("--text", action="store_true", help="第一个参数当作文本而不是路径")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--beam", type=int, default=4, help="每轮尝试的算子数")
    ap.add_argument("--rep", type=int, default=1, help="每个候选重复检测次数，取最差（更保守）")
    ap.add_argument("--diagnose", action="store_true", help="只诊断，不调用接口搜索")
    ap.add_argument("--form", action="store_true", help="只做叙述形态诊断（纯本地，不消耗额度）")
    ap.add_argument("--workorder", metavar="OUT.json", help="生成改写工单")
    ap.add_argument("--apply", metavar="PATCH.json", help="应用语义改写补丁并复测")
    ap.add_argument("--out", help="输出路径")
    ap.add_argument("--min-chars", type=int, default=100)
    args = ap.parse_args()

    if args.text:
        text = args.path
    else:
        if not os.path.exists(args.path):
            print(f"文件不存在：{args.path}")
            return 1
        with open(args.path, encoding="utf-8") as f:
            text = f.read()

    if args.form:
        fp = form_profile(text)
        print("=" * 68)
        print(f"叙述形态诊断  段落 {fp['paras']}  字数 {fp['chars']}（不消耗接口额度）")
        print("=" * 68)
        print_form(fp)
        print()
        sp = fp.get("span") or {}
        span_high = sp.get("risk") == "high"
        if span_high:
            print("建议：编年体高危 —— 先压成单场景，别改单段也别改视角。")
            print(f"  全篇跨了 {len(sp['anchors'])} 个时间点，时间跨度太大，"
                  "这是人物小传的骨架。")
            print("  ① 只保留其中一天/一个场景，其余时间点全部删掉")
            print("  ② 早年经历最多通过对话里一句带出，不许写成概述句")
            print("  依据：W1 编年体=疑似AI 100%｜W2 单场景=人工 100%（同题材同细节）")
            if fp["score"] >= 45:
                print("  注意：执行形态分也偏高，压完场景后还要做视角外移 + 流程压缩")
        elif fp["score"] >= 45:
            print("建议：形态分偏高，先改形态，别改单段。")
            print("  ① 视角外移：执行主体从我换成别人，我退到旁边看")
            print("  ② 流程压缩：连续问答链压成一句结果陈述")
            if fp["longest_chain"] >= 4:
                print(f"  这篇有连续 {fp['longest_chain']} 段短对话，是典型的问答链，优先压它")
            print("  依据：references/longform-recipe.md（e74/e75）")
        else:
            print("建议：两项风险都低，形状没问题。若已挂，挂因在局部，用 attribute.py 定位：")
            print("  python scripts/attribute.py 稿子.md")
            print("  （没挂就直接交付，别为了「更好」继续改——after.md 加一句就翻）")
        print("=" * 68)
        return 0

    key, src = Z.load_key()
    if not key:
        print("未配置朱雀密钥：python scripts/zhuque.py --setup")
        return 2

    if args.apply:
        return run_apply(text, key, args.apply, args.out, rep=args.rep)

    if args.workorder:
        # 工单不需要"当前分数"才能生成——它需要的是文本结构。
        # 检测拿不到（配额/网络）时降级为纯本地诊断，别让用户卡在这里。
        r = L.detect(text, key, rep=1)
        if "error" in r:
            print("检测不可用（", str(r["error"])[:60], "），改用纯本地诊断生成工单")
            r = {"chars": len(text), "risk": None, "conf": None,
                 "segments": [], "offline": True}
        else:
            print(f"当前：{r['chars']}字 风险{r['risk']*100:.1f}% conf{r['conf']*100:.1f}% "
                  f"→ {L.verdict(r['risk'], r['conf'], r['chars'])}")
        return write_workorder(text, r, args.workorder)

    if args.diagnose:
        segs = []
        try:
            r = L.detect(text, key, rep=1, use_cache=True)
            if "error" not in r:
                segs = r.get("segments") or []
                print(f"当前：{r['chars']}字 风险{r['risk']*100:.1f}% conf{r['conf']*100:.1f}%")
            else:
                print("检测失败，仅做离线诊断：", r["error"])
        except Exception as e:
            print("检测跳过：", e)
        diagnose(text, {"segments": segs})
        return 0

    out, hist = evolve(text, key, rounds=args.rounds, beam=args.beam,
                       rep=args.rep, min_chars=args.min_chars)
    if not out:
        return 1

    print("\n" + "=" * 68)
    fin = out["result"]
    v = L.verdict(fin["risk"], fin["conf"], fin["chars"])
    print(f"最终：{fin['chars']}字 风险{fin['risk']*100:.1f}% conf{fin['conf']*100:.1f}% "
          f"→ {v}（{L.verdict_label(v)}）")
    print(f"稳定性：{L.conf_band(fin['conf'])}")
    if not L.is_done(v):
        print("\n未达稳过。可继续做的事：")
        print("  1) python scripts/evolve.py 稿子.md --diagnose  看该改哪段、改什么")
        print("  2) 人工/模型改写那一句，再跑一次 evolve")
        print("  3) 改写方向：抽象→具体、删金句、补物件下落；不要加对话/语气词（实测无效）")
    else:
        print("已达稳过（risk<20% 且 conf<20%）。")

    dst = args.out or re.sub(r"(\.\w+)$", r".evolved\1", args.path if not args.text else "evolved.md")
    if args.text:
        dst = args.out or "evolved.md"
    with open(dst, "w", encoding="utf-8") as f:
        f.write(out["text"])
    print(f"\n改良稿已写入：{dst}")
    print("=" * 68)
    return 0


if __name__ == "__main__":
    sys.exit(main())
