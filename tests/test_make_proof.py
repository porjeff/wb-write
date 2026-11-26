"""同版证明生成回归（不调用检测器）。"""
import hashlib
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import make_proof  # noqa: E402


class MakeProofTest(unittest.TestCase):
    def test_generates_matching_proof(self):
        with tempfile.TemporaryDirectory() as d:
            text = "这是一段用于核对的正文。它必须和选择记录指向同一版。"
            p = os.path.join(d, "best.txt")
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
            h = hashlib.sha256(text.strip().encode("utf-8")).hexdigest()
            sel = os.path.join(d, "best.txt.selection.json")
            with open(sel, "w", encoding="utf-8") as f:
                json.dump({"risk": 0.0, "conf": 0.3, "sha256": h}, f)
            rc = make_proof.main([p])
            self.assertEqual(rc, 0)
            with open(os.path.join(d, "best-朱雀调用记录.json"), encoding="utf-8") as f:
                call = json.load(f)
            self.assertEqual(call["submitted_sha256"], h)
            self.assertEqual(call["submitted_chars"], len(text.strip()))


if __name__ == "__main__":
    unittest.main()
