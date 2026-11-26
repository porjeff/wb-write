#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""语料批处理：从 GitHub 仓库抓中文正文，算分位数，用来校准文体区间。

为什么是 GitHub：本机直连新闻站被网络策略拦，GitHub raw 可以直连。
抓的是人写的博客和周刊，不是 AI 生成文本。

用法：
  python scripts/corpus.py fetch --repo ruanyf/weekly --ref master --prefix docs/issue- \\
      --limit 50 --out 语料/weekly
  python scripts/corpus.py stats 语料/weekly 语料/blog
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

UA = {"User-Agent": "corpus-builder"}
HAN = re.compile(r"[\u4e00-\u9fff]")
SENT = re.compile(r"[。！？!?\n]+")


def get(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    return urllib.request.urlopen(req, timeout=timeout).read()


def tree(repo: str, ref: str) -> list[str]:
    url = "https://api.github.com/repos/%s/git/trees/%s?recursive=1" % (repo, ref)
    data = json.loads(get(url))
    return [x["path"] for x in data.get("tree", []) if x.get("type") == "blob"]


def clean(md: str) -> str:
    """去掉 markdown 结构，只留正文句子。"""
    s = re.sub(r"```.*?```", "", md, flags=re.S)
    s = re.sub(r"^\s{0,3}#{1,6}\s*", "", s, flags=re.M)
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"^\s*[-*+]\s+", "", s, flags=re.M)
    s = re.sub(r"^\s*>\s?", "", s, flags=re.M)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def fetch(args) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    paths = [p for p in tree(args.repo, args.ref)
             if p.startswith(args.prefix) and p.endswith(args.suffix)]
    paths = paths[:args.limit]
    if not paths:
        print("没有匹配文件")
        return 1

    def one(p: str):
        raw = "https://raw.githubusercontent.com/%s/%s/%s" % (
            args.repo, args.ref, urllib.parse.quote(p))
        try:
            text = clean(get(raw).decode("utf-8", "ignore"))
        except Exception:
            return None
        n = len(HAN.findall(text))
        if not (args.min_han <= n <= args.max_han):
            return None
        name = re.sub(r"[^\w\-]+", "_", Path(p).stem)[:60] + ".txt"
        (out / name).write_text(text, encoding="utf-8")
        return name

    ok = 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        for r in ex.map(one, paths):
            if r:
                ok += 1
    print("抓到 %d 篇（候选 %d），存到 %s" % (ok, len(paths), out))
    return 0 if ok else 1


def pct(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    xs = sorted(vals)
    i = min(len(xs) - 1, max(0, int(round(q * (len(xs) - 1)))))
    return xs[i]


def stats(dirs: list[str]) -> int:
    import profile
    import stance

    print("%-12s %5s %8s %8s %8s %8s %8s %8s" %
          ("语料", "篇", "字符p50", "句长p50", "短句p50", "具体锚p50", "段数p50", "对举p50"))
    rows = []
    for d in dirs:
        p = Path(d)
        files = sorted(p.glob("*.txt"))
        if not files:
            continue
        chars, slen, short, conc, paras, sym, para = [], [], [], [], [], [], []
        for f in files:
            t = f.read_text(encoding="utf-8")
            han = len(HAN.findall(t)) or 1
            ss = [x for x in SENT.split(t) if HAN.search(x)]
            lens = [len(HAN.findall(x)) for x in ss] or [0]
            chars.append(len(t))
            slen.append(sum(lens) / len(lens))
            short.append(sum(1 for n in lens if n <= 8) / len(lens))
            conc.append(len(re.findall(r"\d+|[A-Za-z]{2,}", t)) * 100 / han)
            paras.append(len([x for x in t.split("\n") if x.strip()]))
            para.append(len([x for x in t.split("\n") if x.strip()]))
            r = stance.report(t, "opinion")
            sym.append(r["symmetry"] + r["parallel_sent"] + r["pre_announce"])
        n = len(files)
        rows.append((p.name, n))
        print("%-12s %5d %8.0f %8.1f %8.2f %8.2f %8.0f %8.1f" %
              (p.name, n, pct(chars, .5), pct(slen, .5), pct(short, .5),
               pct(conc, .5), pct(paras, .5), pct(sym, .5)))
        print("%-12s %5s %8.0f %8.1f %8.2f %8.2f %8.0f %8.1f" %
              ("  p10-p90", "", pct(chars, .1), pct(slen, .1), pct(short, .1),
               pct(conc, .1), pct(paras, .1), pct(sym, .1)))
        print("%-12s %5s %8.0f %8.1f %8.2f %8.2f %8.0f %8.1f" %
              ("  p90", "", pct(chars, .9), pct(slen, .9), pct(short, .9),
               pct(conc, .9), pct(paras, .9), pct(sym, .9)))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--repo", required=True)
    f.add_argument("--ref", default="master")
    f.add_argument("--prefix", default="")
    f.add_argument("--suffix", default=".md")
    f.add_argument("--limit", type=int, default=30)
    f.add_argument("--min-han", dest="min_han", type=int, default=600)
    f.add_argument("--max-han", dest="max_han", type=int, default=5000)
    f.add_argument("--out", required=True)
    s = sub.add_parser("stats")
    s.add_argument("dirs", nargs="+")
    args = ap.parse_args(argv)
    return fetch(args) if args.cmd == "fetch" else stats(args.dirs)


if __name__ == "__main__":
    raise SystemExit(main())
