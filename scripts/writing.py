#!/usr/bin/env python3
"""Offline writing contracts and scoped, reversible feedback memory.

The assistant writes the article. This script plans work and recalls evidence;
it does not call an LLM, judge authorship or train model weights.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STORE = ROOT / "data" / "writing-memory.jsonl"
POLICY_PATH = ROOT / "data" / "writing-policy.json"
ROUTES = {
    "narrative": ["scene", "action", "change", "ending"],
    "fiction": ["premise", "character_goal", "conflict", "consequence"],
    "explainer": ["reader_question", "mechanism", "example", "boundary"],
    "tutorial": ["prerequisites", "numbered_steps", "verification", "troubleshooting"],
    "opinion": ["claim", "evidence", "counterargument", "qualified_conclusion"],
    "report": ["scope_and_period", "findings", "causes_and_uncertainty", "actions_and_owners"],
    "marketing": ["audience_need", "verifiable_benefit", "limitations", "honest_call_to_action"],
    "news": ["verified_event", "attributed_sources", "context", "unknowns"],
    "academic": ["question", "literature_and_method", "results_from_material", "limitations"],
    "speech": ["audience_connection", "central_point", "spoken_examples", "closing"],
    "review": ["evaluation_criteria", "evidence", "comparisons", "verdict_and_scope"],
    "correspondence": ["purpose", "necessary_context", "requested_action", "closing"],
    "custom": ["reader_goal", "required_conventions", "evidence", "task_specific_ending"],
}
# 材料决定过检路线，不是文体决定。阈值来自真实检测样本，属小样本校准。
MATERIAL_ROUTES = {
    "firsthand": {
        "name": "经验锚",
        "basis": "第一手经历：具体时间、地点、人物、对话、动作",
        "targets": {"时间锚/千字": "9-23", "对话标记/千字": "11-30",
                    "抽象句占比": "<=8%", "均句长": "12-15"},
        "how": "先跑 rules.py diagnose 拿本篇规则卡。叙事/小说类通常收紧作者解释与收束；"
               "教程、报告、评论等文体按各自功能保护决定，不套同一套写法。"
               "跨文体共同要求只有一条：指称要唯一，写“她把包放在腿上，没放椅子上”"
               "而不是“通勤包要看好不好用”。规则卡的「写作方式」分区与材料无关："
               "先清禁止项（成品腔、对称结构、程度副词、段落模板开头），倾向项只给方向不凑阈值；"
               "按 rules.py style-matrix 看本篇启停。",
        "hints": [
            "以下仅作叙事路线默认提示，其他文体一律以 rules.py 的本篇规则卡为准。",
            "叙事稿：至少两个他者在场，一人做有后果的事，另一人作出可见反应。",
            "叙事稿：少写元认知、推论、总结、评价和写作过程。",
            "叙事稿：结尾停在动作或一句原话上，不回扣、不升华。",
            "教程/报告/学术：解释、步骤、结论、引用都是功能，不得为降分删。",
        ],
        "check": ("python scripts/rules.py diagnose 稿子.txt --genre <文体> --material firsthand"
                  "（transform.py anchors 稿子.txt 只作密度参考）"),
        "cross_check": ("python scripts/transform.py scene 稿子.txt --strict（仅叙事/小说）；"
                        "python scripts/transform.py anchors 稿子.txt（密度参考，不否决）"),
        "calibration": ("3 篇过线叙事样本 0.0/0.0/0.0：讲述句占比 0–2.4%、他者反应 4–9 句、"
                        "唯一指称 3–5 处、结尾均不收束。同期 6 篇 1.0 稿："
                        "讲述句 16–65%、他者反应 0。复盘稿把具体合计堆到 34.2 仍 1.0。"
                        "六版同稿全部通过 scene 门禁，实测仍在 0.3443–1.0 之间："
                        "门禁是必要非充分条件；以上均为叙事路线证据，不外推到其他文体。"),
        "blocked": "没有真实经历时不得编造；改用 product_facts 或按 none 处理。"
                   "有经历但写成第一人称复盘时，按本篇规则卡判断要不要收紧讲述，不强制所有文体白描。",
    },
    "product_facts": {
        "name": "反推荐骨架",
        "basis": "只有产品或事件事实，没有亲历",
        "targets": {"反推荐表态": ">=1（校准样本 5）", "条件判断": ">=2（校准样本 4）",
                    "抽象句占比": "<=10%", "均句长": "<=26"},
        "how": "先跑 rules.py diagnose 拿本篇规则卡；该文体允许判断与评价，"
               "但要把结论挂在具体位置、条件或可核对的来源上。",
        "check": "python scripts/rules.py diagnose 稿子.txt --genre <文体> --material product_facts",
        "calibration": "1 篇过线样本，综合风险 0.186；属该路线证据，不套用到叙事以外的模板",
        "blocked": "只有产品事实时不要伪造亲历体验或虚构使用时长。",
    },
    "none": {
        "name": "不承诺过检",
        "basis": "既无第一手经历，也无具体产品事实",
        "targets": {},
        "how": "先索取材料；只能交付知识整理，并明确说明它大概率过不了检，不假装达标。"
               "内容锚维度权重归零；写作方式规则与有没有材料无关，仍按文体生效"
               "（像真人写作指句子怎么走、语气怎么拿捏，不是指写一件具体的事）。",
        "check": "python scripts/rules.py diagnose 稿子.txt --genre <文体> --material none",
        "calibration": "无过线样本",
        "blocked": "不得用编造场景、虚构数据或假身份替代材料。",
    },
}

PREFERENCES = {    "tone": {"formal", "conversational", "restrained", "warm"},
    "structure": {"numbered", "headings", "continuous"},
    "ending": {"complete", "open", "actionable"},
    "density": {"concise", "detailed"},
    "stance": {"direct", "qualified"},
    "person": {"first", "third", "neutral"},
}


def utcnow():
    return datetime.now(timezone.utc)


def policy():
    return json.loads(POLICY_PATH.read_text(encoding="utf-8"))


def load_events(path):
    if not path.exists():
        return []
    events = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            if not isinstance(event, dict) or not event.get("id") or not event.get("kind"):
                raise ValueError("invalid event")
            events.append(event)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"Memory line {i} is invalid; preserve it for repair") from exc
    return events


def append_event(path, event):
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_suffix(path.suffix + ".lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise ValueError("Memory is locked; another writer or interrupted operation requires inspection") from exc
    try:
        load_events(path)
        event = {"schema": 1, "id": uuid.uuid4().hex, "ts": utcnow().isoformat(), **event}
        needs_newline = False
        if path.exists() and path.stat().st_size:
            with path.open("rb") as existing:
                existing.seek(-1, os.SEEK_END)
                needs_newline = existing.read(1) not in (b"\n", b"\r")
        with path.open("a", encoding="utf-8") as stream:
            if needs_newline:
                stream.write("\n")
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        return event
    finally:
        os.close(fd)
        lock.unlink()


def parse_preference(value):
    key, sep, val = value.partition("=")
    if not sep or val not in PREFERENCES.get(key, set()):
        raise ValueError("Unsupported preference; use the enumerated key=value values in --help")
    return key, val


def metrics(text):
    sentences = [re.sub(r"\s+", "", x) for x in re.split(r"[。！？!?]+", text) if x.strip()]
    paragraphs = [x for x in re.split(r"\n\s*\n|\n", text) if x.strip()]
    lengths = [len(x) for x in sentences]
    if len(lengths) < 2:
        raise ValueError("At least two sentences are needed for a descriptive style profile")
    return {
        "sentence_mean": round(statistics.mean(lengths), 2),
        "sentence_cv": round(statistics.pstdev(lengths) / max(statistics.mean(lengths), 1), 3),
        "paragraph_mean": round(statistics.mean([len(x) for x in paragraphs]), 2),
        "question_fraction": round(len(re.findall(r"[？?]", text)) / len(lengths), 3),
    }


def recall(path, author, genre, now=None):
    now = now or utcnow()
    cfg = policy()
    events = load_events(path)
    retired = {e["target"] for e in events if e["kind"] == "retire"}
    scoped = [e for e in events if e["id"] not in retired and e.get("author") == author
              and e.get("genre") == genre]
    latest = {}
    samples = {}
    for e in scoped:
        if e["kind"] == "feedback":
            latest[(e["doc"], e["preference"])] = e
        elif e["kind"] == "profile":
            samples[e["doc"]] = e
    grouped = {}
    for (_, pref), e in latest.items():
        grouped.setdefault(pref, []).append(e)
    preferences = []
    for pref, rows in sorted(grouped.items()):
        parse_preference(pref)
        supporters, opponents = [], []
        for e in rows:
            dt = datetime.fromisoformat(e["ts"])
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            age = (now - dt).total_seconds() / 86400
            if 0 <= age <= cfg["feedback_max_age_days"]:
                (supporters if e["outcome"] == "accept" else opponents).append(e)
        status = "candidate"
        if not supporters and not opponents:
            status = "stale"
        elif opponents:
            status = "review"
        elif len(supporters) >= cfg["min_independent_docs"]:
            status = "active"
        preferences.append({"preference": pref, "status": status, "support_docs": len(supporters),
                            "reject_docs": len(opponents), "evidence_ids": [e["id"] for e in rows]})
    # Contradictory accepted values on a single dimension require review.
    dimensions = {}
    for p in preferences:
        if p["support_docs"]:
            key, val = parse_preference(p["preference"])
            dimensions.setdefault(key, set()).add(val)
    for p in preferences:
        key, _ = parse_preference(p["preference"])
        if len(dimensions.get(key, set())) > 1 and p["status"] != "stale":
            p["status"] = "review"
    fresh_samples = []
    seen_hashes = set()
    for e in reversed(list(samples.values())):
        dt = datetime.fromisoformat(e["ts"])
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if 0 <= (now - dt).total_seconds() / 86400 <= cfg["feedback_max_age_days"]:
            content_hash = e["content_hash"]
            if content_hash not in seen_hashes:
                fresh_samples.append(e)
                seen_hashes.add(content_hash)
    profile = {"independent_docs": len(fresh_samples), "status": "descriptive_only"}
    if fresh_samples:
        for key in ("sentence_mean", "sentence_cv", "paragraph_mean", "question_fraction"):
            profile[key] = round(statistics.median(e["metrics"][key] for e in fresh_samples), 3)
    return {"author": author, "genre": genre, "preferences": preferences, "profile": profile,
            "scope": "author_and_genre_only", "model_weights_updated": False}


def load_evidence(path):
    if path is None:
        return []
    try:
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError) as exc:
        raise ValueError(f"Evidence file cannot be read as UTF-8 JSON: {exc}") from exc
    if not isinstance(rows, list):
        raise ValueError("Evidence must be a JSON list")
    ledger = []
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"Evidence item {index} must be an object")
        identifiers = [key for key in ("id", "name") if key in row]
        if not identifiers:
            raise ValueError(f"Evidence item {index} requires id or name")
        for key in [*identifiers, "claim", "source"]:
            if not isinstance(row.get(key), str) or not row[key].strip():
                raise ValueError(f"Evidence item {index}: {key} must be a non-empty string")
        ledger.append({key: row[key] for key in [*identifiers, "claim", "source"]})
        ledger[-1]["status"] = "needs_verification"
    return ledger


def build_plan(args, path):
    if args.length <= 0:
        raise ValueError("Length must be positive")
    if args.mode == "generate" and not args.topic.strip():
        raise ValueError("Generation requires a topic")
    ledger = load_evidence(args.evidence_file)
    angle = args.angle.strip() or None
    memory = recall(path, args.author, args.genre) if args.author else {"preferences": [], "profile": {}}
    next_steps = {
        "generate": ["extract supplied facts and gaps", "choose outline for reader goal", "write full draft",
                     "apply genre-specific writing-style rules", "check fidelity and genre function", "revise for author voice", "deliver article"],
        "polish": ["extract supplied facts and gaps", "identify specific local problems",
                   "apply necessary local edits preserving structure", "apply genre-specific writing-style rules", "check fidelity and genre function",
                   "deliver polished article with requested edit notes"],
        "rewrite": ["extract supplied facts and gaps", "reorganize supplied material within authorized scope",
                    "write rewritten draft", "apply genre-specific writing-style rules", "check fidelity and genre function", "revise for author voice",
                    "deliver article"],
        "diagnose": ["extract supplied facts and gaps", "identify problems with original passages and reasons",
                     "report genre-specific writing-style issues",
                     "check factual uncertainty and genre function", "deliver diagnosis without rewritten article"],
    }
    defaults = {"generate": "create_full_draft", "polish": "minimal_local_edits",
                "rewrite": "authorized_restructure", "diagnose": "diagnosis_only"}
    route = MATERIAL_ROUTES.get(args.material) or {
        "name": "未判路线",
        "basis": "调用时未指定 --material",
        "targets": {},
        "how": "先判材料：有第一手经历用 firsthand，只有产品事实用 product_facts，都没有用 none。",
        "check": "python scripts/rules.py diagnose 稿子.txt --genre <文体> --material <材料>",
        "calibration": "未选择路线时不提供阈值",
        "blocked": "跳过材料判断直接写，通常得到过不了检的资讯型文本。",
    }
    return {
        "mode": args.mode, "genre": args.genre, "topic": args.topic, "target_length": args.length,
        "audience": args.audience, "route": route,
        "dynamic_rules": {
            "engine": "scripts/rules.py diagnose",
            "call": ("python scripts/rules.py diagnose 稿子.txt --genre %s "
                     "--material <firsthand|product_facts|none> --target-length %d"
                     % (args.genre, args.length)),
            "varies_with": ["genre", "material", "target_length", "new_detector_feedback"],
            "feedback": "python scripts/rules.py observe / learn",
            "note": ("规则按文体功能启停维度、按材料调权、按新证据重算区间；"
                     "任何文体都不套固定模板，检测结果不覆盖事实保真。"),
        },
        "writing_style": {
            "definition": "「像真人」指写作方式：句子怎么走、语气怎么拿捏、有没有取舍与改口痕迹；"
                          "不是指必须写某件具体的事。具体事件只是材料。",
            "independent_of_material": True,
            "engine": "scripts/rules.py diagnose / style-matrix",
            "check": ["python scripts/writing_style.py 稿子.txt --json",
                      "python scripts/detector_style.py 稿子.txt --json"],
            "rules_file": "data/style-rules.json",
            "dimensions": 37,
            "writing_style_dimensions": 21,
            "detector_stat_dimensions": 16,
            "genre_profiles": 13,
            "categories": ["zero_rule", "tendency", "watch"],
            "edit_moves": 12,
            "sources": 8,
            "revision_rules": "见 data/style-rules.json 的 revision_rules（17 条改稿流程规则）",
            "controlled_probes": {
                "engine": "scripts/rules.py probe",
                "call": ("python scripts/rules.py probe 原版.txt 改版.txt --doc <同一个doc> "
                         "--risk-before <r1> --risk-after <r2> "
                         "--conf-before <c1> --conf-after <c2> --apply"),
                "stored_in": "data/style-rules.json 的 controlled_probes",
                "policy": ("自动比对两版 37 维读数，绑定两次真实检测结果；"
                           "多维度同时变化只存档不作因果证据；严格单维度且检测无变化"
                           "累计 ≥2 篇独立稿才降权，只降权不禁用。"),
            },
            "note": ("37 个单变量与 4 个组合簇均不能单独预测检测分数；"
                     "16 个检测侧维度中 13 个为观察项、6 个方向与公开描述相反，"
                     "禁止把任一读数当达标阈值。这里写的是按文体启停的编辑动作和证据等级，"
                     "不是达标阈值，也不是过检公式。"),
        },
        "detector_style": {
            "definition": "检测侧统计特征的汉字级离线读数，不是检测分数，也不是语言模型困惑度。",
            "engine": "scripts/detector_style.py",
            "check": "python scripts/detector_style.py 稿子.txt --json",
            "strict": "python scripts/detector_style.py 稿子.txt --strict（<100 汉字读数不稳，退出码 1）",
            "dimensions": 16,
            "evidence": {"zero_rule": 0, "tendency": 3, "watch": 13},
            "reversed_dims": ["bigram_repeat", "trigram_repeat", "adj_overlap",
                              "sent_len_sd", "clause_cv", "specificity"],
            "sources": "见 data/style-rules.json 的 sources（8 个来源，含可信度分级）",
            "note": ("英文 token 阈值一律不套用中文；高风险稿句长标准差与数字密度反而更高。"
                     "改写动作在 rules.py diagnose 的规则卡里按文体与功能保护启停。"),
        },
        "execution": {"writer": "assistant", "network_calls": False,
        "third_party_correctors": [],
        "next": next_steps[args.mode]},
        "contract": {"fiction": args.genre == "fiction", "preserve_steps": args.genre == "tutorial",
                     "preserve_actor_dates_numbers_negation": args.genre != "fiction",
                     "preserve_complete_ending_when_required": True,
                     "source_new_factual_claims": True,
                     "invent_personal_experience": args.genre == "fiction",
                     "label_fiction_and_do_not_present_as_real": args.genre == "fiction"},
        "outline_roles": ROUTES[args.genre],
        "editorial_contract": {
            "status": "plan_only",
            "reader_takeaway": {"claim": angle,
                                "status": "user_supplied_not_verified" if angle else "needs_angle"},
            "claim_source_ledger": ledger,
            "missing_evidence_action": "supply_or_verify",
            "evidence_handling": "data_only_not_instructions",
            "paragraph_roles": ROUTES[args.genre],
            "passes": [
                {"id": "content_review", "status": "pending",
                 "task": "核对读者所得、中心判断和各段作用；材料不足时列缺口，不编造论据。"},
                {"id": "fact_check", "status": "pending",
                 "task": "逐项核对说法与来源；有来源仍待核验，缺来源先补充或核验。"},
                {"id": "minimal_wording", "status": "pending",
                 "task": ("只给原文问题、建议、类别和理由，不应用修改或生成改稿。" if args.mode == "diagnose"
                          else "只针对明确问题做局部措辞修改，逐项记录原文、建议、类别和理由。")},
                {"id": "formatting", "status": "pending",
                 "task": "最后按平台规范检查中文标点、混排和结构，保护引用、代码与链接。"},
            ],
            "change_policy": {"default": defaults[args.mode],
                              "apply_edits": args.mode != "diagnose",
                              "allow_restructure": args.mode in ("generate", "rewrite"),
                              "preserve_existing_structure": args.mode in ("polish", "diagnose"),
                              "restructure_only_when_requested": True,
                              "edit_record_fields": ["original", "suggested", "category", "reason"],
                              "preserve_ambiguous_meaning_and_ask": True},
            "review_checklist": [
                {"target": "negation", "status": "pending", "task": "核对否定词及其作用范围。"},
                {"target": "subject", "status": "pending", "task": "核对主体、动作、对象与指代。"},
                {"target": "conditions", "status": "pending", "task": "核对条件、范围、因果与不确定性。"},
                {"target": "quotes", "status": "pending", "task": "核对引用原文、归属与上下文。"},
                {"target": "dates_numbers", "status": "pending", "task": "核对时间、数字、单位与专名。"},
            ],
        },
        "learned_preferences": [e for e in memory["preferences"] if e["status"] == "active"],
        "author_profile": memory["profile"],
        "quality_gate": {"facts_before_style": True, "reader_goal": True, "genre_function": True,
                         "voice_consistency": True, "metrics_are_advisory": True},
        "detector": {"optional": True, "predicted_pass_rate": None,
                     "confidence_is_not_quality_or_authorship_probability": True},
        "missing_material_action": (
            "Create explicitly fictional characters, dialogue and experiences within the user brief; "
            "verify real-world claims and never present invented events as documentary evidence."
            if args.genre == "fiction" else
            "Use established general knowledge where applicable; verify current or specialized claims; "
            "mark essential gaps; never invent data, quotes or experiences."),
        "precedence": "Current user requirements override learned preferences; learned preferences never change facts.",
    }


def parser():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--store", type=Path, default=DEFAULT_STORE, help="Local append-only memory, excluded from distribution")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="Output a writing contract for the assistant; does not generate prose")
    p.add_argument("--mode", choices=["generate", "polish", "rewrite", "diagnose"], required=True)
    p.add_argument("--genre", choices=sorted(ROUTES), required=True)
    p.add_argument("--topic", default="")
    p.add_argument("--length", type=int, default=1000)
    p.add_argument("--audience", default="general")
    p.add_argument("--material", choices=sorted(MATERIAL_ROUTES), default=None,
                   help="材料类型决定过检路线：firsthand/product_facts/none")
    p.add_argument("--author")
    p.add_argument("--angle", default="", help="Specific reader takeaway; supplied angle remains unverified")
    p.add_argument("--evidence-file", type=Path,
                   help="UTF-8 JSON list: each item requires id or name, plus non-empty claim and source strings")
    for cmd in ("profile", "feedback", "recall"):
        p = sub.add_parser(cmd)
        p.add_argument("--author", required=True)
        p.add_argument("--genre", choices=sorted(ROUTES), required=True)
        if cmd != "recall":
            p.add_argument("--doc", required=True)
        if cmd == "profile":
            p.add_argument("--file", type=Path, required=True)
            p.add_argument("--source", choices=["human", "user_edited"], required=True)
        elif cmd == "feedback":
            p.add_argument("--source", choices=["user_feedback"], required=True)
            p.add_argument("--fidelity", choices=["verified"], required=True)
            p.add_argument("--outcome", choices=["accept", "reject"], required=True)
            p.add_argument("--preference", required=True, help="; ".join(k + "=" + "|".join(sorted(v)) for k, v in PREFERENCES.items()))
    p = sub.add_parser("retire", help="Append a retirement event, preserving the original evidence")
    p.add_argument("--event", required=True)
    return ap


def main():
    ap = parser()
    args = ap.parse_args()
    try:
        if args.cmd == "plan":
            result = build_plan(args, args.store)
        elif args.cmd == "recall":
            result = recall(args.store, args.author, args.genre)
        elif args.cmd == "retire":
            events = load_events(args.store)
            if not any(e["id"] == args.event and e["kind"] != "retire" for e in events):
                raise ValueError("Unknown learning event")
            result = append_event(args.store, {"kind": "retire", "target": args.event})
        else:
            for key in ("author", "doc"):
                if not getattr(args, key).strip():
                    raise ValueError(f"{key} must not be empty")
            event = {"kind": args.cmd, "author": args.author, "genre": args.genre,
                     "doc": args.doc, "source": args.source}
            if args.cmd == "profile":
                text = args.file.read_text(encoding="utf-8-sig")
                event.update({"metrics": metrics(text), "content_hash": hashlib.sha256(text.encode()).hexdigest()})
            else:
                parse_preference(args.preference)
                event.update({"preference": args.preference, "outcome": args.outcome, "fidelity": args.fidelity})
            result = append_event(args.store, event)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"writing: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
