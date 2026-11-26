#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""锁住 transform.py 的两个能力边界。

关键断言是「反向」的：真实样本（含两篇被判 100% 的）语义体检分必须是 0。
这不是 bug，是已确认的结论——被判 100% 的稿子语义层往往是干净的，
所以任何一次「体检分低 = 能过」的推论都要被这个测试拦住。
"""

from contextlib import redirect_stdout
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from transform import (  # noqa: E402
    anchor_verdict, anchors, audit_text, count_cjk, fidelity, print_semantic,
)

PASS = []
FAIL = []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("%s %s%s" % ("ok  " if cond else "FAIL", name, ("  " + detail) if detail and not cond else ""))


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def score(text):
    rows = audit_text(text)
    return sum(r["score"] for r in rows if r["score"] > 0)


# ---------- 正向：典型 AI 腔必须被抓到 ----------
AI_TONE = """首先，人工智能技术正在深刻改变各行各业的运作方式。它在数据处理和模式识别方面具有显著优势，能够有效提升组织的运营效率。

其次，这一转变不仅是技术层面的升级，更是管理模式的重构。企业通过引入相关系统，实现了流程的自动化，问题得到有效解决。

最后，值得关注的是，数据表明这类实践带来了显著的价值。市场给出了积极的反馈，行业整体呈现出良好的发展态势。

综上所述，企业应当积极拥抱数字化转型，为未来的可持续发展奠定坚实基础。"""

s = score(AI_TONE)
check("典型 AI 腔 ≥60 分", s >= 60, "实得 %.1f" % s)

rows = audit_text(AI_TONE)
kinds = {k for r in rows for k, _ in r["tags"]}
for k in ("abstract", "neg_frame", "fake_agent", "enum", "copula", "inflate"):
    check("AI 腔命中 %s" % k, k in kinds, str(sorted(kinds)))

# ---------- 语境提示：命中信号不能破坏步骤、结论或合理主语 ----------
HINT_CASES = [
    ("教程步骤", "首先，备份文档。其次，关闭编辑器。再次，恢复备份。", "enum"),
    ("完整收尾", "验证后请保存备份，为下次恢复奠定基础；我总算松了口气。", "inflate"),
    ("合理无生命主语", "数据表明上传耗时为3秒。", "fake_agent"),
]
for name, text, kind in HINT_CASES:
    rows = audit_text(text)
    check(name + " 仍命中原检测信号", any(k == kind for row in rows for k, _ in row["tags"]))
    output = io.StringIO()
    with redirect_stdout(output):
        print_semantic(rows, count_cjk(text))
    report = output.getvalue()
    if kind == "enum":
        check("教程报告不要求打乱步骤或倒置因果",
              all(word not in report for word in ("打散顺序", "第三点提前", "因果倒置")), report)
        check("教程报告检查重复与逻辑并保留功能性顺序",
              all(word in report for word in ("重复", "逻辑", "保留", "顺序")), report)
    elif kind == "inflate":
        check("收尾报告不要求不了了之", "不了了之" not in report, report)
        check("收尾报告只删空泛赞美并保留结论行动情绪",
              all(word in report for word in ("空泛", "赞美", "保留", "结论", "行动", "情绪")), report)
    else:
        check("主语报告不直接定性为假施动", "假施动" not in report, report)
        check("主语报告要求语境审阅并允许保留",
              all(word in report for word in ("语境", "审阅", "无生命主语", "保留")), report)

# ---------- 反向：真实样本必须低分 ----------
CASES = [
    ("tests/exp/L3.txt", 10, "L3 朱雀 0%"),
    ("tests/exp/L1.txt", 10, "L1 朱雀 100%（局部毒段）"),
    ("tests/longform/W2_修车摊_单场景.txt", 10, "W2 人工 100%"),
]
for rel, cap, desc in CASES:
    p = os.path.join(ROOT, rel)
    if not os.path.exists(p):
        check(desc + "（必需样本缺失）", False, rel)
        continue
    s = score(read(p))
    check("%s 语义分 ≤%d" % (desc, cap), s <= cap, "实得 %.1f" % s)

# ---------- 保真审计 ----------
BEFORE = "剂量 500mg，年费 68 元，转化率 3.2%。他说不保证，可能还要等等。"
AFTER_BAD = "剂量 500g，年费 86 元，转换率 3.2%。他说保证，还要等。"
issues, a, b = fidelity(BEFORE, AFTER_BAD)
names = " ".join(i[1] for i in issues)
check("抓到数字被改（68→86）", "数字" in names, names)
check("抓到单位被改（mg→g）", "单位" in names, names)
check("抓到否定被删（不保证→保证）", "否定" in names, names)
check("抓到术语错乱（转化率→转换率）", "术语" in names, names)
check("全部标为严重", any(i[0] == "严重" for i in issues))

AFTER_OK = "剂量 500mg，年费 68 元，转化率 3.2%。他说不保证，可能还要等等。"
issues2, _, _ = fidelity(BEFORE, AFTER_OK)
check("原样比对零问题", len(issues2) == 0, str(issues2))

# ---------- 情态词被抹平要报警 ----------
issues3, _, _ = fidelity("这可能是缓存导致，大概三天后才复现。", "这是缓存导致，三天后复现。")
check("情态词减少被标出", any("情态" in i[1] for i in issues3), str(issues3))

# ---------- 条件、范围与受保护内容：最小失真原则的可执行检查 ----------
COND_BEFORE = "只有在复测通过后才会发布，未通过的模块继续留在测试环境，耗时降至3秒。"
COND_AFTER = "复测通过后即可发布，耗时降至3秒。"
cond_issues, _, _ = fidelity(COND_BEFORE, COND_AFTER)
cond_names = " ".join(i[1] for i in cond_issues)
check("抓到必要条件被写成充分条件", "条件" in cond_names, cond_names)
check("条件改写时否定删除仍被标出", "否定" in cond_names, cond_names)

kept, _, _ = fidelity(COND_BEFORE, COND_BEFORE)
check("条件原样保留不误报", not any("条件" in i[1] for i in kept), str(kept))

range_issues, _, _ = fidelity("至少3项尚未验证，其余均已通过。", "3项尚未验证，其余均已通过。")
check("范围词丢失被标出", any("范围" in i[1] for i in range_issues), str(range_issues))

prot_issues, _, _ = fidelity("配置见 https://example.com/a ，执行 `run.sh` 后重启。",
                             "配置见 https://example.com/a 后重启。")
check("受保护内容丢失被标为严重（URL/代码/路径/ID）",
      any("受保护" in i[1] and i[0] == "严重" for i in prot_issues), str(prot_issues))

import subprocess  # noqa: E402
import tempfile  # noqa: E402

with tempfile.TemporaryDirectory() as td:
    pa = os.path.join(td, "a.txt")
    pb = os.path.join(td, "b.txt")
    with open(pa, "w", encoding="utf-8") as f:
        f.write(COND_BEFORE)
    with open(pb, "w", encoding="utf-8") as f:
        f.write(COND_AFTER)
    run = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "transform.py"),
                          "fidelity", pa, pb, "--json"],
                         capture_output=True, text=True, encoding="utf-8")
    check("fidelity --json 可机读且有严重问题时退出码1",
          run.returncode == 1 and '"severe"' in run.stdout, (run.stdout + run.stderr)[:120])

# ---------- 结构指标 ----------
from transform import structure_metrics  # noqa: E402

# 只验证可观察的结构差异，不将这些数值解释为写作质量或检测通过率。
UNIFORM = """首先，整理桌面文件。

其次，归类桌面文件。

最后，保存桌面文件。"""

VARIED = """停。

桌上堆着发票和旧说明书，抽屉里还有三封没有拆开的信，我把每一张纸展开再折回去，直到窗外的路灯全部亮了才找到要交的那份收据。

收好。门关上了。"""

uniform = structure_metrics(UNIFORM)
varied = structure_metrics(VARIED)
METRIC_FIELDS = {"句长CV", "短句占比%", "长句占比%", "段落CV", "段首连接词%",
                 "空转大词", "枚举标记", "_句数", "_段数", "_字数"}
for name, text, metrics, sentence_count in [
    ("整齐枚举稿", UNIFORM, uniform, 3),
    ("错落叙述稿", VARIED, varied, 4),
]:
    check(name + " 指标字段完整", set(metrics) == METRIC_FIELDS, str(sorted(metrics)))
    check(name + " 指标均为数值", all(isinstance(value, (int, float)) for value in metrics.values()), str(metrics))
    check(name + " 段数为3", metrics["_段数"] == 3, str(metrics["_段数"]))
    check(name + " 句数正确", metrics["_句数"] == sentence_count, str(metrics["_句数"]))
    check(name + " 汉字数与原文一致", metrics["_字数"] == count_cjk(text), str(metrics["_字数"]))

check("整齐稿句长CV为0", uniform["句长CV"] == 0, str(uniform["句长CV"]))
check("整齐稿段落CV为0", uniform["段落CV"] == 0, str(uniform["段落CV"]))
check("错落稿句长CV高于整齐稿", varied["句长CV"] > uniform["句长CV"], str((varied["句长CV"], uniform["句长CV"])))
check("错落稿段落CV高于整齐稿", varied["段落CV"] > uniform["段落CV"], str((varied["段落CV"], uniform["段落CV"])))
check("整齐稿有枚举而错落稿没有", uniform["枚举标记"] > 0 and varied["枚举标记"] == 0, str((uniform["枚举标记"], varied["枚举标记"])))
check("错落稿长句占比为25%且高于整齐稿", varied["长句占比%"] == 25.0 and varied["长句占比%"] > uniform["长句占比%"], str((varied["长句占比%"], uniform["长句占比%"])))
check("整齐稿短句占比100%而错落稿75%", uniform["短句占比%"] == 100.0 and varied["短句占比%"] == 75.0, str((uniform["短句占比%"], varied["短句占比%"])))
check("整齐稿有段首连接词而错落稿没有", uniform["段首连接词%"] > 0 and varied["段首连接词%"] == 0, str((uniform["段首连接词%"], varied["段首连接词%"])))

AI_M = structure_metrics(AI_TONE)
check("AI 腔段首连接词占比高", AI_M["段首连接词%"] >= 50.0, str(AI_M["段首连接词%"]))

# ---------- 经验锚：两条路线的判定 ----------
# 校准依据是 6 篇真实过线样本与 4 篇未过线样本；这里用构造文本锁行为，
# 不把真实稿件放进发布包。断言只锁"能不能分开"，不锁具体数值。
SCENE = (
    "我表哥三十六了，还没结婚。上个月我姑托人给他介绍了一个，在县城开美甲店的。\n\n"
    "见面那天定在周日中午，地点是我姑定的，一家做鱼的馆子。我姑让我跟着去，说多个人不冷场。\n\n"
    "我表哥穿了件带领子的衬衫，扣子扣到最上面一颗。他平时不这么穿。\n\n"
    "女方来得晚，进门先站在门口看了一圈，才走过来。她坐下以后把包放在腿上，没放椅子上。\n\n"
    "我姑开始说话，说的都是我表哥的好：在供电所上班，有编制，房子买在新区。\n\n"
    "女方听着，点头，没接话。"
)
ADVICE = (
    "评测这类内容时，需要关注几个关键指标。首先应该确认容量口径，其次建议核对肩带宽度。\n\n"
    "通常来说，用户可以结合自身需求判断。值得注意的是，面料参数往往容易被误解，这体现了信息不对称。\n\n"
    "总体而言，建议读者理性选择，核心是匹配真实需求。"
)
m_scene = anchors(SCENE)
v_scene = anchor_verdict(m_scene)
m_advice = anchors(ADVICE)
v_advice = anchor_verdict(m_advice)

check("场景稿判为经验锚且达标", v_scene["ok"] and v_scene["route"] == "经验锚",
      str(v_scene))
check("场景稿时间锚高于建议稿", m_scene["时间"] > m_advice["时间"],
      str((m_scene["时间"], m_advice["时间"])))
check("建议稿判为未达标", not v_advice["ok"], str(v_advice))
check("建议稿抽象句占比高于场景稿", m_advice["抽象句占比"] > m_scene["抽象句占比"],
      str((m_advice["抽象句占比"], m_scene["抽象句占比"])))
check("未达标时给出缺口而不是空列表", len(v_advice["gap"]) > 0, str(v_advice["gap"]))
check("两条路线缺口都计数", v_advice["narrative_gap"] > 0 and v_advice["info_gap"] > 0,
      str((v_advice["narrative_gap"], v_advice["info_gap"])))

print()
print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
