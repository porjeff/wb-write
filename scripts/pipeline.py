#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""迭代润色流水线：把「多次润色」变成有状态、可回滚的循环。

不是让 AI 一遍遍整篇重写。每轮只给 3-5 条针对具体句子的指令，改完立刻用
同一把尺子复评；只有分数真的涨了才保留，否则回到上一版重来。

分数只用于同一篇稿子的版本比较：不跨稿比较，不预测检测结果，也不能替代送检。
检测是另一条线，由 pass_gate.py 用同版实测判。

用法：
  python scripts/pipeline.py start 初稿.txt --genre narrative --topic 配门禁卡
  python scripts/pipeline.py next 改稿.md --run 20261118-091500
  python scripts/pipeline.py status --run 20261118-091500
  python scripts/pipeline.py finish --run 20261118-091500

默认把状态放在当前目录 .de-ai-runs/ 下，可用 --runs-dir 改。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
DATA = HERE.parent / "data"

import pass_gate  # noqa: E402
import quality_gate  # noqa: E402
import writing_style  # noqa: E402

BANNED_DIMS = (
    ("boilerplate", "成品腔"),
    ("parallel", "对称结构"),
    ("degree_adv", "程度副词"),
    ("para_open_template", "模板段首"),
)

# 只有这些文体需要有态度的叙述者；说明、报告、教程、新闻不需要
VOICE_GENRES = ("narrative", "fiction", "opinion", "speech", "letter")

CLICHE = re.compile(
    r"进行|提供|有效|提升|赋能|闭环|支撑|抓手|维度|层面|机制|体系|路径|助力|"
    r"至关重要|不可或缺|日益|不断发展|深入探讨"
)
PARALLEL = re.compile(r"不仅.{0,14}而且|一方面.{0,24}另一方面|既.{0,12}又|不是.{0,12}而是")
DEGREE = re.compile(r"非常|较为|相对|显著|大幅|明显|极其|十分(?!钟)|比较|格外|尤其")

# 历史真实检测的最好成绩，不是预测。没有样本的文体写「未验证」。
BASELINE_HINT = {
    "narrative": "0.00-1.00，最好 0.00；具体到某一次经历最容易低分",
    "fiction": "未单独验证；按记录体写，别写成概述",
    "explainer": "0.186-1.00，波动最大；常见科普题基本压不下来",
    "tutorial": "0.549-1.00",
    "opinion": "最好 1.00，没有低风险样本；纯议论最难，改用事例承载观点",
    "review": "最好 1.00；通用评测基线高",
    "marketing": "0.547-1.00；产品宣传基线高",
    "news": "未验证",
    "report": "未验证；按功能保护写，别为降分删结论",
    "academic": "未验证；引用和披露优先",
    "speech": "未验证",
    "letter": "未验证",
}


def baseline_hint(genre: str) -> str:
    return BASELINE_HINT.get(genre, "未验证；先少量送检摸基线，再决定投入")


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8").strip()


def evaluate(text: str, outline: dict | None = None, genre: str = "") -> dict:
    q = quality_gate.analyse(text, genre)
    st = pass_gate.structural(text, outline)
    style = writing_style.style_profile(text)

    score = 100.0
    breakdown: list[tuple[str, float]] = []

    if q["defects"]:
        d = min(45.0, 15.0 * len(q["defects"]))
        score -= d
        breakdown.append(("硬缺陷 %d 项" % len(q["defects"]), -d))
    if st["closure"]:
        score -= 8
        breakdown.append(("结尾落在评价句", -8.0))
    if st["explain_ratio"] > 0.04:
        d = min(15.0, round((st["explain_ratio"] - 0.04) * 300, 1))
        score -= d
        breakdown.append(("解释句 %.1f%%" % (st["explain_ratio"] * 100), -d))
    if st["structure_ready"] is False:
        score -= 12
        breakdown.append(("结构线未达标", -12.0))
    for key, label in BANNED_DIMS:
        v = style.get(key) or 0
        if v > 0:
            score -= 6
            breakdown.append(("%s %.2f" % (label, v), -6.0))
    short = style.get("short_sent_ratio") or 0
    if short > 1:
        short = short / 100.0
    if not (0.12 <= short <= 0.45):
        score -= 5
        breakdown.append(("短句占比 %.0f%%" % (short * 100), -5.0))
    if st["structure_ready"] is not None and st["chars"] < 700:
        score -= 8
        breakdown.append(("篇幅 %d 字符" % st["chars"], -8.0))

    return {
        "score": max(0.0, round(score, 1)),
        "breakdown": [[k, v] for k, v in breakdown],
        "chars": st["chars"],
        "han": st["han"],
        "paras": st["paras"],
        "sentences": st["sentences"],
        "avg_sent_len": q["avg_sent_len"],
        "longest_sent": q["longest_sent"],
        "quality_verdict": q["verdict"],
        "defects": q["defects"],
        "warnings": q["warnings"],
        "closure": st["closure"],
        "closure_text": st["closure_text"],
        "explain_ratio": st["explain_ratio"],
        "structure_ready": st["structure_ready"],
        "unresolved": (st["outline"] or {}).get("unresolved"),
        "digression_ratio": (st["outline"] or {}).get("digression_ratio"),
        "banned": {k: style.get(k) for k, _ in BANNED_DIMS},
        "short_sent_ratio": short,
        "attitude": q["attitude"],
        "static_desc": q["static_desc"],
        "genre": genre,
        "checklist": q.get("checklist") or [],
        "checklist_hard": q.get("checklist_hard") or 0,
    }


def _sents(text: str) -> list[str]:
    return quality_gate.sentences(text)


def collect_fixes(text: str, rep: dict) -> list[dict]:
    """把报告翻成针对具体句子的改法，最多 5 条。"""
    fixes: list[dict] = []
    sents = _sents(text)

    if rep.get("genre") in VOICE_GENRES and rep.get("attitude", 0) == 0:
        fixes.append({
            "title": "给叙述者一个态度",
            "where": "开头第一句",
            "quote": sents[0][:40] if sents else "—",
            "do": "用一句带情绪的话开头（服了／受不了／至于吗），再用事实往下写；"
                  "不要用「随着／近年来／最近」起头。",
            "why": "全文没有一处表态，读起来像观察记录，最像 AI。",
        })

    if rep.get("genre") in ("narrative", "fiction", "opinion") and rep.get("static_desc", 0) >= 2:
        fixes.append({
            "title": "删静态环境描写",
            "where": "含「有股味／泛着／仿佛」的句子",
            "quote": "—",
            "do": "整句删掉，换成一个人在那儿做了什么。",
            "why": "静态描写不推进事件，是文学腔的典型标记。",
        })

    for h in (rep.get("checklist") or [])[:2]:
        fixes.append({
            "title": "清「%s」" % h["label"],
            "where": "全文 %d 处" % h["count"],
            "quote": "—",
            "do": h["fix"],
            "why": "来自 humanizer 26 条模式，属 AI 高频结构。",
        })

    filler = [(i + 1, s) for i, s in enumerate(sents) if quality_gate.FILLER.search(s)]
    if filler:
        fixes.append({
            "title": "删空转套话",
            "where": "第 %d 句" % filler[0][0],
            "quote": filler[0][1][:60],
            "do": "整句删掉。如果它是段首，把下一句提上来，不要补过渡句。",
            "why": "这类话删掉不损失信息，只留下腔调。",
        })

    run, start = 0, 0
    for i, s in enumerate(sents):
        if quality_gate.ABSTRACT.search(s) and not quality_gate.CONCRETE.search(s):
            run += 1
            if run == 1:
                start = i + 1
            if run >= 3:
                fixes.append({
                    "title": "抽象连写换成具体",
                    "where": "第 %d-%d 句" % (start, i + 1),
                    "quote": sents[start - 1][:60],
                    "do": "留一句判断，其余两句各换成一个能看见的动作、物件或数字。",
                    "why": "连续三句都在下判断、没有一个具体锚，是最典型的 AI 腔。",
                })
                break
        else:
            run = 0

    paras = [p for p in text.split("\n") if p.strip()]
    for i in range(1, len(paras)):
        a, b = quality_gate.ngrams(paras[i - 1]), quality_gate.ngrams(paras[i])
        if quality_gate.jaccard(a, b) >= 0.75:
            fixes.append({
                "title": "删复读段",
                "where": "第 %d 段与第 %d 段" % (i, i + 1),
                "quote": paras[i][:50],
                "do": "删掉后一段；如果它带了新信息，只把那半句并进前一段。",
                "why": "相邻两段几乎逐字重复。",
            })
            break

    if rep["closure"]:
        fixes.append({
            "title": "结尾改回物件或动作",
            "where": "最后一句",
            "quote": rep["closure_text"][:50],
            "do": "删掉评价和总结，停在最后出现的那个物件、动作或一句原话上。",
            "why": "评价式收尾是 AI 的固定动作，真人常常说完事就停。",
        })

    def first_hit(pattern, skip=()):
        for i, s in enumerate(sents):
            if (i + 1) in skip:
                continue
            if pattern.search(s):
                return i + 1, s[:60]
        return None

    hit = first_hit(pass_gate.EXPLAIN, skip={i for i, _ in filler})
    if rep["explain_ratio"] > 0.04:
        fixes.append({
            "title": "砍解释句",
            "where": "第 %d 句" % hit[0] if hit else "含「因为/所以/这说明」的句子",
            "quote": hit[1] if hit else "—",
            "do": "删掉因果连接，改成先后顺序；事实留着，「因为/所以」去掉。",
            "why": "解释句占到 %.1f%%，读起来像在讲课。" % (rep["explain_ratio"] * 100),
        })

    if rep["structure_ready"] is False:
        fixes.append({
            "title": "补不回收的支线",
            "where": "正文中段",
            "quote": "—",
            "do": "加一条与主线无关的岔开：新角色过来问一句、手机响了、旁边有个没人管的物件。不解释，不呼应，后文不再提。",
            "why": "当前不回收支线 %s 条，低于 4 条。" % (rep["unresolved"] if rep["unresolved"] is not None else "未标注"),
        })

    if rep["structure_ready"] is not None and rep["chars"] < 700:
        fixes.append({
            "title": "补到 700 字符以上",
            "where": "全文",
            "quote": "—",
            "do": "只补具体过程，不补形容词和总结。",
            "why": "当前 %d 字符，支线长不开。" % rep["chars"],
        })

    patterns = {"boilerplate": CLICHE, "parallel": PARALLEL, "degree_adv": DEGREE}
    for key, label in BANNED_DIMS:
        v = rep["banned"].get(key) or 0
        if v <= 0:
            continue
        hit = first_hit(patterns[key]) if key in patterns else None
        fixes.append({
            "title": "清%s" % label,
            "where": "第 %d 句" % hit[0] if hit else "全文",
            "quote": hit[1] if hit else "—",
            "do": {
                "boilerplate": "把「进行/提供/有效提升/赋能」换成谁做了什么。",
                "parallel": "拆掉「不仅…而且」「一方面…另一方面」，只留有依据的一半。",
                "degree_adv": "删掉「非常/十分/极其/显著」，让事实自己说话。",
                "para_open_template": "换掉段首的「首先/其次/此外/最后」，直接用动作开头。",
            }[key],
            "why": "该维度读数 %.2f，属于低风险样本里恒为 0 的项。" % v,
        })

    q = quality_gate.analyse(text)
    if q["longest_sent"] > 75:
        longest = max(sents, key=lambda s: len(quality_gate.HAN.findall(s)))
        fixes.append({
            "title": "拆长句",
            "where": "最长的一句",
            "quote": longest[:60],
            "do": "在第二个逗号处断开，拆成两句；不要加连接词。",
            "why": "单句 %d 汉字，读起来要喘。" % q["longest_sent"],
        })

    return fixes[:5]


def render_task(run_id: str, round_no: int, rep: dict, champion: dict, fixes: list[dict]) -> str:
    head = [
        "# 第 %d 轮改写任务" % round_no,
        "",
        "当前底稿：`%s`　分数 %.1f" % (champion["file"], champion["score"]),
        "",
        "只改下面 %d 条，不要整篇重写，不要动数字、专名、否定和条件。" % len(fixes),
        "改完另存为一个新文件，不要覆盖底稿。",
        "",
    ]
    if not fixes:
        head.append("没有发现可改项。直接送检，不要再润色。")
        return "\n".join(head)
    for i, f in enumerate(fixes, 1):
        head += [
            "## %d. %s" % (i, f["title"]),
            "",
            "- 位置：%s" % f["where"],
            "- 原句：%s" % f["quote"],
            "- 改法：%s" % f["do"],
            "- 理由：%s" % f["why"],
            "",
        ]
    head += [
        "---",
        "",
        "改完运行：`python scripts/pipeline.py next <新文件> --run %s`" % run_id,
        "分数没涨就回到底稿，不保留这一轮。",
    ]
    return "\n".join(head)


def load_state(runs_dir: Path, run_id: str) -> dict:
    p = runs_dir / run_id / "state.json"
    if not p.exists():
        raise FileNotFoundError("找不到 run：%s" % p)
    return json.loads(p.read_text(encoding="utf-8"))


def save_state(runs_dir: Path, run_id: str, st: dict) -> None:
    (runs_dir / run_id / "state.json").write_text(
        json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


def cmd_start(args) -> int:
    src = Path(args.file)
    if not src.exists():
        print("找不到文件：%s" % src, file=sys.stderr)
        return 2
    text = read(src)
    if not text:
        print("文件是空的", file=sys.stderr)
        return 2

    outline = None
    if args.outline:
        outline = json.loads(Path(args.outline).read_text(encoding="utf-8"))

    runs_dir = Path(args.runs_dir)
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    d = runs_dir / run_id
    d.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, d / "r0.md")

    rep = evaluate(text, outline, args.genre)
    state = {
        "run": run_id,
        "topic": args.topic or src.stem,
        "genre": args.genre,
        "outline": outline,
        "created": datetime.now().astimezone().isoformat(),
        "rounds": [{"file": "r0.md", "score": rep["score"], "verdict": "baseline", "report": rep}],
        "champion": {"file": "r0.md", "score": rep["score"], "round": 0},
        "detections": [],
    }
    save_state(runs_dir, run_id, state)

    fixes = collect_fixes(text, rep)
    task = render_task(run_id, 1, rep, state["champion"], fixes)
    (d / "r1.task.md").write_text(task, encoding="utf-8")

    print("run       %s" % run_id)
    print("目录      %s" % d)
    print("检测基线  %s" % baseline_hint(args.genre))
    print("基线分数  %.1f（内部质量标准，不是检测分数）" % rep["score"])
    for k, v in rep["breakdown"]:
        print("          %-22s %+.1f" % (k, v))
    print("质量      %s%s" % (rep["quality_verdict"],
                             "（%s）" % rep["defects"][0] if rep["defects"] else ""))
    print("结构      %s" % ("达标" if rep["structure_ready"] else
                           "未达标" if rep["structure_ready"] is False else "未标注支线"))
    print("任务单    %s" % (d / "r1.task.md"))
    return 0


def cmd_next(args) -> int:
    runs_dir = Path(args.runs_dir)
    state = load_state(runs_dir, args.run)
    d = runs_dir / args.run

    src = Path(args.file)
    if not src.exists():
        print("找不到文件：%s" % src, file=sys.stderr)
        return 2
    text = read(src)
    rep = evaluate(text, state.get("outline"), state.get("genre", ""))

    round_no = len(state["rounds"])
    name = "r%d.md" % round_no
    shutil.copyfile(src, d / name)
    keep = rep["score"] > state["champion"]["score"]

    state["rounds"].append({
        "file": name,
        "score": rep["score"],
        "verdict": "keep" if keep else "discard",
        "report": rep,
        "source": str(src),
    })
    if keep:
        state["champion"] = {"file": name, "score": rep["score"], "round": round_no}
    save_state(runs_dir, args.run, state)

    champ = state["champion"]
    print("本轮分数  %.1f（上一版 %.1f）" % (rep["score"], state["rounds"][-2]["score"]))
    print("判定      %s" % ("保留，成为新底稿" if keep else "丢弃，回到底稿 %s" % champ["file"]))
    for k, v in rep["breakdown"]:
        print("          %-22s %+.1f" % (k, v))

    champ_path = d / champ["file"]
    champ_text = read(champ_path)
    champ_rep = next(r["report"] for r in state["rounds"] if r["file"] == champ["file"])
    fixes = collect_fixes(champ_text, champ_rep)
    task = render_task(args.run, round_no + 1, champ_rep, champ, fixes)
    (d / ("r%d.task.md" % (round_no + 1))).write_text(task, encoding="utf-8")

    if keep:
        print("下一轮    %s" % (d / ("r%d.task.md" % (round_no + 1))))
    else:
        print("下一轮    基于底稿 %s 重新改：%s" % (champ["file"], d / ("r%d.task.md" % (round_no + 1))))
    if not fixes:
        print("          没有可改项，直接送检。")
    return 0


def cmd_status(args) -> int:
    runs_dir = Path(args.runs_dir)
    state = load_state(runs_dir, args.run)
    print("run       %s  [%s]" % (state["run"], state.get("genre", "")))
    print("题目      %s" % state.get("topic", ""))
    print("底稿      %s  %.1f" % (state["champion"]["file"], state["champion"]["score"]))
    print()
    print("%-8s %-8s %-8s %s" % ("轮次", "文件", "分数", "判定"))
    for i, r in enumerate(state["rounds"]):
        print("%-8d %-8s %-8.1f %s" % (i, r["file"], r["score"], r["verdict"]))
    return 0


def cmd_finish(args) -> int:
    runs_dir = Path(args.runs_dir)
    state = load_state(runs_dir, args.run)
    d = runs_dir / args.run
    champ = state["champion"]
    rep = next(r["report"] for r in state["rounds"] if r["file"] == champ["file"])
    print("定稿      %s" % (d / champ["file"]))
    print("分数      %.1f（基线 %.1f）" % (rep["score"], state["rounds"][0]["score"]))
    print("字符      %d  段 %d  句 %d" % (rep["chars"], rep["paras"], rep["sentences"]))
    print("质量      %s" % rep["quality_verdict"])
    if rep["defects"]:
        for x in rep["defects"]:
            print("          缺陷 %s" % x)
    print()
    print("质量分和检测是两条线：分数高只说明没有硬缺陷，过不过检要送检。")
    print("接下来只能做一件事：把这份正文逐字送去检测，用 pass_gate 判交付。")
    print("  python scripts/pass_gate.py %s --proof-dir . --name <前缀>" % (d / champ["file"]))
    return 0


def _briefs() -> dict:
    p = DATA / "genre-briefs.json"
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("genres") or {}


def _compose_structure(genre: str) -> list[str]:
    """按文体功能给骨架，不规定人称、情绪、经历、失败或支线比例。"""
    structures = {
        "tutorial": [
            "1. 任务：这篇要完成哪一步",
            "2. 前提：版本、条件、缺了会怎样",
            "3. 操作：按真实顺序写，关键数值原样保留",
            "4. 失败条件：哪一步会不成立，怎么判断",
            "5. 完成状态：做到什么算做完，停在检查动作上",
        ],
        "explainer": [
            "1. 问题：读者具体想知道什么",
            "2. 事实：可核对的现象、数据或原文",
            "3. 过程：事实之间怎么连起来",
            "4. 边界：哪些情况不适用，哪些还没查清",
            "5. 收尾：停在最后一个事实上，不升华",
        ],
        "report": [
            "1. 结论：先给当前能成立的判断",
            "2. 口径：样本、时间、来源、定义",
            "3. 结果：按重要性排列，不按好看程度排列",
            "4. 限制：数据缺口和不能外推的部分",
            "5. 完整结论：与开头一致，不新增依据",
        ],
        "news": [
            "1. 事实：什么时候、哪里、发生了什么",
            "2. 来源：谁说的，原话或原始材料",
            "3. 背景：只放理解这件事必需的部分",
            "4. 未确认：哪里还没有核实",
            "5. 收尾：停在下一次可观察的动作上",
        ],
        "opinion": [
            "1. 主张：一句能被反驳的判断",
            "2. 依据：能指出来的事实或材料",
            "3. 反例：什么情况下主张不成立",
            "4. 不站队的部分：说明为什么不下结论",
            "5. 收尾：停在边界上，不喊口号",
        ],
        "review": [
            "1. 使用场景：这台东西在什么任务里被用",
            "2. 规格：原文或包装上的数值",
            "3. 实测：做了什么、看到什么",
            "4. 缺点：哪里不好用",
            "5. 适合与不适合：写给谁看，别写成全民推荐",
        ],
        "marketing": [
            "1. 任务：读者要完成的一件事",
            "2. 产品事实：功能、价格、限制",
            "3. 原句对照：改前改后都能核对",
            "4. 边界：哪些人不适合",
            "5. 行动：一个具体入口，不堆口号",
        ],
        "academic": [
            "1. 问题：研究问题与范围",
            "2. 方法：来源、口径、限定条件",
            "3. 结果：与证据一一对应",
            "4. 讨论：反例、误差、适用范围",
            "5. 结论：不超出证据强度",
        ],
        "fiction": [
            "1. 场景：一个可进入的时间地点",
            "2. 动作：人物做了什么，不写动机解释",
            "3. 反应：别人做了什么，不写内心独白",
            "4. 枝节：可有可无，不设比例，不强行回收",
            "5. 收尾：停在动作或物件上",
        ],
        "narrative": [
            "1. 场景：一个可进入的时间地点",
            "2. 动作：人物做了什么，不写动机解释",
            "3. 反应：别人做了什么，不写内心独白",
            "4. 枝节：可有可无，不设比例，不强行回收",
            "5. 收尾：停在动作或物件上",
        ],
    }
    return structures.get(genre, [
        "1. 问题：这篇要解决什么",
        "2. 证据：可核对的事实或材料",
        "3. 推进：按文体需要组织，不套固定开场",
        "4. 边界：什么情况下不成立",
        "5. 收尾：停在具体信息上",
    ])


def cmd_compose(args) -> int:
    """生成端：给 AI 一份能一次写对的指令，而不是写完再改。"""
    b = _briefs().get(args.genre) or _briefs().get("narrative") or {}
    if not b:
        print("缺 data/genre-briefs.json", file=sys.stderr)
        return 2
    pct = lambda v: "%.0f%%" % (v * 100)
    lines = [
        "# 生成指令",
        "",
        "## 任务",
        "",
        "写一篇 %d-%d 字的%s。题目：%s。读者：%s。" %
        (b["chars"][0], b["chars"][1], args.genre, args.topic or "（待定）",
         args.reader or "普通读者"),
        "按文体功能写。不强制人称、情绪、失败经历、承认不知道、支线比例或他者原话。",
        "用于送检的正文默认不少于 700 字；低于 600 字只作观测，不作为交付样本。",
        "",
        "## 硬约束（写完逐项核对）",
        "",
        "- 全文 %d-%d 字符" % tuple(b["chars"]),
        "- 段落 %d-%d 段，每段 1-2 句" % tuple(b["paras"]),
        "- 平均句长 %d-%d 汉字，最长不超过 %d" %
        (b["avg_sent_len"][0], b["avg_sent_len"][1], b["longest_sent"]),
        "- 短句（≤10 汉字）占 %s-%s" %
        (pct(b["short_sent_ratio"][0]), pct(b["short_sent_ratio"][1])),
        "- 数字与专名每百字 %.1f-%.1f 个" % tuple(b["concrete_per_100"]),
        "- 时间锚每百字 %.1f-%.1f 个" % tuple(b["time_per_100"]),
        "- 对话、列表、步骤编号按文体功能保留，不设统一比例",
        "",
        "## 禁止（措辞层，全文体统一）",
        "",
        "- 第三方转述：本文／所谓／可以看到／笔者认为",
        "- 语义转换：意味着／体现了／说明了／标志着",
        "- AI 行业词：赋能／闭环／抓手／底层逻辑",
        "- 对举与预告：不是X而是Y／一方面另一方面／拦三件事／以下几点",
        "- 训示与套话：你要／别拿／值得注意的是／综上所述",
        "- 拟人化喻体：像一位可靠的管家那样",
        "- 过程痕迹：thinking／Plan／思考过程 留在正文",
        "",
        "## 结构（按文体功能，不换题不套人设）",
        "",
        *_compose_structure(args.genre),
        "",
        "## 判断（按证据，不按模板）",
        "",
        "- 有依据就取舍，没依据就降低断言强度",
        "- 不为了「有立场」硬加情绪、态度或第一人称",
        "- 结论不能大于证据；不编造人、话、事故、来源",
        "",
        "## 跨文体措辞测试",
        "",
        "- 信息增量：删掉某段后下一段仍成立，就补新信息或删",
        "- 隐喻删除：删掉比喻后意思不变，就删比喻",
        "- 歧义回收：看似有深意的含混句要被后文回收，否则写清楚",
        "- 署名删除：删掉署名放到谁名下都成立，就补作者真正知道的约束或降低断言",
        "- 弱信号按簇：1-2 个破折号、设问、比喻不改；同段 3 个以上才按簇重写",
        "",
        "## 写完自检",
        "",
        "先跑 preflight，再按上面测试逐项核对。不要为了凑数加东西，加了就删。",
    ]
    text = "\n".join(lines)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print("生成指令  %s" % args.out)
    else:
        print(text)
    return 0


CHECKS = [
    ("chars", "字符", "chars"),
    ("paras", "段数", "paras"),
    ("avg_sent_len", "平均句长", "avg_sent_len"),
    ("longest_sent", "最长句", "longest_sent"),
    ("short_sent_ratio", "短句占比", "short_sent_ratio"),
    ("concrete_per_100", "具体锚", "concrete_per_100"),
]

REWRITE_HINT = {
    "chars": ("太短", "补两段与主线无关的细节，不要加解释"),
    "paras": ("段数不对", "合并相邻的短段，或把长段拆开"),
    "avg_sent_len": ("句长偏离", "拆长句，或把两句并成一句"),
    "longest_sent": ("长句失控", "在第二个逗号处拆开"),
    "short_sent_ratio": ("短句比例偏离", "补短动作句，或合并碎句"),
    "concrete_per_100": ("具体锚不足", "补数字、型号、时间，不要加形容词"),
}


def cmd_rewrite(args) -> int:
    """不达标时给重写指令，不是修补指令。"""
    text = Path(args.file).read_text(encoding="utf-8").strip()
    rep = evaluate(text, None, args.genre)
    b = _briefs().get(args.genre) or _briefs().get("narrative") or {}
    out = ["# 重写指令", "", "不要在原稿上改句子。按下面的换法重写一遍。", ""]
    bad = 0
    for key, label, field in CHECKS:
        if key not in b:
            continue
        lim = b[key]
        val = rep.get(field)
        if val is None:
            continue
        if key == "longest_sent":
            lo, hi = 0, lim
        elif isinstance(lim, (list, tuple)):
            lo, hi = lim
        else:
            lo, hi = 0, lim
        if not (lo <= val <= hi):
            bad += 1
            out.append("- %s %.2f，要求 %s-%s。%s" %
                       (label, val, lo, hi, REWRITE_HINT.get(key, ("", ""))[1]))
    if bad == 0:
        out = ["# 重写指令", "", "数值全部在区间内，不需要重写。直接送检。"]
    else:
        out.append("")
        out.append("## 重写时换这三处")
        out.append("")
        out.append("1. 开头换成一个动作，删掉第一句背景")
        out.append("2. 对话只留说了具体内容的那几句，应答句删掉")
        out.append("3. 结尾停在最后出现的物件上")
    text = "\n".join(out)
    print(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="迭代润色流水线：小步改、复评、只保留赢的那版")
    ap.add_argument("--runs-dir", default=".de-ai-runs", help="状态目录，默认 ./.de-ai-runs")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("start", help="建立 run 并生成第一轮任务")
    s.add_argument("file")
    s.add_argument("--genre", default="")
    s.add_argument("--topic", default="")
    s.add_argument("--outline", help="支线清单 JSON")
    s.set_defaults(func=cmd_start)

    n = sub.add_parser("next", help="提交一轮改稿，复评并决定保留或回滚")
    n.add_argument("file")
    n.add_argument("--run", required=True)
    n.set_defaults(func=cmd_next)

    st = sub.add_parser("status", help="查看轮次")
    st.add_argument("--run", required=True)
    st.set_defaults(func=cmd_status)

    f = sub.add_parser("finish", help="输出定稿与送检命令")
    f.add_argument("--run", required=True)
    f.set_defaults(func=cmd_finish)

    c = sub.add_parser("compose", help="生成端：输出一次写对的指令")
    c.add_argument("--genre", default="narrative")
    c.add_argument("--topic", default="")
    c.add_argument("--reader", default="")
    c.add_argument("--out")
    c.set_defaults(func=cmd_compose)

    r = sub.add_parser("rewrite", help="不达标时给重写指令，不是修补")
    r.add_argument("file")
    r.add_argument("--genre", default="narrative")
    r.set_defaults(func=cmd_rewrite)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    sys.exit(main())
