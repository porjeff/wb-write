#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""朱雀 AI 检测（Makers 网关 zhuque-text）。

用法:
    python scripts/zhuque.py 文章.txt
    python scripts/zhuque.py 文章.txt --segments      # 逐段独立检测，定位高风险段
    python scripts/zhuque.py --text "直接粘文本"
    python scripts/zhuque.py 文章.txt --both          # 同时跑本地评分做对照

密钥配置（按优先级）:
    1. 环境变量 ZHUQUE_API_KEY
    2. 技能目录下 config.json 的 zhuque.api_key 字段
    3. 脚本同目录 api_key.txt（单行纯文本）

首次使用:
    python scripts/zhuque.py --setup                # 交互式写入 config.json
    python scripts/zhuque.py --setup sk-xxxx        # 直接写入

说明:
    - 朱雀返回 labels_ratio: "0"=人工, "1"=AI, "2"=疑似AI
    - ratio_confidence 是综合风险占比，softmax_confidence 是整体置信度
    - 本脚本只做检测，不修改文本
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
CONFIG_PATH = os.path.join(SKILL_DIR, "config.json")
KEYFILE_PATH = os.path.join(HERE, "api_key.txt")

API_URL = "https://ai-gateway.edgeone.link/v1/providers/zhuque-text/classify"
TIMEOUT = 120
# 朱雀对超长文本可能截断，超过此长度自动分段提交
MAX_CHARS_PER_CALL = 6000


# ---------- 密钥 ----------

def load_key():
    key = os.environ.get("ZHUQUE_API_KEY", "").strip()
    if key:
        return key, "环境变量 ZHUQUE_API_KEY"
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                cfg = json.load(f)
            key = (cfg.get("zhuque", {}) or {}).get("api_key", "").strip()
            if key:
                return key, "config.json"
        except Exception:
            pass
    if os.path.exists(KEYFILE_PATH):
        try:
            with open(KEYFILE_PATH, encoding="utf-8") as f:
                key = f.read().strip()
            if key:
                return key, "api_key.txt"
        except Exception:
            pass
    return "", None


def setup(key=None):
    if not key:
        print("请输入朱雀 API Key（形如 sk-...），直接回车取消：")
        try:
            key = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已取消")
            return 1
    if not key:
        print("已取消（未写入任何内容）")
        return 1

    cfg = {}
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
    cfg.setdefault("zhuque", {})
    cfg["zhuque"]["api_key"] = key
    cfg["zhuque"]["_note"] = "本文件含密钥，勿提交到 git 或公开分享"
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    print(f"已写入 {CONFIG_PATH}")
    print("提示：可在 config.json 中继续调整 zhuque.api_key，或改用环境变量 ZHUQUE_API_KEY")
    return 0


# ---------- 调用 ----------

def call_api(text, key, merge=True):
    payload = json.dumps({"text": text, "is_merge": bool(merge)}).encode("utf-8")
    req = urllib.request.Request(
        API_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8")), None
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "ignore")[:400]
        except Exception:
            pass
        hint = ""
        if e.code in (401, 403):
            hint = "（密钥无效或已失效，请重新运行 --setup）"
        elif e.code == 429:
            hint = "（频率或额度超限，稍后再试）"
        return None, f"HTTP {e.code}{hint} {body}"
    except urllib.error.URLError as e:
        return None, f"网络错误：{e.reason}"
    except Exception as e:
        return None, f"请求失败：{e}"


def summarize(resp):
    """把朱雀响应整理成统一结构。"""
    lr = resp.get("labels_ratio") or {}
    human = float(lr.get("0", 0) or 0)
    ai = float(lr.get("1", 0) or 0)
    suspect = float(lr.get("2", 0) or 0)
    return {
        "status": resp.get("status"),
        "人工占比": human,
        "AI占比": ai,
        "疑似AI占比": suspect,
        "综合风险占比": float(resp.get("ratio_confidence", 0) or 0),
        "整体置信度": float(resp.get("softmax_confidence", 0) or 0),
        "tokens": (resp.get("makers_models_usage") or {}).get("total_tokens", 0),
        "segments": resp.get("segment_labels") or [],
        "msg": resp.get("msg", ""),
    }


def risk_level(s):
    """按综合风险占比给结论。阈值参考朱雀公开口径：<20% 低，20-40% 中，>40% 高。"""
    r = s["综合风险占比"]
    if r < 0.20:
        return "低风险", "内容基本被判定为人工撰写"
    if r < 0.40:
        return "中风险", "部分段落有 AI 特征，建议改写高风险段"
    if r < 0.70:
        return "高风险", "AI 特征明显，容易被平台限流"
    return "极高风险", "几乎整篇有 AI 特征，必须重写"


def detect(text, key, merge=True, verbose=True):
    """检测一段文本；超长自动切分。返回汇总结果。"""
    text = text.strip()
    if not text:
        return {"error": "文本为空"}

    chunks = []
    if len(text) <= MAX_CHARS_PER_CALL:
        chunks = [text]
    else:
        # 按段落累积切块，避免从句子中间断开
        paras = [p for p in text.split("\n") if p.strip()]
        buf = ""
        for p in paras:
            if len(buf) + len(p) + 1 > MAX_CHARS_PER_CALL and buf:
                chunks.append(buf)
                buf = p
            else:
                buf = f"{buf}\n{p}" if buf else p
        if buf:
            chunks.append(buf)

    results = []
    total_tokens = 0
    all_segments = []
    for i, c in enumerate(chunks, 1):
        resp, err = call_api(c, key, merge=merge)
        if err:
            return {"error": err}
        s = summarize(resp)
        results.append(s)
        total_tokens += s["tokens"]
        all_segments.extend(s["segments"])
        if verbose and len(chunks) > 1:
            print(f"  分块 {i}/{len(chunks)}：风险占比 {s['综合风险占比']*100:.1f}%")

    if len(results) == 1:
        out = results[0]
    else:
        # 多块取加权（按字数），占比取平均风险的加权
        w = [len(c) for c in chunks]
        tot = sum(w) or 1
        out = {
            "status": "success",
            "人工占比": sum(r["人工占比"] * wi for r, wi in zip(results, w)) / tot,
            "AI占比": sum(r["AI占比"] * wi for r, wi in zip(results, w)) / tot,
            "疑似AI占比": sum(r["疑似AI占比"] * wi for r, wi in zip(results, w)) / tot,
            "综合风险占比": sum(r["综合风险占比"] * wi for r, wi in zip(results, w)) / tot,
            "整体置信度": sum(r["整体置信度"] * wi for r, wi in zip(results, w)) / tot,
            "tokens": total_tokens,
            "segments": all_segments,
            "msg": "",
            "分块数": len(chunks),
        }
    out["字数"] = len(text)
    return out


# ---------- 输出 ----------

LABEL_NAME = {0: "人工", 1: "AI", 2: "疑似AI"}


def print_report(s, show_segments=False, top_n=8):
    if "error" in s:
        print(f"[检测失败] {s['error']}")
        return
    level, advice = risk_level(s)
    print("=" * 56)
    print("朱雀 AI 检测报告")
    print("=" * 56)
    print(f"  字数        {s['字数']}")
    print(f"  人工占比    {s['人工占比']*100:5.1f}%")
    print(f"  AI 占比     {s['AI占比']*100:5.1f}%")
    print(f"  疑似 AI 占比 {s['疑似AI占比']*100:5.1f}%")
    print("-" * 56)
    print(f"  综合风险占比 {s['综合风险占比']*100:5.1f}%   →  {level}")
    print(f"  整体置信度   {s['整体置信度']*100:5.1f}%")
    print(f"  {advice}")
    if s.get("分块数"):
        print(f"  分块提交     {s['分块数']} 块")
    print(f"  消耗 tokens  {s['tokens']}")
    if s.get("msg"):
        print(f"  接口提示     {s['msg']}")

    segs = s.get("segments") or []
    if segs:
        risky = [x for x in segs if x.get("label") in (1, 2)]
        if risky:
            print("-" * 56)
            print(f"  高风险段落（{len(risky)}/{len(segs)}）")
            risky.sort(key=lambda x: -float(x.get("conf", 0)))
            for x in (risky if show_segments else risky[:top_n]):
                t = str(x.get("text", "")).replace("\n", " ")
                if len(t) > 46:
                    t = t[:46] + "…"
                print(f"    [{LABEL_NAME.get(x.get('label'), '?')} {float(x.get('conf',0))*100:.0f}%] {t}")
                if show_segments:
                    print()
            if not show_segments and len(risky) > top_n:
                print(f"    …另有 {len(risky)-top_n} 段，加 --segments 看全部")
    print("=" * 56)


def main():
    ap = argparse.ArgumentParser(description="朱雀 AI 检测")
    ap.add_argument("path", nargs="?", help="待检测文件")
    ap.add_argument("--text", help="直接传入文本")
    ap.add_argument("--setup", nargs="?", const="", help="写入 API Key（可跟密钥）")
    ap.add_argument("--segments", action="store_true", help="显示全部段落明细")
    ap.add_argument("--both", action="store_true", help="同时跑本地评分做对照")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    if args.setup is not None:
        return setup(args.setup or None)

    key, src = load_key()
    if not key:
        print("未找到朱雀 API Key。", file=sys.stderr)
        print("请任选一种方式配置：", file=sys.stderr)
        print("  1) python scripts/zhuque.py --setup", file=sys.stderr)
        print("  2) 设置环境变量 ZHUQUE_API_KEY", file=sys.stderr)
        print(f"  3) 在 {CONFIG_PATH} 写入 zhuque.api_key 字段", file=sys.stderr)
        return 2

    if args.text:
        text = args.text
    elif args.path:
        if not os.path.exists(args.path):
            print(f"文件不存在: {args.path}", file=sys.stderr)
            return 1
        with open(args.path, encoding="utf-8", errors="ignore") as f:
            text = f.read()
    else:
        text = sys.stdin.read()

    s = detect(text, key, verbose=not args.json)

    if args.json:
        print(json.dumps(s, ensure_ascii=False, indent=2))
        return 0

    print_report(s, show_segments=args.segments)
    print(f"密钥来源：{src}")

    if args.both:
        try:
            sys.path.insert(0, HERE)
            import analyze as A
            r = A.analyze(text)
            print()
            print("-" * 56)
            print(f"本地评分对照：{r['去AI分']}/100 — {r['判定']}")
            print(f"  句长标准差 {r['句长标准差']}  burstiness {r['burstiness']}")
            print(f"  P0:{r['问题数']['P0']} P1:{r['问题数']['P1']} P2:{r['问题数']['P2']}")
            print("  说明：本地分只反映可量化的表层特征，与朱雀判定不完全对应。")
            print("-" * 56)
        except Exception as e:
            print(f"本地评分不可用：{e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
