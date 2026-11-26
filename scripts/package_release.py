# -*- coding: utf-8 -*-
"""使用公开文件白名单构建发布包，不读取根目录的私密配置。"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import zipfile

ROOT_FILES = ("SKILL.md", "README.md", ".gitignore", "config.example.json")
DATA_FILES = (
    "data/config.json", "data/writing-policy.json", "data/cases.jsonl",
    "data/glossary.json", "data/probes.json",     "data/strategies.json", "data/detector-rules.json",
    "data/style-rules.json",
    "data/local-score-model.json",
    "data/external-research.json",
    "data/humanizer-checklist.json",
    "data/production-checklist.json",
    "data/genre-briefs.json",
)
REQUIRED_FILES = ROOT_FILES + DATA_FILES + (
    "scripts/analyze.py", "scripts/kb.py", "scripts/writing.py",
    "scripts/rules.py", "scripts/writing_style.py", "scripts/detector_style.py",
    "scripts/pass_gate.py", "scripts/quality_gate.py", "scripts/pipeline.py",
    "scripts/strategy.py", "scripts/audit.py", "scripts/profile.py",
    "scripts/package_release.py", "references/rewrite-playbook.md",
)
TEST_FILES = (
    "tests/run_eval.py", "tests/verify_with_zhuque.py", "tests/corpus.json",
    "tests/exp/L1.txt", "tests/exp/L2.txt", "tests/exp/L3.txt", "tests/exp/L4.txt",
    "tests/exp/L5.txt", "tests/exp/L6.txt", "tests/exp/F1.txt", "tests/exp/F4.txt",
    "tests/longform/L4_退健身卡_过关.txt", "tests/longform/L5_相亲_一次成型通过.txt",
    "tests/longform/L6_辞职_一次成型通过.txt", "tests/longform/W1_修车摊.txt",
    "tests/longform/W2_修车摊_单场景.txt",
)


def _validate_frontmatter(text):
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("SKILL.md 缺少 YAML frontmatter")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise ValueError("SKILL.md 的 frontmatter 未闭合")
    values = {}
    i = 1
    while i < end:
        line = lines[i]
        match = re.match(r"^([A-Za-z_][\w-]*):\s*(.*?)\s*$", line)
        i += 1
        if not match:
            continue
        key, value = match.groups()
        if key in values:
            raise ValueError("frontmatter 字段重复：" + key)
        if value in (">", ">-", ">+", "|", "|-", "|+"):
            block = []
            while i < end and (not lines[i].strip() or lines[i][0].isspace()):
                block.append(lines[i].strip())
                i += 1
            value = "\n".join(block).strip()
        elif len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
        values[key] = value
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", values.get("name", "")):
        raise ValueError("frontmatter name 必须为小写字母、数字和连字符组成的技能名")
    if not values.get("description", "").strip() or values["description"].lower() in ("null", "~"):
        raise ValueError("frontmatter description 不能为空")
    if values.get("agent_created", "").lower() != "true":
        raise ValueError("frontmatter agent_created 必须为 true")


def _safe_source(root, name):
    source = root / name
    for path in (source, *source.parents):
        if path == root:
            break
        if path.is_symlink():
            raise ValueError("发布源文件不能通过符号链接引入：" + name)
    resolved = source.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError("发布源文件指向技能目录外：" + name)
    if not source.is_file():
        raise ValueError("缺少发布必需文件：" + name)
    return source


def _collect_files(root):
    for name in REQUIRED_FILES:
        _safe_source(root, name)
    names = set(ROOT_FILES + DATA_FILES)
    for pattern in ("scripts/*.py", "references/*.md", "tests/test_*.py"):
        for source in root.glob(pattern):
            # 备份即使保留了正常扩展名，也不属于公开脚本或回归入口。
            if any(part.lower() in ("bak", "backup", "__pycache__") for part in source.name.split(".")):
                continue
            if source.is_file():
                names.add(source.relative_to(root).as_posix())
    names.update(name for name in TEST_FILES if (root / name).exists())
    return [(name, _safe_source(root, name)) for name in sorted(names)]


def build_release(root, output):
    """构建 ZIP 并返回与包内一致的清单；失败时保留原发布包。"""
    root = Path(root).resolve()
    output = Path(output).resolve()
    if not root.is_dir():
        raise ValueError("技能根目录不存在：" + str(root))
    if output.is_relative_to(root):
        raise ValueError("输出包必须位于输入技能目录之外")
    if not output.parent.is_dir():
        raise ValueError("输出包的父目录不存在：" + str(output.parent))
    skill = _safe_source(root, "SKILL.md")
    _validate_frontmatter(skill.read_text(encoding="utf-8"))
    files = _collect_files(root)
    manifest = {
        "format": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "files": {},
    }
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(prefix="." + output.name + ".", suffix=".tmp",
                                         dir=output.parent, delete=False) as handle:
            temporary = Path(handle.name)
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, source in files:
                data = source.read_bytes()
                archive.writestr(name, data)
                manifest["files"][name] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
            archive.writestr("RELEASE-MANIFEST.json",
                             json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        os.replace(temporary, output)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description="使用公开白名单打包技能发布文件")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1],
                        help="技能根目录，默认是本脚本所在 scripts 的父目录")
    parser.add_argument("--output", type=Path, required=True, help="技能目录外的 ZIP 输出路径")
    args = parser.parse_args(argv)
    try:
        manifest = build_release(args.root, args.output)
    except (ValueError, OSError) as exc:
        print("打包失败：" + str(exc), file=sys.stderr)
        return 2
    print("已生成发布包：{}（{} 个文件）".format(args.output, len(manifest["files"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
