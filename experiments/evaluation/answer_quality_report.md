# RAG Answer Quality Report

- generated_at: 2026-03-13T16:41:40
- question_count: `10`
- source_eval_file: `E:\project-weekly\rag_project\experiments\evaluation\rag_eval_results.json`
- retrieval_hit@1: `0.8000`
- retrieval_hit@3: `1.0000`
- retrieval_hit@5: `1.0000`
- retrieval_mrr@5: `0.8833`
- avg_answer_chars: `431.2`
- avg_claim_lines_per_answer: `3.00`
- avg_citations_per_answer: `3.00`
- uncited_claim_line_ratio: `0.0000`
- noisy_line_ratio: `0.0000`
- low_support_line_ratio: `0.5000`
- anchor_token_match_ratio: `0.6000`
- answer_with_source_mismatch_ratio: `0.0000`
- clean_answer_ratio: `1.0000`
- faithful_proxy_answer_ratio: `0.5000`

## Per Question

| question_id | chars | claims | citations | uncited | noisy | low_support | mismatch | clean | faithful_proxy |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q01 | 366 | 3 | 3 | 0 | 0 | 1 | 0 | yes | no |
| Q02 | 422 | 3 | 3 | 0 | 0 | 1 | 0 | yes | no |
| Q03 | 440 | 3 | 3 | 0 | 0 | 0 | 0 | yes | yes |
| Q04 | 455 | 3 | 3 | 0 | 0 | 1 | 0 | yes | no |
| Q05 | 432 | 3 | 3 | 0 | 0 | 1 | 0 | yes | no |
| Q06 | 426 | 3 | 3 | 0 | 0 | 0 | 0 | yes | yes |
| Q07 | 440 | 3 | 3 | 0 | 0 | 0 | 0 | yes | yes |
| Q08 | 394 | 3 | 3 | 0 | 0 | 1 | 0 | yes | no |
| Q09 | 501 | 3 | 3 | 0 | 0 | 0 | 0 | yes | yes |
| Q10 | 436 | 3 | 3 | 0 | 0 | 0 | 0 | yes | yes |


