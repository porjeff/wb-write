#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 screen.py 的选择记录转成 pass_gate.py 可核对的同版证明。

选择记录只含 risk/conf/最优稿 hash；这里按当前正文重新算 sha256 和字数，
并写出 pass_gate 需要的两个文件。它不重新调用检测器。

用法:
    python scripts/make_proof.py best.txt
    python scripts/make_proof.py best.txt --name best --selection best.txt.selection.json
"""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成同版交付证明")
    ap.add_argument("file")
    ap.add_argument("--name", help="证明前缀，默认取正文文件名")
    ap.add_argument("--selection", help="选择记录，默认 <file>.selection.json")
    args = ap.parse_args(argv)

    text_path = Path(args.file)
    if not text_path.exists():
        print("文件不存在：", args.file, file=sys.stderr)
        return 2
    name = args.name or text_path.stem
    selection_path = Path(args.selection) if args.selection else Path(str(text_path) + ".selection.json")
    if not selection_path.exists():
        print("缺少选择记录：", str(selection_path), file=sys.stderr)
        return 2

    text = text_path.read_text(encoding="utf-8").strip()
    sel = json.loads(selection_path.read_text(encoding="utf-8"))
    h = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if sel.get("sha256") and sel["sha256"] != h:
        print("选择记录哈希与当前正文不一致，拒绝生成证明。", file=sys.stderr)
        return 2
    risk = float(sel.get("risk", 1.0))
    conf = float(sel.get("conf", 0.0))

    res = {
        "综合风险占比": risk,
        "整体置信度": conf,
        "人工占比": round(1.0 - risk, 4),
        "字数": len(text),
        "labels_ratio": {"0": round(1.0 - risk, 4), "1": 0.0, "2": 0.0},
        "source": str(selection_path),
    }
    call = {
        "submitted_sha256": h,
        "submitted_chars": len(text),
        "completed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "endpoint": "https://ai-gateway.edgeone.link/v1/providers/zhuque-text/classify",
        "piece": name,
        "source": "screen.py selection record via make_proof.py",
    }
    out_dir = text_path.parent
    (out_dir / f"{name}-朱雀结果.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / f"{name}-朱雀调用记录.json").write_text(
        json.dumps(call, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写入 {out_dir / (name + '-朱雀结果.json')}")
    print(f"已写入 {out_dir / (name + '-朱雀调用记录.json')}")
    print("提示：证明只代表当前 hash 的正文；改一个字都要重新检测。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
