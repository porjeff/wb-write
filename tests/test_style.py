# -*- coding: utf-8 -*-
"""写作方式规则回归：像真人写作 = 写作方式，与写什么事无关。"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import rules  # noqa: E402
import writing_style  # noqa: E402
import detector_style  # noqa: E402


def _load_style():
    with open(os.path.join(ROOT, "data", "style-rules.json"), encoding="utf-8") as f:
        return json.load(f)

NARRATIVE = """那天下午我推车过去，闸有点松。
老陈蹲在地上捆一摞旧内胎，捆得很慢。
他说哦。
我没接话，把车靠在墙上。
徒弟低头把内胎扒出来，没吭声。
后来就没了。
"""

TEMPLATED = """首先，该方案能够有效提升整体效率。
其次，通过优化资源配置的方式，为后续工作提供支撑。
不仅显著降低了成本，而且大幅改善了体验。
总之，由此可见该方法是十分值得推广的。
"""


class StyleProfileTests(unittest.TestCase):
    def test_profile_has_all_declared_metrics(self):
        p = writing_style.style_profile(NARRATIVE)
        for key in writing_style.STYLE_METRICS:
            self.assertIn(key, p, key)
        self.assertGreater(p["汉字数"], 0)
        self.assertGreater(p["句数"], 0)

    def test_empty_text_does_not_crash(self):
        p = writing_style.style_profile("")
        self.assertEqual(p["汉字数"], 0)
        self.assertEqual(p["sent_len_cv"], 0.0)

    def test_templated_text_has_more_polish_markers(self):
        a = writing_style.style_profile(NARRATIVE)
        b = writing_style.style_profile(TEMPLATED)
        self.assertGreater(b["boilerplate"], a["boilerplate"])
        self.assertGreater(b["parallel"], a["parallel"])
        self.assertGreater(b["degree_adv"], a["degree_adv"])
        self.assertGreater(b["para_open_template"], a["para_open_template"])

    def test_rule_library_covers_every_metric_with_same_direction(self):
        sr = _load_style()
        self.assertEqual(set(writing_style.ALL_METRICS),
                         set(sr["dimensions"]))
        for key, (_label, direction, _note) in writing_style.ALL_METRICS.items():
            self.assertEqual(sr["dimensions"][key]["direction"], direction, key)
        self.assertEqual(len(writing_style.STYLE_METRICS), 21)
        self.assertEqual(len(detector_style.DETECTOR_METRICS), 16)
        self.assertEqual(len(writing_style.ALL_METRICS), 37)

    def test_evidence_classes_are_complete_and_actions_match(self):
        sr = _load_style()
        counts = {"zero_rule": 0, "tendency": 0, "watch": 0}
        for key, meta in sr["dimensions"].items():
            self.assertIn(meta["evidence_class"], counts, key)
            counts[meta["evidence_class"]] += 1
            if meta["evidence_class"] in ("zero_rule", "tendency"):
                self.assertTrue(meta["edit_action"], key)
            else:
                self.assertEqual(meta["edit_action"], "", key)
            self.assertTrue(meta["low_range"] and meta["high_range"], key)
        self.assertEqual(counts["zero_rule"], 3)   # 程度副词 2026-11-25 降为观察项
        self.assertEqual(counts["tendency"], 10)   # 写作方式 7 + 检测侧 3
        self.assertEqual(counts["watch"], 24)      # 写作方式 11 + 检测侧 13
        self.assertEqual(len(sr["genre_disabled"]), 13)
        self.assertGreaterEqual(len(sr["revision_rules"]), 17)
        self.assertEqual(len(sr["edit_moves"]), 12)
        self.assertEqual(len(sr["clusters"]), 4)
        self.assertEqual(len(sr["sources"]), 12)


class StyleRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = rules.load_rules()
        cls.style = rules.load_style_rules()
        cls.prof = rules.profile(NARRATIVE)

    def test_style_actions_do_not_depend_on_material(self):
        a = rules.effective_rules(self.rules, "narrative", "firsthand", self.prof,
                                  style_rules=self.style)["style_actions"]
        b = rules.effective_rules(self.rules, "narrative", "product_facts", self.prof,
                                  style_rules=self.style)["style_actions"]
        c = rules.effective_rules(self.rules, "narrative", "none", self.prof,
                                  style_rules=self.style)["style_actions"]
        self.assertEqual(a, b)
        self.assertEqual(a, c)
        self.assertIn("句子怎么走", a["definition"])

    def test_no_route_still_delivers_writing_style_rules(self):
        card = rules.effective_rules(self.rules, "explainer", "none", self.prof,
                                     style_rules=self.style)
        self.assertEqual(card["status"], "no_route")
        self.assertIsNotNone(card["style_actions"])
        self.assertIn("写作方式规则仍按文体生效", card["reason"])

    def test_genre_switches_style_rules(self):
        nar = rules.effective_rules(self.rules, "narrative", "firsthand", self.prof,
                                    style_rules=self.style)["style_actions"]
        tut = rules.effective_rules(self.rules, "tutorial", "firsthand", self.prof,
                                    style_rules=self.style)["style_actions"]
        rep = rules.effective_rules(self.rules, "report", "firsthand", self.prof,
                                    style_rules=self.style)["style_actions"]
        self.assertNotEqual(nar["disabled"], tut["disabled"])
        self.assertGreater(len(rep["disabled"]), len(nar["disabled"]))
        self.assertTrue(all(r["reason"] for r in tut["disabled"]))
        # 教程的步骤编号与顺序词是功能，不能被当成禁止项
        tut_off = {r["dim"] for r in tut["disabled"]}
        self.assertIn("listing_marker", tut_off)
        self.assertIn("para_open_template", tut_off)

    def test_every_genre_has_usable_style_rules(self):
        for genre in self.rules["genre_profiles"]:
            sa = rules.effective_rules(self.rules, genre, "firsthand", self.prof,
                                       style_rules=self.style)["style_actions"]
            zero = [r for r in sa["groups"]["zero_rule"] if r["edit_action"]]
            self.assertGreaterEqual(len(zero), 1, genre)  # 程度副词降级后不再强求 2 个禁止项
            self.assertTrue(all(r["current"] is not None for r in zero), genre)

    def test_style_matrix_matches_effective_rules(self):
        m = rules.style_matrix(self.style, self.rules)
        self.assertEqual(set(m), set(self.rules["genre_profiles"]))
        for genre, rows in m.items():
            sa = rules.effective_rules(self.rules, genre, "firsthand", self.prof,
                                       style_rules=self.style)["style_actions"]
            enabled = {k for k, r in rows.items() if r["enabled"]}
            active = {r["dim"] for grp in sa["groups"].values() for r in grp}
            self.assertEqual(enabled, active, genre)

    def test_custom_genre_needs_confirmation(self):
        sa = rules.effective_rules(self.rules, "custom", "firsthand", self.prof,
                                   style_rules=self.style)["style_actions"]
        self.assertTrue(sa["needs_confirmation"])


class StyleLearningTests(unittest.TestCase):
    def test_zero_rule_downgrades_when_low_risk_sample_has_nonzero(self):
        sr = _load_style()
        rows = [{"doc": "d%d" % i, "risk": 0.1,
                 "metrics": {"boilerplate": 0.0, "parallel": 0.0}}
                for i in range(3)]
        rows[1]["metrics"]["boilerplate"] = 2.0
        review = rules.review_zero_rules(sr, rows, 0.5, 3)
        self.assertEqual(review["checked"], 3)
        self.assertEqual([c["dim"] for c in review["changes"]], ["boilerplate"])
        self.assertEqual(review["changes"][0]["to"], "watch")

    def test_review_skips_when_too_few_independent_low_risk_docs(self):
        sr = rules.load_style_rules()
        rows = [{"doc": "d1", "risk": 0.1, "metrics": {"boilerplate": 5.0}}]
        review = rules.review_zero_rules(sr, rows, 0.5, 3)
        self.assertTrue(review["skipped"])
        self.assertEqual(review["changes"], [])

    def test_learn_without_style_path_never_writes_style_library(self):
        with tempfile.TemporaryDirectory() as td:
            obs, rj = rules.OBS_PATH, rules.RULES_PATH
            rules.OBS_PATH = os.path.join(td, "obs.jsonl")
            rules.RULES_PATH = os.path.join(td, "rules.json")
            try:
                cfg = json.loads(json.dumps(rules.load_rules(
                    os.path.join(ROOT, "data", "detector-rules.json"))))
                with open(rules.OBS_PATH, "w", encoding="utf-8") as f:
                    for i in range(3):
                        f.write(json.dumps({
                            "doc": "d%d" % i, "genre": "narrative", "risk": 0.1,
                            "metrics": {"boilerplate": 2.0, "telling": 1.0}},
                            ensure_ascii=False) + "\n")
                style_file = os.path.join(ROOT, "data", "style-rules.json")
                with open(style_file, "rb") as f:
                    before = f.read()
                result = rules.learn(cfg, apply_changes=True,
                                     style_rules=rules.load_style_rules())
                self.assertEqual(len(result["style_review"]["changes"]), 1)
                with open(style_file, "rb") as f:
                    self.assertEqual(f.read(), before)
            finally:
                rules.OBS_PATH, rules.RULES_PATH = obs, rj


class ContractTests(unittest.TestCase):
    def _contract(self, *plan_args):
        import writing
        with tempfile.TemporaryDirectory() as td:
            store = os.path.join(td, "memory.jsonl")
            args = writing.parser().parse_args(
                ["--store", store, "plan", *plan_args])
            return writing.build_plan(args, args.store)

    def test_contract_carries_writing_style_and_step(self):
        contract = self._contract(
            "--mode", "generate", "--genre", "tutorial",
            "--topic", "测试", "--material", "product_facts")
        ws = contract["writing_style"]
        self.assertTrue(ws["independent_of_material"])
        self.assertEqual(ws["dimensions"], 37)
        self.assertEqual(ws["writing_style_dimensions"], 21)
        self.assertEqual(ws["detector_stat_dimensions"], 16)
        self.assertEqual(ws["edit_moves"], 12)
        self.assertEqual(ws["genre_profiles"], 13)
        ds = contract["detector_style"]
        self.assertEqual(ds["dimensions"], 16)
        self.assertEqual(ds["evidence"], {"zero_rule": 0, "tendency": 3, "watch": 13})
        self.assertEqual(len(ds["reversed_dims"]), 6)
        self.assertIn("apply genre-specific writing-style rules",
                      contract["execution"]["next"])
        self.assertIn("deliver article", contract["execution"]["next"])

    def test_diagnose_mode_reports_style_without_rewriting(self):
        contract = self._contract(
            "--mode", "diagnose", "--genre", "report",
            "--topic", "测试", "--material", "none")
        self.assertIn("report genre-specific writing-style issues",
                      contract["execution"]["next"])
        self.assertEqual(contract["execution"]["next"][-1],
                         "deliver diagnosis without rewritten article")


class DetectorStyleTests(unittest.TestCase):
    """检测侧统计特征：只作读数，不作达标阈值；改写动作按文体启停。"""

    REVERSED = ("bigram_repeat", "trigram_repeat", "adj_overlap",
                "sent_len_sd", "clause_cv", "specificity")

    def test_profile_includes_all_detector_metrics(self):
        p = writing_style.style_profile(NARRATIVE)
        for key in detector_style.DETECTOR_METRICS:
            self.assertIn(key, p, key)

    def test_empty_text_and_short_text_are_marked_insufficient(self):
        empty = detector_style.detector_profile("")
        self.assertFalse(empty["sufficient"])
        self.assertEqual(empty["char_entropy"], 0.0)
        for key in detector_style.DETECTOR_METRICS:
            self.assertIn(key, empty, key)
        short = detector_style.detector_profile("今天下雨了，我没带伞。")
        self.assertFalse(short["sufficient"])

    def test_long_text_sufficient_and_ngram_rate_ordering(self):
        p = detector_style.detector_profile(NARRATIVE * 8)
        self.assertTrue(p["sufficient"])
        self.assertGreaterEqual(p["bigram_repeat"], p["trigram_repeat"])
        self.assertGreater(p["char_entropy"], 0)

    def test_detector_dims_are_never_zero_rules(self):
        sr = _load_style()
        n = 0
        for key, meta in sr["dimensions"].items():
            if meta.get("signal") != "detector_stat":
                continue
            n += 1
            self.assertNotEqual(meta["evidence_class"], "zero_rule", key)
            self.assertTrue(meta["low_range"] and meta["high_range"], key)
            self.assertTrue(meta["source"], key)
        self.assertEqual(n, 16)

    def test_reversed_dims_are_watch_only_with_no_edit_action(self):
        sr = _load_style()
        for key in self.REVERSED:
            meta = sr["dimensions"][key]
            self.assertEqual(meta["evidence_class"], "watch", key)
            self.assertEqual(meta["edit_action"], "", key)

    def test_edit_moves_switch_by_genre_and_custom_is_read_only(self):
        sr = _load_style()
        cfg = rules.load_rules()
        prof = rules.profile(NARRATIVE)
        def moves(genre):
            protect = set(cfg["genre_profiles"][genre]["protect"])
            return rules.build_style_actions(sr, genre, prof, protect)["edit_moves"]
        nar, rep, cus = moves("narrative"), moves("report"), moves("custom")
        self.assertGreater(len(nar["applicable"]), len(rep["applicable"]))
        self.assertEqual(len(nar["applicable"]) + len(nar["disabled"]), 12)
        self.assertEqual(len(cus["applicable"]), 0)
        for m in nar["applicable"]:
            self.assertTrue(m["action"] and m["source"] and m["limit"], m["id"])

    def test_sources_carry_trust_and_url(self):
        sr = _load_style()
        for s in sr["sources"]:
            self.assertTrue(s["url"].startswith("http"), s["name"])
            self.assertTrue(s["trust"], s["name"])

    def test_diagnose_card_reports_edit_moves(self):
        card = rules.effective_rules(rules.load_rules(), "narrative",
                                     "firsthand", rules.profile(NARRATIVE),
                                     style_rules=_load_style())
        sa = card["style_actions"]
        self.assertIn("edit_moves", sa)
        self.assertTrue(sa["edit_moves"]["applicable"])
        det = [r for r in sa["groups"]["watch"]
               if r.get("signal") == "detector_stat"]
        self.assertGreater(len(det), 0)
        self.assertIn("sources", sa)


if __name__ == "__main__":
    unittest.main(verbosity=2)
