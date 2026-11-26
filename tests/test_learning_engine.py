# -*- coding: utf-8 -*-
"""离线回归：所有写入都在临时目录，检测与密钥读取均替换为测试边界。"""
import argparse
from contextlib import ExitStack, redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import kb
import lab


class LearningEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name)
        self.cfg = {"engine": "zhuque", "engine_label": "test-v1", "pass_risk": 0.2,
                    "genres": ["narrative", "explainer"], "half_life_days": 90,
                    "min_n_eff_for_A": 0.75, "min_n_strong": 3, "cache_ttl_seconds": 60}
        self.write("config.json", self.cfg)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        for obj, name, value in (
            (kb, "CONFIG", str(self.data / "config.json")),
            (kb, "CASES", str(self.data / "cases.jsonl")),
            (lab, "DATA_DIR", str(self.data)),
            (lab, "CASES_PATH", str(self.data / "cases.jsonl")),
            (lab, "CACHE_PATH", str(self.data / "cache.json")),
            (lab, "PROBES_PATH", str(self.data / "probes.json")),
            (lab, "STRATEGIES_PATH", str(self.data / "strategies.json")),
        ):
            self.stack.enter_context(patch.object(obj, name, value))
        self.stack.enter_context(patch.object(lab.Z, "load_key", return_value=("test-key", "测试桩")))
        self.remote = self.stack.enter_context(patch.object(lab.Z, "detect", side_effect=AssertionError("禁止联网")))

    def write(self, name, value):
        (self.data / name).write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def read(self, name):
        return json.loads((self.data / name).read_text(encoding="utf-8"))

    def stored_cases(self):
        path = self.data / "cases.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def args(self, **overrides):
        values = dict(doc="article-1", genre="narrative", kind="longform", chars=200,
                      operator="edit", method="iteration", ts=None, risk=0.1, conf=0.3,
                      human=None, before_risk=0.9, before_conf=0.5, accepted=False, note="")
        values.update(overrides)
        return argparse.Namespace(**values)

    def record(self, doc="article-1", risk=0.1, **extra):
        return dict(doc=doc, genre="narrative", after={"risk": risk, "conf": 0.3}, **extra)

    def test_snapshot_check_uses_render_time_after_clock_advances(self):
        kb.append_case(self.record(ts="2026-01-01T12:00:00"))
        matrix = self.data / "matrix.md"
        rendered_at = datetime(2026, 1, 2, 12, 0, 30)
        body = kb.render_auto(self.cfg, kb.load_cases(self.cfg), rendered_at)
        matrix.write_text(kb.MARK_BEGIN + "\n" + body + "\n" + kb.MARK_END, encoding="utf-8")
        with patch.object(kb, "MATRIX", str(matrix)), patch.object(kb, "REFS", str(self.data)), \
                patch.object(kb, "datetime", wraps=datetime) as clock, redirect_stdout(io.StringIO()):
            clock.now.return_value = rendered_at + timedelta(days=30)
            self.assertEqual(kb.cmd_check(argparse.Namespace()), 0)

    def test_snapshot_check_still_detects_new_records(self):
        kb.append_case(self.record(ts="2026-01-01T12:00:00"))
        matrix = self.data / "matrix.md"
        body = kb.render_auto(self.cfg, kb.load_cases(self.cfg), datetime(2026, 1, 2, 12, 0, 30))
        matrix.write_text(kb.MARK_BEGIN + "\n" + body + "\n" + kb.MARK_END, encoding="utf-8")
        kb.append_case(self.record(doc="new-article", ts="2026-01-01T12:00:00"))
        with patch.object(kb, "MATRIX", str(matrix)), patch.object(kb, "REFS", str(self.data)), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(kb.cmd_check(argparse.Namespace()), 1)

    def test_cli_derives_accepted_without_flag(self):
        kb.cmd_record(self.args())
        self.assertTrue(self.stored_cases()[0]["accepted"])
        self.assertAlmostEqual(self.stored_cases()[0]["gain"], 0.8)

    def test_cli_cannot_force_acceptance_above_threshold(self):
        kb.cmd_record(self.args(risk=0.9, accepted=True))
        self.assertFalse(self.stored_cases()[0]["accepted"])

    def test_cli_requires_document_and_genre(self):
        for fields in ({"doc": None}, {"genre": None}, {"doc": "unknown"}, {"genre": "unknown"}):
            with self.subTest(fields=fields):
                self.assertEqual(kb.cmd_record(self.args(**fields)), 2)
        self.assertEqual(self.stored_cases(), [])

    def test_append_case_rejects_invalid_probabilities_before_writing(self):
        append = getattr(kb, "append_case", None)
        self.assertTrue(callable(append), "缺少统一 append_case 写入口")
        for value in (-0.1, 1.1, float("nan"), float("inf"), True, "0.1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                append(self.record(risk=value))
        self.assertEqual(self.stored_cases(), [])

    def test_append_case_checks_optional_values_and_timestamp(self):
        append = getattr(kb, "append_case", None)
        self.assertTrue(callable(append), "缺少统一 append_case 写入口")
        for extra in ({"before": {"risk": -1}}, {"ts": "不是日期"}, {"chars": -5},
                      {"after": {"risk": 0.1, "conf": 5}}, {"genre": "invented"}):
            rec = self.record()
            rec.update(extra)
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                append(rec)
        self.assertEqual(self.stored_cases(), [])

    def test_lab_keeps_legacy_provenance_unknown_and_marks_incomplete(self):
        lab.log_case({"kind": "evolve", "operator": "edit", "accepted": True,
                      "before": {"risk": 1.0}, "after": {"risk": 0.8}})
        row = self.stored_cases()[0]
        self.assertEqual(row.get("doc"), "unknown")
        self.assertEqual(row.get("genre"), "unknown")
        self.assertTrue(row.get("id"))
        self.assertFalse(row.get("evidence_complete", True))
        self.assertFalse(row["accepted"])
        self.assertTrue(row.get("operator_accepted"))
        groups = kb.group_by(kb.load_cases(self.cfg), lambda r: r["method"], self.cfg, datetime.now())
        self.assertEqual(sum(g["n_docs"] for g in groups.values()), 0)

    def test_lab_validates_and_preserves_document_identity(self):
        lab.log_case(self.record())
        lab.log_case(self.record(risk=0.8))
        rows = self.stored_cases()
        self.assertEqual([r.get("doc") for r in rows], ["article-1", "article-1"])
        self.assertNotEqual(rows[0].get("id"), rows[1].get("id"))
        with self.assertRaises(ValueError):
            lab.log_case(self.record(risk=2))
        self.assertEqual(len(self.stored_cases()), 2)

    def test_global_effective_count_deduplicates_document(self):
        now = datetime.now().isoformat()
        rows = [kb.normalize(dict(self.record(), ts=now), i) for i in range(5)]
        with patch.object(kb, "load_cases", return_value=rows), redirect_stdout(io.StringIO()) as output:
            kb.cmd_stats(None)
        self.assertIn("有效样本 1.00", output.getvalue())

    def test_failures_cannot_promote_a_single_success_to_full_A(self):
        rows = [kb.normalize(dict(self.record(doc=doc, risk=risk), ts=datetime.now().isoformat(),
                                  before={"risk": 0.9}), i)
                for i, (doc, risk) in enumerate((("a", 0.1), ("b", 0.9), ("c", 0.9)))]
        group = kb.group_by(rows, lambda r: r["genre"], self.cfg, datetime.now())["narrative"]
        grade, _ = kb.grade_of(group, self.cfg)
        self.assertNotEqual(grade, "A")

    def test_expired_successes_cannot_fill_strong_evidence_quorum(self):
        rows = [kb.normalize(dict(self.record(doc=str(i)), before={"risk": 0.9},
                    ts=(datetime.now() - timedelta(days=days)).isoformat()), i)
                for i, days in enumerate((0, 400, 400))]
        group = kb.group_by(rows, lambda r: r["genre"], self.cfg, datetime.now())["narrative"]
        self.assertNotEqual(kb.grade_of(group, self.cfg)[0], "A")

    def test_fresh_failure_cannot_revive_expired_success(self):
        rows = [kb.normalize(dict(self.record(doc="old"), ts=(datetime.now() - timedelta(days=400)).isoformat()), 0),
                kb.normalize(dict(self.record(doc="new", risk=0.9), ts=datetime.now().isoformat()), 1)]
        group = kb.group_by(rows, lambda r: r["genre"], self.cfg, datetime.now())["narrative"]
        self.assertFalse(kb.grade_of(group, self.cfg)[0].startswith("A"))

    def response(self, risk=0.1, conf=0.2):
        return {"综合风险占比": risk, "整体置信度": conf,
                "segments": [{"text": "测试段", "label": 1, "conf": 0.8}]}

    def test_cache_hit_keeps_segments(self):
        self.remote.side_effect = None
        self.remote.return_value = self.response()
        lab.detect("同一篇文章", "test-key")
        self.remote.side_effect = AssertionError("缓存命中应免联网")
        result = lab.detect("同一篇文章", "test-key")
        self.assertTrue(result["cached"])
        self.assertEqual(result.get("segments"), [{"text": "测试段", "label": 1, "conf": 0.8}])

    def test_cache_invalidates_when_engine_label_changes(self):
        self.remote.side_effect = None
        self.remote.return_value = self.response()
        lab.detect("文章", "test-key")
        self.cfg["engine_label"] = "test-v2"
        self.write("config.json", self.cfg)
        self.remote.return_value = self.response(risk=0.9)
        result = lab.detect("文章", "test-key")
        self.assertFalse(result["cached"])
        self.assertEqual(result["risk"], 0.9)

    def test_cache_expires_with_ttl(self):
        self.remote.side_effect = None
        self.remote.return_value = self.response()
        with patch.object(lab.time, "time", return_value=1000):
            lab.detect("文章", "test-key")
        self.remote.return_value = self.response(risk=0.9)
        with patch.object(lab.time, "time", return_value=1061):
            result = lab.detect("文章", "test-key")
        self.assertFalse(result["cached"])
        self.assertEqual(result["risk"], 0.9)

    def test_legacy_unscoped_cache_is_not_reused(self):
        self.write("cache.json", {lab.text_hash("文章"): {"risk": 0.0, "conf": 0.0, "chars": 2}})
        self.remote.side_effect = None
        self.remote.return_value = self.response(risk=0.9)
        result = lab.detect("文章", "test-key")
        self.assertFalse(result["cached"])
        self.assertEqual(result["risk"], 0.9)

    def probes(self, count=1):
        self.write("probes.json", {"probes": [dict(id=str(i), kind="test", text="探针" + str(i),
                     baseline={"risk": 0.1, "conf": 0.2, "chars": 3}) for i in range(count)]})

    def test_calibration_fingerprint_uses_current_observations_and_clears_cache(self):
        self.probes()
        self.write("cache.json", {"old": {"risk": 0.1}})
        self.remote.side_effect = None
        self.remote.return_value = self.response(risk=0.9, conf=0.8)
        self.assertEqual(lab.calibrate(), 0)
        fingerprint = self.read("strategies.json")["detector"]["fingerprint"]
        self.assertEqual(fingerprint["mean_risk"], 0.9)
        self.assertEqual(fingerprint["mean_conf"], 0.8)
        self.assertEqual(self.read("probes.json")["probes"][0]["baseline"]["risk"], 0.1)
        self.assertFalse(self.read("cache.json").get("entries", self.read("cache.json")))

    def test_all_failed_calibration_does_not_claim_stability_or_replace_fingerprint(self):
        self.probes()
        old = {"n": 1, "mean_risk": 0.3, "mean_conf": 0.4}
        self.write("strategies.json", {"detector": {"fingerprint": old}})
        self.remote.side_effect = None
        self.remote.return_value = {"error": "测试不可用"}
        with redirect_stdout(io.StringIO()) as output:
            status = lab.calibrate()
        self.assertNotEqual(status, 0)
        self.assertNotIn("全部探针稳定，当前经验仍然可信", output.getvalue())
        self.assertEqual(self.read("strategies.json")["detector"]["fingerprint"], old)

    def test_partial_failure_and_empty_probe_set_are_not_stable(self):
        self.probes(2)
        self.remote.side_effect = [self.response(), {"error": "测试失败"}]
        with redirect_stdout(io.StringIO()) as output:
            status = lab.calibrate()
        self.assertNotEqual(status, 0)
        self.assertNotIn("全部探针稳定，当前经验仍然可信", output.getvalue())
        self.assertEqual(self.read("strategies.json")["detector"]["fingerprint"]["n"], 1)
        self.write("probes.json", {"probes": []})
        with redirect_stdout(io.StringIO()) as output:
            self.assertNotEqual(lab.calibrate(), 0)
        self.assertNotIn("全部探针稳定，当前经验仍然可信", output.getvalue())

    def test_weight_accepts_timezone_offset_with_naive_now(self):
        row = kb.normalize(dict(self.record(), ts="2026-08-18T12:00:00+08:00"), 0)
        now = datetime(2026, 11, 16, 4, tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
        self.assertAlmostEqual(kb.weight(row, self.cfg, now), 0.5, places=5)

    def test_weight_accepts_naive_timestamp_with_aware_now(self):
        row = kb.normalize(dict(self.record(), ts="2026-08-18T12:00:00"), 0)
        now = datetime(2026, 11, 16, 12).astimezone(timezone.utc)
        self.assertAlmostEqual(kb.weight(row, self.cfg, now), 0.5, places=5)

    def test_lab_stats_uses_risk_not_legacy_operator_acceptance(self):
        (self.data / "cases.jsonl").write_text(json.dumps(dict(self.record(risk=0.9), accepted=True)) + "\n",
                                               encoding="utf-8")
        with redirect_stdout(io.StringIO()) as output:
            lab.cmd_stats()
        self.assertIn("检测阈值通过 0 次", output.getvalue())

    def test_legacy_missing_risk_cannot_supply_positive_evidence(self):
        rec = dict(doc="legacy", genre="narrative", accepted=True, ts=datetime.now().isoformat())
        row = kb.normalize(rec, 0)
        group = kb.group_by([row], lambda r: r["genre"], self.cfg, datetime.now())["narrative"]
        self.assertFalse(kb.grade_of(group, self.cfg)[0].startswith("A"))

    def test_fingerprint_drift_clears_cache_without_probe_threshold_crossing(self):
        self.probes()
        self.write("strategies.json", {"detector": {"fingerprint": {
            "n": 1, "probe_ids": ["0"], "mean_risk": 0.1, "mean_conf": 0.2}}})
        self.write("cache.json", {"old": {"risk": 0.1}})
        self.remote.side_effect = None
        self.remote.return_value = self.response(risk=0.1, conf=0.31)
        self.assertEqual(lab.calibrate(), 0)
        self.assertEqual(self.read("cache.json"), {})

    def test_missing_probe_file_is_not_successful_calibration(self):
        self.write("probes.json", {"probes": [{"id": "missing", "kind": "test",
                    "file": str(self.data / "missing.txt")}]})
        self.assertEqual(lab.calibrate(), 1)

    def test_calibration_init_preserves_length_for_longform_comparison(self):
        self.write("probes.json", {"probes": [{"id": "long", "kind": "test", "text": "字" * 400}]})
        self.remote.side_effect = None
        self.remote.return_value = self.response(conf=0.3)
        self.assertEqual(lab.calibrate(init=True), 0)
        self.assertEqual(self.read("probes.json")["probes"][0]["baseline"].get("chars"), 400)


if __name__ == "__main__":
    unittest.main()
