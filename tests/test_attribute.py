# -*- coding: utf-8 -*-
"""attribute.py 的交互搜索逻辑回归测试（不调接口）。

用 mock 复刻 L1 的真实行为：
  - 段 9 单独存在 → 无害
  - 段 10 单独存在 → 无害
  - 段 9 和段 10 同时存在 → 100% 挂
验证 --auto-pairs 能否把这对组合找出来。
"""
import sys, os, io, contextlib

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(SKILL, "scripts"))

import attribute as A

POISON_A = "砂锅底糊了一层"
POISON_B = "他说你姐教过他"

PARAS = []
for i in range(1, 13):
    if i == 9:
        PARAS.append(f"第{i}段。" + POISON_A + "。" + "我用钢丝球蹭了半天，蹭掉一半。" * 4)
    elif i == 10:
        PARAS.append(f"第{i}段。" + POISON_B + "。" + "我说教两回才记住，他说是。" * 4)
    else:
        PARAS.append(f"第{i}段。" + "他把东西放下，看了我一眼，没说话。" * 5)


def fake_detect(text, key, tries=3, wait=0.0):
    has_a = POISON_A in text
    has_b = POISON_B in text
    if has_a and has_b:
        return {"risk": 1.0, "conf": 0.62, "chars": len(text), "segments": [], "cached": True}
    return {"risk": 0.0, "conf": 0.18, "chars": len(text), "segments": [], "cached": True}


def run(paras, n_cand=3, budget=30):
    A.detect_retry = fake_detect
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = A.cmd_auto_pairs(paras, "fake-key", n_cand, budget, 2, None)
    return rc, buf.getvalue()


def test_interaction_found():
    rc, out = run(PARAS)
    assert rc == 0, f"返回码 {rc}"
    assert "交互触发" in out, "没有识别出交互效应"
    assert "段9 + 段10" in out, f"没有定位到 9+10，输出：\n{out}"
    print("✓ 交互对 9+10 被正确找出")


def test_single_harmless_reported():
    rc, out = run(PARAS)
    assert out.count("无害") >= 2, "单段无害判定没有输出"
    print("✓ 单段无害被单独标出（没有把毒归给某一段）")


def test_short_base_warning():
    A.detect_retry = fake_detect
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        A.cmd_pairs(PARAS, "k", 1, [9, 10], 30, None)   # 底板只有第 1 段
    assert "底板只有" in buf.getvalue(), "底板过短没有警告"
    print("✓ 底板过短有警告（避免拿 77 字当基线）")


def test_no_interaction_when_clean():
    """无毒文本不应该报交互（会走"无跳变"分支直接返回，不浪费组合调用）。"""
    clean = [p.replace(POISON_A, "").replace(POISON_B, "") for p in PARAS]
    rc, out = run(clean)
    assert "没有发现交互效应" in out or "没有单点跳变" in out, f"干净文本误报交互：\n{out}"
    assert "交互触发" not in out, "干净文本报了交互效应"
    print("✓ 干净文本不误报")


def test_budget_respected():
    rc, out = run(PARAS, budget=5)
    assert "预算" in out, "预算不足没有提示"
    print("✓ 预算不足有提示")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    ok = 0
    for t in tests:
        try:
            t()
            ok += 1
        except AssertionError as e:
            print(f"✗ {t.__name__}: {e}")
    print(f"\n{ok}/{len(tests)} 通过")
    sys.exit(0 if ok == len(tests) else 1)
