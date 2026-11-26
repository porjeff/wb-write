# -*- coding: utf-8 -*-
"""发布包离线回归：全部输入与输出均使用临时目录。"""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "package_release.py"
FRONTMATTER = "---\nname: fixture-skill\ndescription: 测试用技能\nagent_created: true\n---\n正文\n"
FIXTURE_FILES = {
    "SKILL.md": FRONTMATTER,
    "README.md": "# 测试说明\n",
    ".gitignore": "config.json\n",
    "config.example.json": '{"api_key": ""}\n',
    "scripts/analyze.py": "# 测试入口\n",
    "scripts/kb.py": "# 测试知识库\n",
    "scripts/writing.py": "# 测试写作入口\n",
    "scripts/rules.py": "# 测试动态规则引擎\n",
    "scripts/writing_style.py": "# 测试写作方式体检\n",
    "scripts/detector_style.py": "# 测试检测侧统计特征\n",
    "scripts/pass_gate.py": "# 测试过检门禁\n",
    "scripts/quality_gate.py": "# 测试质量门禁\n",
    "scripts/pipeline.py": "# 测试迭代流水线\n",
    "scripts/strategy.py": "# 测试策略卡\n",
    "scripts/audit.py": "# 测试生产线审计\n",
    "scripts/profile.py": "# 测试特征画像\n",
    "scripts/package_release.py": "# 测试发布入口\n",
    "references/rewrite-playbook.md": "# 改写指南\n",
    "data/config.json": '{"engine": "fixture"}\n',
    "data/writing-policy.json": "{}\n",
    "data/cases.jsonl": "",
    "data/glossary.json": "{}\n",
    "data/probes.json": "{}\n",
    "data/strategies.json": "{}\n",
    "data/detector-rules.json": "{}\n",
    "data/style-rules.json": "{}\n",
    "data/local-score-model.json": "{}\n",
    "data/external-research.json": "{}\n",
    "data/humanizer-checklist.json": "{}\n",
    "data/production-checklist.json": "{}\n",
    "data/genre-briefs.json": "{}\n",
    "tests/test_form.py": "# 离线回归\n",
    "tests/test_package_release.py": "# 打包回归\n",
    "tests/run_eval.py": "# 离线评估\n",
    "tests/corpus.json": "[]\n",
    "tests/exp/L1.txt": "公开回归样本一\n",
    "tests/exp/L3.txt": "公开回归样本三\n",
    "tests/exp/L4.txt": "公开回归样本四\n",
    "tests/exp/L5.txt": "公开回归样本五\n",
    "tests/exp/L6.txt": "公开回归样本六\n",
    "tests/longform/W1_修车摊.txt": "公开长文样本\n",
    "tests/longform/L4_退健身卡_过关.txt": "公开改写样本\n",
}
EXCLUDED_FILES = (
    "config.json", "api_key.txt", "scripts/api_key.txt", "scripts/analyze.py.bak",
    "scripts/analyze.bak.py", "scripts/__pycache__/analyze.pyc",
    "scripts/private/helper.py", "references/private/note.md",
    "data/cache.json", "data/cache.json.tmp", "data/pending.json",
    "data/writing-memory.jsonl", "data/author-samples/example.txt",
    "tests/zhuque_results.json", "tests/cache/result.json", "tests/pending/draft.txt",
    "tests/writing-memory.jsonl", "tests/author-samples/example.txt",
    "tests/exp/author-private.txt", "tests/longform/author-private.txt",
    "tests/demo/before.md", "tests/backtrans/private.txt", "tests/test_form.bak.py",
    "tests/__pycache__/test_form.pyc", "notes.md", "RELEASE-MANIFEST.json",
)


class PackageReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builder = None
        if SCRIPT.exists():
            spec = importlib.util.spec_from_file_location("package_release", SCRIPT)
            cls.builder = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.builder)

    def setUp(self):
        self.assertIsNotNone(self.builder, "缺少 scripts/package_release.py 发布打包器")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "skill"
        self.root.mkdir()
        self.output = self.base / "release.zip"
        for name, value in FIXTURE_FILES.items():
            self.put(name, value)

    def put(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value.encode("utf-8"))
        return path

    def test_fixture_covers_every_required_file(self):
        # 白名单新增文件后，fixture 必须同步补齐，否则后续用例只会报含糊的缺文件错。
        missing = set(self.builder.REQUIRED_FILES) - set(FIXTURE_FILES)
        self.assertFalse(missing, "发布必需文件新增，fixture 待补齐：" + ", ".join(sorted(missing)))

    def test_only_allowlisted_files_are_published_and_sources_stay_unchanged(self):
        for name in EXCLUDED_FILES:
            self.put(name, "本地私密内容\n")
        before = {p.relative_to(self.root).as_posix(): p.read_bytes()
                  for p in self.root.rglob("*") if p.is_file()}
        manifest = self.builder.build_release(self.root, self.output)
        with zipfile.ZipFile(self.output) as archive:
            self.assertEqual(set(archive.namelist()), set(FIXTURE_FILES) | {"RELEASE-MANIFEST.json"})
            self.assertEqual(archive.read("data/config.json"), FIXTURE_FILES["data/config.json"].encode())
            self.assertEqual(json.loads(archive.read("RELEASE-MANIFEST.json")), manifest)
        after = {p.relative_to(self.root).as_posix(): p.read_bytes()
                 for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(after, before)

    def test_manifest_hashes_match_actual_archive_bytes(self):
        manifest = self.builder.build_release(self.root, self.output)
        self.assertEqual(manifest["format"], 1)
        self.assertTrue(manifest["generated_at"])
        self.assertEqual(set(manifest["files"]), set(FIXTURE_FILES))
        with zipfile.ZipFile(self.output) as archive:
            for name in FIXTURE_FILES:
                data = archive.read(name)
                self.assertEqual(data, FIXTURE_FILES[name].encode("utf-8"))
                self.assertEqual(manifest["files"][name]["sha256"], hashlib.sha256(data).hexdigest())
                self.assertEqual(manifest["files"][name]["size"], len(data))

    def test_missing_required_file_does_not_replace_existing_output(self):
        for name in ("SKILL.md", "config.example.json", "scripts/analyze.py", "scripts/writing.py",
                     "scripts/kb.py", "data/config.json", "data/writing-policy.json", "data/cases.jsonl"):
            with self.subTest(name=name):
                path = self.root / name
                saved = path.read_bytes()
                path.unlink()
                self.output.write_bytes(b"existing release")
                try:
                    with self.assertRaises(ValueError):
                        self.builder.build_release(self.root, self.output)
                    self.assertEqual(self.output.read_bytes(), b"existing release")
                finally:
                    path.write_bytes(saved)

    def test_invalid_frontmatter_is_rejected_before_packaging(self):
        variants = (
            FRONTMATTER.replace("name: fixture-skill\n", ""),
            FRONTMATTER.replace("name: fixture-skill", "name: invalid name"),
            FRONTMATTER.replace("description: 测试用技能", "description: ''"),
            FRONTMATTER.replace("description: 测试用技能\n", ""),
            FRONTMATTER.replace("agent_created: true", "agent_created: false"),
            FRONTMATTER.replace("agent_created: true\n", ""),
            FRONTMATTER.replace("name: fixture-skill", "name: fixture-skill\nname: duplicate"),
            "正文没有元数据\n",
        )
        for value in variants:
            with self.subTest(value=value):
                self.put("SKILL.md", value)
                with self.assertRaises(ValueError):
                    self.builder.build_release(self.root, self.output)
                self.assertFalse(self.output.exists())

    def test_quoted_name_and_multiline_description_are_supported(self):
        self.put("SKILL.md", "---\nname: 'fixture-skill'\ndescription: >-\n  第一行\n  第二行\nagent_created: true\n---\n")
        self.builder.build_release(self.root, self.output)
        self.assertTrue(zipfile.is_zipfile(self.output))

    def test_output_inside_input_tree_cannot_overwrite_source(self):
        target = self.root / "SKILL.md"
        before = target.read_bytes()
        for output in (target, self.root / "release.zip", self.root / "data" / "release.zip"):
            with self.subTest(output=output), self.assertRaises(ValueError):
                self.builder.build_release(self.root, output)
        self.assertEqual(target.read_bytes(), before)
        self.assertFalse((self.root / "release.zip").exists())

    def test_allowed_source_cannot_link_to_external_private_file(self):
        private = self.base / "private.md"
        private.write_text("不可发布", encoding="utf-8")
        link = self.root / "references" / "linked.md"
        try:
            link.symlink_to(private)
        except OSError:
            self.skipTest("当前 Windows 账号无创建符号链接权限")
        with self.assertRaises(ValueError):
            self.builder.build_release(self.root, self.output)
        self.assertFalse(self.output.exists())

    def test_link_metadata_is_rejected_even_if_target_is_inside_skill(self):
        source = self.root / "scripts" / "analyze.py"
        original = Path.is_symlink
        with patch.object(Path, "is_symlink", lambda path: path == source or original(path)):
            with self.assertRaises(ValueError):
                self.builder.build_release(self.root, self.output)
        self.assertFalse(self.output.exists())

    def test_existing_output_is_replaced_with_valid_zip(self):
        self.output.write_bytes(b"previous release")
        self.builder.build_release(self.root, self.output)
        with zipfile.ZipFile(self.output) as archive:
            self.assertIsNone(archive.testzip())
        self.assertEqual(set(self.base.iterdir()), {self.root, self.output})

    def test_failed_replace_preserves_previous_output_and_cleans_temporary_zip(self):
        self.output.write_bytes(b"previous release")
        with patch.object(self.builder.os, "replace", side_effect=OSError("测试替换失败")):
            with self.assertRaises(OSError):
                self.builder.build_release(self.root, self.output)
        self.assertEqual(self.output.read_bytes(), b"previous release")
        self.assertEqual(set(self.base.iterdir()), {self.root, self.output})

    def test_cli_accepts_explicit_root_and_reports_success(self):
        result = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root),
                                 "--output", str(self.output)], capture_output=True,
                                text=True, encoding="utf-8", errors="replace", check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        with zipfile.ZipFile(self.output) as archive:
            self.assertIn("RELEASE-MANIFEST.json", archive.namelist())

    def test_cli_defaults_root_to_parent_of_scripts(self):
        (self.root / "scripts" / "package_release.py").write_bytes(SCRIPT.read_bytes())
        result = subprocess.run([sys.executable, str(self.root / "scripts" / "package_release.py"),
                                 "--output", str(self.output)], cwd=str(self.base),
                                capture_output=True, text=True, encoding="utf-8",
                                errors="replace", check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(zipfile.is_zipfile(self.output))

    def test_cli_reports_invalid_input_without_traceback(self):
        self.put("SKILL.md", "缺少元数据")
        result = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root),
                                 "--output", str(self.output)], capture_output=True,
                                text=True, encoding="utf-8", errors="replace", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
