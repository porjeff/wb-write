# 禁用词表（AI 高频词及替换方案）

来源：stop-slop-zh（140+ 中文条目）、blader/humanizer、conorbronsdon/avoid-ai-writing 的 43 条替换表、HumanAI 多语种 burned words。改写时先查此表，替换需结合上下文，不要机械套用。

**证据状态（2026-11-16 标注）**：本表全部条目来自上述外部项目，**没有一条经过本机朱雀的前后对照验证**。已实测的部分只证明了反方向——"套话必挂"这个推论被 e79/e80 否掉了（时间外推对失败样本召回 0/3）。所以这张表的用法是**发现可疑词**，不是**判定标准**：命中不等于该改，不命中也不等于没问题。

## 使用前提（误杀纪律）

1. **不是见词就杀**：同一词全文出现 ≥3 次才系统性替换；出现 1–2 次且自然的不动。
2. **语境优先**：技术文档里"粒度""链路"、公文里"抓手""闭环"可能是正常行话。判断标准是换成大白话后信息是否丢失。
3. **替换后做朗读测试**：替换词要像那个作者会说的话，不能像另一个 AI 的替换词库。
4. **引号内的引用不算**：引用他人原话或举例说明时不改。

## 场景豁免表

| 词 | 豁免场景 | 原因 |
|---|---|---|
| 抓手、闭环、对标、落地、赋能 | 公文、政务材料 | 体制内规范用语，改掉反而不专业 |
| 颗粒度、链路、埋点、灰度 | 技术文档、产品文档 | 术语有精确含义 |
| 生态、矩阵、势能 | 商业分析、投资材料 | 行业通用表达 |
| 显著、一定程度上、可能 | 论文、研究报告 | 学术准确性要求，不是 AI 腔 |
| 推进、落实、部署 | 公文、周报 | 正式语体正常用词 |

## 中文高频 AI 词

| AI 词 | 替换方向 |
|---|---|
| 赋能 | 帮助、让……能做到、给……装上了 |
| 抓手 | 方法、切入点、靠什么做 |
| 闭环 | 走完全流程、从头跟到尾 |
| 底层逻辑 | 根本原因、到底是怎么回事 |
| 颗粒度 | 细节程度、粒度（技术语境可保留） |
| 对标 | 参照、学……的做法 |
| 沉淀 | 积累、留下 |
| 拉齐 | 对齐、统一下 |
| 抓取/触达 | 拿到、送到（用户面前） |
| 心智 | 印象、怎么想 |
| 链路 | 流程、路径 |
| 组合拳 | 一套做法、几招配合 |
| 护城河 | 别人难抄的优势（口语）／竞争优势（正式） |
| 顶层设计 | 整体规划 |
| 落地 | 实施、做起来、用上 |
| 深入探讨/深度剖析 | 仔细研究、掰开讲 |
| 至关重要/举足轻重 | 很关键、离不开 |
| 显著提升 | 明显提高、涨了X%（有数字用数字） |
| 值得注意的是 | 删除，直接说 |
| 不可否认 | 删除 |
| 综上所述/总而言之 | 删除或"总的来说"（口语语境） |
| 由此可见 | 所以、这样看来 |
| 与此同时 | 同时、另外 |
| 首先/其次/再次/最后 | 打散，改用自然过渡 |
| 一方面……另一方面…… | 拆成两句，或用"不过""而"转折 |
| 随着……的不断发展 | 删除，直接从事实开始 |
| 在……的背景下 | 删除或具体化背景 |
| 众所周知 | 删除 |
| 毋庸置疑 | 删除 |
| 为……奠定了坚实基础 | 删除，说清实际成果 |
| 迈上新台阶/翻开新篇章 | 删除 |
| 助力 | 帮、推动 |
| 提质增效 | 说清具体提高了什么 |
| 精细化运营 | 把运营做细（或具体描述做法） |
| 快速响应 | 响应快、很快处理 |
| 全面提升/全方位 | 说清具体哪些方面 |
| 打造（产品/品牌） | 做、推出、开发 |
| 构建……体系 | 搭建、建立起 |
| 引领/驱动 | 带动、推动 |
| 融合创新 | 说清到底做了什么新组合 |
| 场景化 | 分场景、按使用场合 |
| 一站式 | 一次搞定、全包含 |
| 智能化 | 用AI自动做（说清是什么自动了） |
| 数字化转型 | 说清具体改了什么流程 |
| 赋予……新的内涵 | 说清新在哪里 |
| 不仅……更…… / 既……又…… | 拆句直述 |
| 值得一提的是 | 删除 |
| 正如……所言 | 保留真实引用，删装饰性引用 |
| 探索……的无限可能 | 删除或说清具体在做什么 |

## 空洞加强词（直接删或量化）

极大地、显著地、真正地、彻底、根本上、必然、势必、无疑、毫无疑问、完全、十分、极为、极其、充分、深入、全面、有效（"有效提升"→说提升了多少）

处理：删掉后句子是否还成立？成立就删。要保留强度就给出量化依据。

## 假施动搭配（stop-slop 规则）

这些搭配的共同问题：无生命事物在做人才能做的动作。改写时把动作落到人（谁做的）或改成状态描述（是什么样）。

| AI 写法 | 问题 | 改法 |
|---|---|---|
| 问题得到了解决 | 问题不会自己解决 | 我们修了它／补丁上线后不再复现 |
| 投诉变成了改进 | 投诉不会变 | 团队照投诉改了三个版本 |
| 数据说明了一切 | 数据不会说话 | 留存从23%掉到11% |
| 市场给出了答案 | 市场不是人 | 客户用脚投票，续费掉了15个点 |
| 焦虑在团队里蔓延 | 焦虑不会蔓延 | 连着两周没人提新方案 |
| 共识正在形成 | 共识不会自己形成 | 三方开会当场定了口径 |
| 时间证明了一切 | 时间不会证明 | 一年后回看，判断对了 |
| 趋势表明…… | 趋势不是主体 | 过去三年这个数一直在涨 |
| 需求推动创新 | 需求不是推动者 | 客户天天催，才有了这个功能 |
| 技术改变了行业 | 技术不是施动者 | 一批小厂用上了自动化，报价压了三成 |
| 决定浮出水面 | 决定不会浮 | 周五开会拍的板 |

## 英文高频 AI 词

| AI 词 | 替换 |
|---|---|
| delve into | dig into, look at, explore |
| leverage | use |
| utilize | use |
| robust | solid, strong, proven |
| comprehensive | thorough, full, complete |
| streamline | simplify, cut down |
| facilitate | help, enable |
| furthermore / moreover | plus, also, or drop it |
| in order to | to |
| it is important to note | (delete) |
| at the end of the day | (delete or rephrase) |
| landscape (metaphor) | space, world, market |
| tapestry / symphony (metaphor) | (rephrase plainly) |
| navigate (metaphor) | handle, work through |
| unlock (metaphor) | make possible, open up |
| embark on a journey | start, begin |
| game-changer | big deal, real improvement |
| seamless | smooth, works without friction |
| cutting-edge | new, latest |
| harness | use, put to work |
| testament to | shows, proof that |
| beacon | (rephrase) |
| pivotal | key, important |
| thriving ecosystem | (say what's actually growing) |
| serves as / features / boasts | is / has |
| em dash (—) | comma / period / parentheses (≤1 per 300 words) |

## 英文结构性禁用（比词更致命）

- **not X but Y** 框架，含诗意变体（"isn't proof you failed, it's proof you showed up"）
- **one-line closer**："Let that sink in." "Read that again." "That's it."
- **清嗓子开场**："Here's the thing" "Here's what I find interesting" "Here's the problem though"
- **表演式强调**："I promise" "creeps in" "genuinely"
- **讲而不演**："This is genuinely hard" "This is what X actually looks like"
- **无人称辩论**：反驳一个没人提出的观点
- **false range**："from X to Y" 暗示一个并不存在的谱系
