# RAG 项目 README

## 1. 项目定位
本项目面向本地知识库问答场景，构建了从文档入库、向量检索、两阶段重排到中文回答与自动评测的完整 RAG 管线，重点是可追溯证据与可复现实验。

## 2. 当前状态
- 开发阶段已完成，当前仓库进入整合展示阶段。
- 主线配置收敛为 `two_stage_blend (alpha=0.7, candidate_top_k=8, top_k=5)`。
- 文档与脚本命名已统一，不再使用 `day` 叙事。

## 3. 目录结构
```text
rag_project/
├─ app/                       # 核心脚本（建库、检索、评测）
├─ docs/
│  ├─ source_docs/            # 知识库原始文档
│  └─ processed_docs/         # 处理后文档（如有）
├─ scripts/                   # 一键执行脚本
├─ experiments/
│  ├─ baseline/               # 基础链路产物
│  └─ evaluation/             # 主线评测与回答质量评测
├─ vector_store/faiss/        # FAISS 索引与元数据
├─ outputs/                   # 运行日志
├─ repo_raw/langchain/        # 第三方源码镜像（不在本次整合改动范围）
├─ README.md
├─ RUN_COMMANDS.md
└─ STAGE_PROGRESS.md
```

## 4. 主线结果
- 检索主线：
  - `hit@1=0.8000`
  - `hit@3=1.0000`
  - `hit@5=1.0000`
  - `mrr@5=0.8833`
- 回答质量：
  - `answer_noisy_count=0`
  - `clean_answer_ratio=1.0000`
  - `noisy_line_ratio=0.0000`
  - `faithful_proxy_answer_ratio=0.5000`
  - `low_support_line_ratio=0.5000`

## 5. 文档导航
- 命令手册：`RUN_COMMANDS.md`
- 结果总表：`STAGE_PROGRESS.md`
