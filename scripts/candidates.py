#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""为多候选比选生成不同的结构方向指令。

这不是内容层模板：只改变入口和段落推进方向，不规定人称、态度、
失败经历、支线比例或某一种题材。目的是让候选之间少一些同构。

用法:
    python scripts/candidates.py --topic "题目" --genre explainer --n 5 --out-dir dir
"""
import argparse
import os
import sys

DIRECTIONS = [
    ("问题", "从读者遇到的具体问题起笔，再拆开背后的机制。"),
    ("物件", "从可观察的物件或动作起笔，再解释它为什么会这样。"),
    ("误解", "先写一个常见误解，再用可核对的事实把它纠正；不要写「不是X而是Y」句式。"),
    ("边界", "先写适用条件和例外，再回到主要机制；不要把边界写成免责声明。"),
    ("过程", "按一个完整过程从起点写到终点，让因果随过程展开。"),
    ("对照", "比较两种做法的差别；只在读者真会混淆时写，不堆对举句。"),
    ("反例", "先写一个做法看起来合理但会出问题的场景，再解释问题出在哪一步。"),
    ("收束", "先给结论的适用范围，再逐层补证据；结尾停在最后一个事实上。"),
]


def build(topic, genre, n, direction):
    name, hint = direction
    return f"""# 候选方向：{name}

写一篇 {genre}，题目：{topic}。

## 结构方向
{hint}

## 共同约束
- 950-1150 个汉字，8-30 段，每段 1-2 句。
- 按文体功能写；不强制人称、情绪、失败经历、承认不知道、支线比例或他者原话。
- 只用可核对的常识和材料；不编人物、对话、事故、具体来源或无法核实的精确数字。
- 禁止：本文／所谓／可以看到／笔者认为；意味着／体现了／说明了／标志着；
  赋能／闭环／抓手／底层逻辑；不是X而是Y／一方面另一方面／以下几点；
  你要／别拿／值得注意的是／综上所述；过程痕迹留在正文。
- 不加小标题、编号列表、表格、署名或检测结论。
- 结尾停在最后一个事实上，不升华。

写完只输出正文，不输出说明。
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成多候选结构方向指令")
    ap.add_argument("--topic", required=True)
    ap.add_argument("--genre", default="explainer")
    ap.add_argument("--n", type=int, default=3)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args(argv)
    n = max(1, min(args.n, len(DIRECTIONS)))
    os.makedirs(args.out_dir, exist_ok=True)
    for i, direction in enumerate(DIRECTIONS[:n], 1):
        path = os.path.join(args.out_dir, f"candidate-{i}.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(build(args.topic, args.genre, n, direction))
        print(f"{path}  {direction[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
