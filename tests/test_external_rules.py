# -*- coding: utf-8 -*-
"""2026-11-25 外部研究规则回归。"""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import quality_gate  # noqa: E402


class ExternalResearchTest(unittest.TestCase):
    def test_research_ledger_loads(self):
        p = ROOT / "data" / "external-research.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(d["schema"], "de-ai-polish-external-research/1.0")
        self.assertGreaterEqual(len(d["sources"]), 12)
        self.assertGreaterEqual(len(d["new_rules"]), 10)
        joined = " ".join(x["claim"] for x in d["rejected_or_downgraded"])
        self.assertIn("第一人称", joined)
        self.assertIn("故意写错别字", joined)

    def test_new_checklist_items_present(self):
        ids = {i["id"] for i in quality_gate.CHECKLIST}
        for name in ("orphan_open", "empty_leadin", "personified_metaphor", "process_leak"):
            self.assertIn(name, ids)

    def test_process_leak_is_hard(self):
        r = quality_gate.analyse("正文写完了。\n\n## Plan\n再补一段。")
        hits = {h["id"]: h for h in r["checklist"]}
        self.assertIn("process_leak", hits)
        self.assertEqual(hits["process_leak"]["strength"], "hard")

    def test_orphan_open_uses_multiline(self):
        text = (
            "第一段讲一个具体动作。\n\n"
            "值得注意的是，这件事和费用有关。\n\n"
            "更重要的是，时间也不对。\n"
        )
        r = quality_gate.analyse(text, "narrative")
        self.assertIn("orphan_open", {h["id"] for h in r["checklist"]})

    def test_empty_leadin_and_personified_metaphor(self):
        text = "这里有两点需要说明：一是价格，二是时间。它像一位可靠的管家那样处理表格。"
        r = quality_gate.analyse(text, "opinion")
        ids = {h["id"] for h in r["checklist"]}
        self.assertIn("empty_leadin", ids)
        self.assertIn("personified_metaphor", ids)

    def test_degree_adverb_downgraded(self):
        d = json.loads((ROOT / "data" / "style-rules.json").read_text(encoding="utf-8"))
        self.assertEqual(d["version"], "4.14.0")
        self.assertEqual(d["dimensions"]["degree_adv"]["evidence_class"], "watch")
        self.assertGreaterEqual(len(d["revision_rules"]), 52)

    def test_cross_validation_verdicts(self):
        e = json.loads((ROOT / "data" / "external-research.json").read_text(encoding="utf-8"))
        ids = {r.get("id") for r in e["new_rules"]}
        for expected in ("XR14", "XR15", "XR16", "XR17", "XR18", "XR19",
                         "XR20", "XR21", "XR22", "XR23", "XR24", "XR25",
                         "XR26", "XR27", "XR28", "XR29", "XR30",
                         "XR31", "XR32", "XR33", "XR34"):
            self.assertIn(expected, ids)
        claims = " ".join(r["claim"] for r in e["rejected_or_downgraded"])
        self.assertIn("第一人称", claims)
        self.assertIn("检测分数", claims)
        self.assertIn("任何结构改写", claims)
        self.assertIn("数值区间能跨模型预测", claims)
        self.assertIn("固定证据合同能降检测风险", claims)
        self.assertIn("零度白描", claims)
        self.assertIn("human_standard_20261125", e)
        self.assertEqual(e["version"], "2.5.0")
        self.assertIn("108a29f0", e["human_standard_20261125"]["case"]["sha256"])
        self.assertIn("cross_validation_20261125", e["validation"])
        self.assertIn("cross_model_20261125", e)
        self.assertIn("multi_candidate_20261125", e)
        self.assertIn("evidence_contract_20261125", e)
        self.assertIn("candidate_independence_20261125", e)
        self.assertIn("best_of_eight_20261125", e)
        self.assertIn("local_prefilter_20261125", e)

        w = json.loads((ROOT / "data" / "writing-policy.json").read_text(encoding="utf-8"))
        self.assertEqual(w["version"], "4.7.0")
        self.assertIn("human_standard", w)
        self.assertIn("信息链", w["human_standard"]["principle"])
        self.assertIn("gate", w["cross_validation"])
        self.assertIn("diagnostic_exception", w["cross_model"])
        self.assertIn("multi_candidate", w)
        self.assertIn("independence", w["multi_candidate"])
        self.assertIn("escalation", w["multi_candidate"])
        self.assertIn("local_prefilter", w["multi_candidate"])
        self.assertEqual(w["multi_candidate"]["api_budget"]["minimum"], 2)

    def test_structure_signal_is_prompt_not_gate(self):
        # 结构信号漏判 2/5，只能是审查提示，不能升级成硬规则
        d = json.loads((ROOT / "data" / "style-rules.json").read_text(encoding="utf-8"))
        joined = " ".join(d["revision_rules"])
        self.assertIn("只作审查提示", joined)
        self.assertIn("不能做硬门禁", joined)
        self.assertTrue(any("漏判" in x for x in d["revision_rules"]))

    def test_cross_model_stability_is_boundary_not_promise(self):
        d = json.loads((ROOT / "data" / "style-rules.json").read_text(encoding="utf-8"))
        joined = " ".join(d["revision_rules"])
        self.assertIn("多模型", joined)
        self.assertIn("数值区间只作生成合同", joined)
        self.assertIn("不承诺", joined)

        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("跨模型稳定性受控实验", skill)
        self.assertIn("diagnostic", skill)

    def test_multi_candidate_is_executable_method(self):
        d = json.loads((ROOT / "data" / "style-rules.json").read_text(encoding="utf-8"))
        joined = " ".join(d["revision_rules"])
        self.assertIn("检测选版优先于单稿反复改字", joined)
        self.assertIn("共享证据合同只收敛输入差异", joined)
        self.assertIn("sha256", joined)

        w = json.loads((ROOT / "data" / "writing-policy.json").read_text(encoding="utf-8"))
        self.assertIn("screen.py", w["multi_candidate"]["selection"])
        self.assertIn("selection.json", w["multi_candidate"]["record"])

    def test_independent_candidates_not_reskins(self):
        d = json.loads((ROOT / "data" / "style-rules.json").read_text(encoding="utf-8"))
        joined = " ".join(d["revision_rules"])
        self.assertIn("候选数 N 只算独立候选", joined)
        self.assertTrue("结构方向" in joined or "different" in joined.lower())

        w = json.loads((ROOT / "data" / "writing-policy.json").read_text(encoding="utf-8"))
        self.assertIn("candidates.py", w["multi_candidate"]["independence"])
        self.assertIn("8", w["multi_candidate"]["escalation"])

    def test_local_prefilter_is_triage_not_detector(self):
        d = json.loads((ROOT / "data" / "style-rules.json").read_text(encoding="utf-8"))
        joined = " ".join(d["revision_rules"])
        self.assertIn("API 额度有限时先用 local_score.py 排序候选", joined)
        self.assertIn("最低 API 预算为 2", joined)

        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("--local-only", skill)
        self.assertIn("--budget 2", skill)


if __name__ == "__main__":
    unittest.main(verbosity=2)
