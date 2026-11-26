# de-ai-polish

中文写作 skill：把「AI 味」当工程问题处理。仓库短名 `wb-write`，项目名 `de-ai-polish`，当前版本 **v4.14.0**（2026-11-25）。

它不是换同义词，也不是加口语。先定文体与可核对信息链，再生成结构不同的候选，限量送检，最后用同版哈希门禁判交付。过不了就不交付。

## 为什么这样做

检测器是概率判定。同一篇改几个字就可能翻转，单稿反复磨不收敛。

- 83 条真实朱雀记录：单稿 `risk < 0.20` 只有 **8.4%**。
- 8 候选模拟：`P(min risk < 0.20) = 0.507`。候选越独立收益越大，换皮稿不算。
- 三档位模型共享同一份证据合同：三版 `risk` 全为 1.0。合同只降方差，不降风险。
- 调句长、加引号、换人称、堆细节、零度白描，全部被对照实验否决。用户原话：「孩子把孩子问，，一看就是ai文。生硬，僵尸。」根因是为命中正则改句子。

真正跟分数走的是**可核对的信息链**：时间、数量、顺序、失败与修正。细节必须从事件里长出来，删掉就少一环。完整标准见 [`docs/human-standard.md`](docs/human-standard.md)。

## 四层工作流

| 层 | 脚本 | 作用 |
|---|---|---|
| 策略 | `strategy.py` | 文体 × 材料 → 结构、禁区、保护区（命令、路径、数字、引用、hedging 不许碰） |
| 生成 | `pipeline.py compose`、`candidates.py` | 先列事实清单，再出 3 / 5 / 8 个结构不同的候选 |
| 预筛 | `local_score.py`、`screen.py --local-only` | 13 特征本地排序；API 紧时只送前 2 个 |
| 送检 / 交付 | `screen.py --diversity`、`zhuque.py`、`lab.py`、`make_proof.py`、`pass_gate.py` | 去重、实测、同版哈希门禁 |

本地预筛：58 对正文 / 朱雀结果，LOO MSE 0.1313、Pearson 0.2373、top1-of-3 0.3982。**只排序，不交付。**

交付门禁：`risk < 0.5` 且 `conf < 0.50`，并且正文 `sha256` 与 `submitted_chars` 都和检测记录一致。`edge` 档不交付；`UNVERIFIED` 不能说已过检。

## 快速开始

```bash
# 1. 定策略
python scripts/strategy.py --genre narrative --material firsthand --topic 楼道鞋柜

# 2. 生成结构不同的候选（不要只改词）
python scripts/candidates.py --topic "楼道鞋柜" --genre narrative --n 3 --out-dir draft

# 3. 本地预筛，API 紧时按分送前两个
python scripts/screen.py draft/draft-*.txt --diversity --local-only --budget 2 --out draft/best.txt

# 4. 送检后判交付
python scripts/make_proof.py draft/best.txt
python scripts/pass_gate.py draft/best.txt --proof-dir draft --name best
```

送检前先跑 `python scripts/quality_gate.py 稿子.txt` 清硬缺陷。每个版本单独实测，不能拿旧结果代表新稿。

## 实测结果

| 文体 | 最好实测 | 结论 |
|---|---|---|
| 叙事 | `risk 0.0` | 三篇不同题材复现，可复制 |
| 说明文 | `risk 0.0 / conf 0.0985` | 油花说明文；靠真实信息链，不靠编人物 |
| 小说 | `risk 0.0 / conf 0.415` | 第一章按信息链标准重写后首次过检 |
| 教程 | `risk 0.2241` | 未到 0.10 |
| 营销带货 | 13 版全未达 | 暂无可靠过检路径 |
| 评论 | `risk 1.0` | 两版，缺的变量没找到 |

这些是观测，不是保证。8 个候选仍无达标就换题材或如实不交付，不要改字硬凑。

## 边界

- 不承诺任何文本特征必过。检测是概率判定，同一篇改几个字就可能翻转。
- 检测器判的是文本特征，不是作者身份。别拿它做署名、学术或招聘决策。
- 营销带货、评论等文体不要按过检目标投入。
- 事实保真是底线。不为降分编造经历、删步骤、改口径或删 hedging。

## 安装

```bash
git clone https://github.com/porjeff/wb-write.git ~/.workbuddy/skills/de-ai-polish
```

Claude Code 用户放到 `~/.claude/skills/de-ai-polish`。纯 Python 标准库，Python ≥ 3.9，无第三方依赖。

检测接口单独配置：复制 `config.example.json` 为 `config.json` 后填 Key，或设置环境变量 `ZHUQUE_API_KEY`。`config.json` 已被 `.gitignore` 排除，不会进仓库。

## 目录

```
wb-write/
├── SKILL.md                  # 给 agent 读的执行说明
├── README.md                 # 本文件
├── docs/human-standard.md    # 人写感标准（从真实样本反推）
├── data/                     # 文体基线、23+ 条模式、115 项审计、本地排序模型
├── scripts/                  # 35 个脚本：策略、生成、体检、送检、门禁
├── references/               # 文体细则、句式库、检测器机制
├── tests/                    # 离线回归
└── RELEASE-MANIFEST.json     # 发布包逐文件哈希
```

## 许可

MIT。见 [LICENSE](LICENSE)。
