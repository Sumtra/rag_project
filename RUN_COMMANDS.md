# RAG 项目 RUN_COMMANDS

## 1. 使用规则
- 所有命令在 `e:\project-weekly\rag_project` 执行。
- 日志统一落在 `outputs/demo/`。
- 基线产物与评测产物统一落在 `experiments/`。

## 2. 基础检查与最小链路
### 2.1 环境检查
```powershell
python app\env_check_rag.py
```
- 产物：`experiments/baseline/env_report_rag.json`

### 2.2 分块预览
```powershell
python app\build_chunk_preview.py --docs-dir e:\project-weekly\rag_project\docs\source_docs --output-dir e:\project-weekly\rag_project\experiments\baseline --chunk-size 500 --chunk-overlap 100
```
- 产物：
  - `experiments/baseline/chunks_v1.jsonl`
  - `experiments/baseline/chunk_summary.md`

### 2.3 一键基础链路
```powershell
powershell -ExecutionPolicy Bypass -File scripts\run_rag_bootstrap.ps1
```
- 日志：
  - `outputs/demo/rag_env_check.log`
  - `outputs/demo/rag_chunk_build.log`
  - `outputs/demo/rag_keyword_retrieval.log`
  - `outputs/demo/rag_streamlit_check.log`

## 3. 向量检索主链路
### 3.1 一键执行
```powershell
powershell -ExecutionPolicy Bypass -File scripts\run_rag_vector_pipeline.ps1
```
- 核心脚本：`app/run_vector_rag_pipeline.py`
- 主线参数：`two_stage_blend + candidate_top_k=8 + top_k=5 + blend_alpha=0.7`
- 产物：
  - `outputs/demo/rag_vector_pipeline.log`
  - `experiments/baseline/rag_vector_summary.md`
  - `experiments/baseline/rag_query_result.md`
  - `vector_store/faiss/index.faiss`
  - `vector_store/faiss/metadata.jsonl`

## 4. 主线评测
### 4.1 一键评测（10题）
```powershell
powershell -ExecutionPolicy Bypass -File scripts\run_rag_eval.ps1
```
- 核心脚本：`app/evaluate_rag_qa.py`
- 输入：
  - `experiments/evaluation/evaluation_questions_zh.json`
  - `vector_store/faiss/index.faiss`
  - `vector_store/faiss/metadata.jsonl`
- 输出：
  - `outputs/demo/rag_eval.log`
  - `experiments/evaluation/rag_eval_results.json`
  - `experiments/evaluation/rag_eval_report.md`

## 5. 回答级质量评测
### 5.1 一键评测
```powershell
powershell -ExecutionPolicy Bypass -File scripts\run_rag_answer_quality_eval.ps1
```
- 核心脚本：`app/evaluate_rag_answer_quality.py`
- 输入：`experiments/evaluation/rag_eval_results.json`
- 输出：
  - `outputs/demo/rag_answer_quality.log`
  - `experiments/evaluation/answer_quality_results.json`
  - `experiments/evaluation/answer_quality_report.md`
