# 知识库自动统计

这是从 `data/cases.jsonl` 算出来的，不是我写的。

> 本区块由 `python scripts/kb.py render` 生成，**不要手改**。
> 手改会被 `kb.py check` 发现。要改等级，改数据（`kb.py record`），不要改这里。

<!-- snapshot-at: 2026-11-19T16:45:51.469917 -->
**数据截止**：2026-11-19 16:45　**送检** 84 次　**独立稿子** 35 篇　**半衰期** 90 天

计数口径：**按稿子（doc）算，不按送检次数算。** 同一篇改十次送十次是 1 个样本、10 次观测。来源不完整的日志不计独立稿子等级。
等级仅描述已有样本证据，不保证新稿、其他文体或其他检测器的结果；检测分数不等于写作质量。

| 文体 | 稿子 | 送检 | 有效稿 | 通过 | 等级 | 依据 |
|---|---|---|---|---|---|---|
| narrative | 10 | 28 | 9.79 | 6 | **A(单样本)** | 仅 2 篇有对照通过，量级与泛化未知 |
| fiction | 0 | 0 | – | 0 | **C** | 零实测 |
| explainer | 12 | 32 | 11.89 | 4 | **A** | 12 篇稿子，4 篇通过（含前后对照），仅代表样本证据 |
| tutorial | 4 | 12 | 3.95 | 0 | **B** | 有降幅（最好 54.0 点），未通过 |
| opinion | 3 | 4 | 2.95 | 1 | **A(一次成型·单篇)** | 仅 1 篇通过，没有充分回溯验证 |
| report | 0 | 0 | – | 0 | **C** | 零实测 |
| marketing | 1 | 3 | 0.98 | 0 | **B** | 有降幅（最好 45.3 点），未通过 |
| news | 0 | 0 | – | 0 | **C** | 零实测 |
| academic | 0 | 0 | – | 0 | **C** | 零实测 |
| speech | 0 | 0 | – | 0 | **C** | 零实测 |
| review | 1 | 1 | 0.98 | 0 | **失败** | 按配方做过，1 篇全未通过 |
| correspondence | 0 | 0 | – | 0 | **C** | 零实测 |
| custom | 0 | 0 | – | 0 | **C** | 零实测 |

**按生成方式**

| 方式 | 稿子 | 送检 | 有效稿 | 通过 | 等级 |
|---|---|---|---|---|---|
| one_shot | 24 | 26 | 23.56 | 6 | A(一次成型) |
| iteration | 22 | 54 | 21.62 | 5 | A |
| skeleton_rebuild | 2 | 3 | 1.97 | 1 | A(单样本) |
| backtranslate | 1 | 1 | 0.97 | 0 | B |

**算子胜率**（贝叶斯平滑：先验 0.5，虚拟样本 4 条。样本少时自动向 50% 收缩）

| 算子 | 记录 | 有效试验 | 胜率 |
|---|---|---|---|
| `longform_recipe` | 2 | 1.91 | 66% |
| `corpus_v1` | 1 | 1.00 | 60% |
| `path260_v3` | 1 | 1.00 | 60% |
| `path260_v2` | 1 | 1.00 | 60% |
| `eol_v7` | 1 | 1.00 | 60% |
| `compose_v2` | 1 | 0.99 | 60% |
| `checklist_all` | 1 | 0.99 | 60% |
| `voice_v7` | 1 | 0.99 | 60% |
| `genre_opinion_narrative_shell` | 1 | 0.98 | 60% |
| `critical_span_4char_restore` | 1 | 0.98 | 60% |
| `skeleton_rebuild+eval_to_detail` | 1 | 0.98 | 60% |
| `span_to_scene` | 1 | 0.96 | 60% |
| `drop_tail_sentence` | 1 | 0.96 | 40% |
| `drop_paragraph` | 1 | 0.96 | 40% |
| `variant_sampling` | 1 | 0.96 | 40% |
| `semantic_rewrite_whole` | 1 | 0.96 | 40% |
| `narrative_chronicle` | 1 | 0.96 | 40% |
| `narrative_shell_misuse` | 1 | 0.96 | 40% |
| `genre_explainer` | 1 | 0.97 | 40% |
| `genre_explainer_short` | 1 | 0.97 | 40% |
| `backtranslate_ja` | 1 | 0.97 | 40% |
| `skeleton_rebuild` | 1 | 0.98 | 40% |
| `critical_span_4char_swing` | 1 | 0.98 | 40% |
| `genre_tutorial_pitfall` | 1 | 0.98 | 40% |
| `timeline_rewrite` | 1 | 0.98 | 40% |
| `single_scene_compress` | 1 | 0.98 | 40% |
| `v2_marketing_function_intro` | 1 | 0.98 | 40% |
| `promo-editorial-v2-20261117` | 1 | 0.98 | 40% |
| `promo-editorial-v3-20261117` | 1 | 0.98 | 40% |
| `crossgenre_v21_final` | 1 | 0.98 | 40% |
| `random_v22` | 1 | 0.98 | 40% |
| `scene_v24_v1` | 1 | 0.98 | 40% |
| `scene_v24_v2` | 1 | 0.98 | 40% |
| `scene_v24_v3` | 1 | 0.98 | 40% |
| `scene_v24_v4` | 1 | 0.98 | 40% |
| `scene_v24_v5` | 1 | 0.98 | 40% |
| `scene_v24_v6` | 1 | 0.98 | 40% |
| `gate_rule_v1` | 1 | 0.98 | 40% |
| `e3_scale` | 1 | 0.99 | 40% |
| `e4_quotes` | 1 | 0.99 | 40% |
| `e5_qr` | 1 | 0.99 | 40% |
| `e6_static` | 1 | 0.99 | 40% |
| `e7_allquoted` | 1 | 0.99 | 40% |
| `e8_v5` | 1 | 0.99 | 40% |
| `gate_rule_v2` | 1 | 0.99 | 40% |
| `investigate_body` | 1 | 0.99 | 40% |
| `investigate_body_v1` | 1 | 0.99 | 40% |
| `investigate_body_v2` | 1 | 0.99 | 40% |
| `investigate_body_v3` | 1 | 0.99 | 40% |
| `pipeline_r1` | 1 | 0.99 | 40% |
| `pipeline_r2` | 1 | 0.99 | 40% |
| `fabricated_v2` | 1 | 0.99 | 40% |
| `fabricated_v3` | 1 | 0.99 | 40% |
| `fabricated_v4` | 1 | 0.99 | 40% |
| `voice_v5` | 1 | 0.99 | 40% |
| `voice_v6` | 1 | 0.99 | 40% |
| `explainer_v1` | 1 | 0.99 | 40% |
| `explainer_v2` | 1 | 0.99 | 40% |
| `tutorial_v1` | 1 | 0.99 | 40% |
| `tutorial_v2` | 1 | 0.99 | 40% |
| `rename_v1` | 1 | 0.99 | 40% |
| `rename_v2` | 1 | 0.99 | 40% |
| `rename_v3` | 1 | 0.99 | 40% |
| `rename_v4` | 1 | 0.99 | 40% |
| `rmdirs_v1` | 1 | 0.99 | 40% |
| `rmdirs_v2` | 1 | 0.99 | 40% |
| `rmdirs_v3` | 1 | 0.99 | 40% |
| `judgment_v1` | 1 | 0.99 | 40% |
| `letter_v1` | 1 | 0.99 | 40% |
| `eol_v1` | 1 | 0.99 | 40% |
| `eol_v2` | 1 | 0.99 | 40% |
| `eol_v3` | 1 | 0.99 | 40% |
| `eol_v4` | 1 | 0.99 | 40% |
| `eol_v5` | 1 | 0.99 | 40% |
| `eol_v6` | 1 | 1.00 | 40% |
| `path260_v1` | 1 | 1.00 | 40% |
| `crossgenre_v21` | 2 | 1.97 | 34% |
| `positioning_v23` | 2 | 1.97 | 34% |
| `v2.7.0_rules` | 3 | 2.95 | 29% |

