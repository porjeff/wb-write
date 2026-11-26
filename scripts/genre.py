#!/usr/bin/env python3
"""六类文体的启发式辅助判定。

本脚本只根据表面特征区分六类文体，可返回 unknown；分数与置信度仅表示
启发式匹配程度，不是写作质量或外部检测评级。主流程的十三类写作路线由
scripts/writing.py 的 ROUTES 定义，应结合读者、用途和材料选择。
本脚本保留长文本低信号时兜底为说明文的旧行为，低置信结果需要人工复核。

用法：
    python scripts/genre.py 稿子.md
    python scripts/genre.py --text "……"
"""
import argparse
import json
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# ---------------- 特征词表 ----------------
# 每个词表只负责"往哪边加分"，不追求完备。判错的代价是走错配方，
# 所以低于阈值一律返回 unknown，让使用者自己定。

INSTRUCTION = ("点击", "打开", "进入", "设置", "选择", "输入", "安装", "复制",
               "步骤", "登录", "下载", "上传", "重启", "填写", "勾选", "返回")
# 只有出现在句首/连接词后的祈使句才算"操作指令"。
# 否则"它会自己下载并安装"这种描述句会被误算成教程——v2 就栽在这里（判成 tutorial）。
INSTR_AT_START = re.compile(
    r"(?:^|[。；\n]|然后|接着|再|最后)[，,]?\s*"
    r"(?:点击|打开|进入|设置|选择|输入|安装|复制|下载|上传|重启|填写|勾选|返回|登录)"
)
JUDGE = ("我觉得", "我认为", "不值", "值得", "问题在于", "关键是", "说白了",
         "好处是", "坏处是", "麻烦的是", "真正", "其实", "反而", "不如")
EXPLAIN_LINK = ("指的是", "也就是说", "区别在于", "本质", "所谓", "意思是",
                "可以理解为", "对应的是", "换句话说")
REPORT_WORD = ("截至", "同比", "环比", "占比", "累计", "完成率", "目标", "口径",
               "统计", "汇总", "本季度", "上半年", "指标")
MARKET_WORD = ("种草", "必入", "冲", "闭眼", "天花板", "性价比", "到手价",
               "适合入手", "推荐指数", "回购", "平替")
PRICE = re.compile(r"\d+\s*(?:元|块|美元|万|千)|¥\s*\d+|价格|售价|年费")
SPEC = re.compile(r"\d+\s*(?:G|GB|MB|T|寸|英寸|mm|cm|kg|g|W|V|mAh|核|代|版|条|字数)")
# "说白了/说明"不是对话，排除掉
DIALOG = re.compile(r"[，。！？\n][^。！？\n]{0,6}(?:说|问|答|回)(?![明白])")
TIME_ANCHOR = re.compile(r"昨天|今天|早上|中午|下午|晚上|那天|当时|那年|上个月|去年|后来")
SELF = re.compile(r"我(?!们)")
HEADING = re.compile(r"^\s*(?:#{1,4}\s|第[一二三四五六七八九十]+[、.]|\d+[、.])", re.M)
# 介绍对象：说明文的真正特征不是解释连接词，是"有个东西在被描述"
THIRD_OBJ = re.compile(r"它|这个|该|这东西|这款|这条|这套|其")


def _density(hits, n):
    return 100.0 * hits / max(n, 1)


def detect_genre(text):
    """返回 dict: genre / scores / evidence / confident。

    genre ∈ narrative | explainer | tutorial | opinion | report | marketing | unknown
    """
    flat = re.sub(r"\s+", "", text)
    n = max(len(flat), 1)

    instr = sum(text.count(w) for w in INSTRUCTION)
    instr_start = len(INSTR_AT_START.findall(text))
    judge = sum(text.count(w) for w in JUDGE)
    explain = sum(text.count(w) for w in EXPLAIN_LINK)
    report = sum(text.count(w) for w in REPORT_WORD)
    market = sum(text.count(w) for w in MARKET_WORD)
    price = len(PRICE.findall(text))
    spec = len(SPEC.findall(text))
    dialog = len(DIALOG.findall(text))
    t_anchor = len(TIME_ANCHOR.findall(text))
    self_n = len(SELF.findall(text))
    headings = len(HEADING.findall(text))
    third = len(THIRD_OBJ.findall(text))

    # 段落长度变异：真人文本段落参差，说明书式文本段落均匀
    paras = [p for p in text.split("\n") if p.strip()]
    lens = [len(p) for p in paras] or [0]
    mean = sum(lens) / len(lens)
    var = (sum((l - mean) ** 2 for l in lens) / len(lens)) ** 0.5 / max(mean, 1)

    scores = {}

    # 叙事：第一人称 + 时间锚 + 对话 + 少指令
    scores["narrative"] = (
        _density(self_n, n) * 0.9
        + _density(t_anchor, n) * 1.6
        + _density(dialog, n) * 1.2
        - _density(instr, n) * 1.4
    )

    # 教程：句首祈使句才是硬信号，光出现"安装/下载"不算
    scores["tutorial"] = (
        _density(instr_start, n) * 3.0
        + headings * 0.6
        + _density(spec, n) * 0.3
        - _density(dialog, n) * 0.8
    )

    # 说明：介绍一个对象。靠"有个东西在被描述"，不靠解释连接词
    scores["explainer"] = (
        _density(third, n) * 1.1
        + _density(explain, n) * 1.2
        + _density(judge, n) * 0.9
        + _density(spec, n) * 0.5
        + _density(price, n) * 0.5
        - _density(t_anchor, n) * 1.4
        - _density(instr_start, n) * 1.0
    )

    # 观点：判断词密集，时间与指令都少
    scores["opinion"] = (
        _density(judge, n) * 1.9
        + _density(explain, n) * 0.4
        - _density(t_anchor, n) * 0.8
        - _density(spec, n) * 0.4
    )

    # 报告：指标词 + 数字
    scores["report"] = (
        _density(report, n) * 2.0
        + _density(spec, n) * 0.6
        + _density(price, n) * 0.3
        - _density(dialog, n) * 1.0
    )

    # 营销：卖点词 + 价格 + 规格
    scores["marketing"] = (
        _density(market, n) * 2.4
        + _density(price, n) * 0.8
        + _density(spec, n) * 0.5
    )

    # 挑最高的；分差太小就承认判不出来
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    top, second = ranked[0], ranked[1]
    gap = top[1] - second[1]
    confident = top[1] >= 1.6 and gap >= 0.8

    # 极短文本密度不可靠："今天天气不错"会因"今天"被算成高密度叙事
    if n < 40:
        return {
            "genre": "unknown", "confidence": "none", "raw_top": None,
            "scores": {}, "gap": 0.0, "confident": False,
            "evidence": {"字数": n, "原因": "文本过短，密度指标不可信"},
        }

    # 兜底规则：不是叙事、不是教程、不是报告、不是营销，那就是说明。
    # 说明文是"默认类"，不该靠加分争来——v2 一开始就是因此被判成 unknown。
    if confident:
        genre, level = top[0], "high"
    elif n >= 150:
        genre, level = "explainer", "low"   # 低置信说明文，按说明文走，但提示复核
    else:
        genre, level = "unknown", "none"

    topic = topic_profile(text)

    return {
        "genre": genre,
        "confidence": level,
        "raw_top": top[0],
        "scores": {k: round(v, 2) for k, v in ranked},
        "gap": round(gap, 2),
        "confident": confident,
        "topic": topic,
        "evidence": {
            "第一人称": self_n, "时间锚点": t_anchor, "对话标记": dialog,
            "句首指令": instr_start, "指令词": instr, "判断词": judge,
            "解释连接": explain, "对象指代": third,
            "指标词": report, "卖点词": market, "价格": price, "规格": spec,
            "小标题": headings, "段长变异": round(var, 2), "字数": n,
        },
    }


# 外部指涉线索：英文标识、书名号、机构后缀。
# 仅供核对材料中的外部参照，不是实体的精确统计，也不是检测风险判据。
PROPER = re.compile(
    r"[A-Za-z][A-Za-z0-9_\-.]{2,}"
    r"|《[^》]{1,20}》"
    r"|[\u4e00-\u9fa5]{2,4}(?:公司|集团|平台|大学|医院|银行|工作室|实验室|出版社|书店|网站|论坛)"
)


def topic_profile(text):
    """题材体检：这道题里有没有别人。

    少量历史样本中，外部指涉数量与检测结果曾同时变化。这只是有限样本的
    相关观察，未控制文体、内容、长度等变量，不能推断因果，也不是通过判据。

    这个函数只匹配英文标识、书名号、机构后缀词，无法可靠识别中文人名，
    机构后缀匹配也可能包含多余文字。输出只是待人工核对的线索，不是完整
    实体计数、写作质量结论或外部检测评级。
    """
    hits = PROPER.findall(text)
    uniq = []
    for h in hits:
        if h not in uniq:
            uniq.append(h)
    return {
        "n": len(uniq),
        "items": uniq[:12],
        "note": "只计英文标识/书名/机构；人名不计入",
    }


# 六类辅助质量提示；主流程十三类路线见 writing.py 的 ROUTES。
ROUTE = {
    "narrative":  "人物处境 + 具体事件 + 连贯叙述 + 真实材料边界",
    "explainer":  "读者问题 + 机制 + 例子 + 适用边界",
    "tutorial":   "前提 + 编号步骤 + 结果验证 + 排错",
    "opinion":    "明确立场 + 证据 + 反例 + 限定条件",
    "report":     "统计口径 + 可追溯来源 + 完整信息 + 有依据的结论",
    "marketing":  "读者需求 + 具体卖点与依据 + 适用限制 + 清楚的行动指引",
    "unknown":    "结合读者与用途确认文体，再参考 writing.py 的主流程路线",
}


def main():
    ap = argparse.ArgumentParser(description="文体判定")
    ap.add_argument("path", nargs="?")
    ap.add_argument("--text")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.text:
        text = a.text
    elif a.path:
        text = open(a.path, encoding="utf-8").read()
    else:
        text = sys.stdin.read()

    r = detect_genre(text)

    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return

    print("=" * 56)
    lvl = {"high": "高", "low": "低（兜底判为说明文，建议人工确认）", "none": "无"}[r["confidence"]]
    print(f"判定：{r['genre']}   置信度：{lvl}")
    print(f"写作提示：{ROUTE[r['genre']]}")
    print("范围：六类启发式辅助判定；主流程十三类路线见 writing.py。")
    print("=" * 56)
    t = r.get("topic") or {}
    if t:
        print(f"题材体检：外部指涉 {t['n']} 个（{t['note']}）")
        if t["items"]:
            print("  命中：" + "、".join(t["items"][:10]))
        print("  这是待核对的线索，可能漏报或误报；不代表写作质量或检测结果。")
        print("=" * 56)
    print("得分：")
    for k, v in r["scores"].items():
        bar = "█" * max(0, int(v * 3))
        print(f"  {k:<10} {v:>6.2f}  {bar}")
    print("\n特征：")
    for k, v in r["evidence"].items():
        print(f"  {k:<8} {v}")


if __name__ == "__main__":
    main()
