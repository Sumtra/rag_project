# RAG 项目 STAGE_PROGRESS

## 1. 实验目标
- 完成本地知识库 RAG 端到端链路。
- 从可运行推进到可评测、可解释、可展示。
- 保留对照实验与指标证据，支持复盘。

## 2. 当前主线设置
- 检索模式：`two_stage_blend`
- 参数：`candidate_top_k=8, top_k=5, blend_alpha=0.7`
- 文档规模：`source_docs=18`
- 建库规模：`text_unit_count=428, chunk_count=3343`

## 3. 检索结果矩阵（10题）
| 配置 | candidate_top_k | hit@1 | hit@3 | hit@5 | mrr@5 | 结论 |
|---|---:|---:|---:|---:|---:|---|
| vector_only（早期） | 20 | 0.7000 | 0.8000 | 0.9000 | 0.7700 | 可用基线 |
| two_stage_rerank（ms-marco，早期） | 20 | 0.6000 | 0.8000 | 0.9000 | 0.7250 | 明显退化 |
| two_stage_rerank（ms-marco@8） | 8 | 0.6000 | 0.9000 | 0.9000 | 0.7333 | 仍不理想 |
| vector_only（v2） | 8 | 0.8000 | 0.9000 | 1.0000 | 0.8700 | 强基线 |
| two_stage_rerank（v2） | 8 | 0.7000 | 1.0000 | 1.0000 | 0.8333 | 命中深度提升，top1一般 |
| two_stage_blend（alpha=0.8） | 8 | 0.8000 | 0.9000 | 1.0000 | 0.8750 | 接近最优 |
| two_stage_blend（alpha=0.7） | 8 | 0.8000 | 1.0000 | 1.0000 | 0.8833 | 当前主线最优 |

## 4. 回答质量结果
- `avg_answer_chars=431.2`
- `answer_note_count=0`
- `answer_fallback_count=0`
- `answer_noisy_count=0`
- `clean_answer_ratio=1.0000`
- `uncited_claim_line_ratio=0.0000`
- `noisy_line_ratio=0.0000`
- `answer_with_source_mismatch_ratio=0.0000`
- `faithful_proxy_answer_ratio=0.5000`
- `low_support_line_ratio=0.5000`
- `anchor_token_match_ratio=0.6000`

## 5. 当前结论
- 检索侧：blend 主线稳定优于 rerank-only。
- 回答侧：噪声与引用一致性已控制，但证据支撑强度仍有提升空间。

## 6. 关键产物
- 主线检索评测：`experiments/evaluation/rag_eval_results.json`
- 回答质量评测：`experiments/evaluation/answer_quality_results.json`
- 向量索引：`vector_store/faiss/`
- 运行日志：`outputs/demo/`
