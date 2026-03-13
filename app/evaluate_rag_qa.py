"""Evaluate retrieval quality for a Chinese QA set over local RAG index."""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import faiss  # type: ignore
import numpy as np

from run_vector_rag_pipeline import (  # type: ignore
    build_chinese_answer,
    prepare_query_for_retrieval,
)

_RERANKER_CACHE: dict[str, Any] = {}
ANSWER_CITATION_RE = re.compile(r"[（(]\s*来源[:：][^()\n]+?[）)]")


@dataclass
class HitRecord:
    rank: int
    score: float
    source_file: str
    source_name: str
    page: int
    paragraph: int
    text: str
    vector_score: float | None = None
    rerank_score: float | None = None


def is_noisy_answer(text: str) -> bool:
    body = ANSWER_CITATION_RE.sub("", text)
    if re.search(r"[.-]\d{2,3}", body):
        return True
    if "区域咨询组" in body or "检索增强生成" in body:
        return True
    return False


def _get_reranker(model_name: str) -> Any:
    if model_name not in _RERANKER_CACHE:
        from sentence_transformers import CrossEncoder  # type: ignore

        _RERANKER_CACHE[model_name] = CrossEncoder(model_name)
    return _RERANKER_CACHE[model_name]


def l2_normalize(x: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(x, axis=1, keepdims=True) + 1e-12
    return x / norms


def encode_queries(texts: list[str], model_name: str) -> np.ndarray:
    from sentence_transformers import SentenceTransformer  # type: ignore

    model = SentenceTransformer(model_name)
    vecs = model.encode(
        texts,
        batch_size=16,
        show_progress_bar=False,
        convert_to_numpy=True,
        normalize_embeddings=False,
    )
    return vecs.astype(np.float32)


def search_topk(
    index: faiss.IndexFlatIP,
    query_vec: np.ndarray,
    chunks: list[dict[str, Any]],
    top_k: int,
) -> list[HitRecord]:
    q = l2_normalize(query_vec.reshape(1, -1).astype(np.float32))
    scores, ids = index.search(q, top_k)
    results: list[HitRecord] = []
    for rank, (score, idx) in enumerate(zip(scores[0].tolist(), ids[0].tolist()), start=1):
        if idx < 0 or idx >= len(chunks):
            continue
        item = chunks[idx]
        src = str(item.get("source_file", ""))
        results.append(
            HitRecord(
                rank=rank,
                score=float(score),
                source_file=src,
                source_name=Path(src).name,
                page=int(item.get("page", 0) or 0),
                paragraph=int(item.get("paragraph", 0) or 0),
                text=str(item.get("text", "")),
                vector_score=float(score),
                rerank_score=None,
            )
        )
    return results


def minmax_normalize(values: list[float]) -> list[float]:
    if not values:
        return []
    vmin = min(values)
    vmax = max(values)
    if abs(vmax - vmin) < 1e-12:
        return [0.0 for _ in values]
    return [(v - vmin) / (vmax - vmin) for v in values]


def rerank_hits(
    query: str,
    hits: list[HitRecord],
    rerank_model: str,
    top_k: int,
) -> list[HitRecord]:
    reranker = _get_reranker(rerank_model)
    if not hits:
        return []
    pairs = [(query, h.text) for h in hits]
    rerank_scores = np.asarray(reranker.predict(pairs), dtype=np.float32).reshape(-1)
    merged: list[tuple[float, float, HitRecord]] = []
    for hit, rerank_score in zip(hits, rerank_scores.tolist()):
        vector_score = float(hit.vector_score if hit.vector_score is not None else hit.score)
        merged.append((float(rerank_score), vector_score, hit))
    merged.sort(key=lambda x: (x[0], x[1]), reverse=True)

    reranked: list[HitRecord] = []
    for rank, (rerank_score, vector_score, hit) in enumerate(merged[:top_k], start=1):
        reranked.append(
            HitRecord(
                rank=rank,
                score=rerank_score,
                source_file=hit.source_file,
                source_name=hit.source_name,
                page=hit.page,
                paragraph=hit.paragraph,
                text=hit.text,
                vector_score=vector_score,
                rerank_score=rerank_score,
            )
        )
    return reranked


def blend_rerank_hits(
    query: str,
    hits: list[HitRecord],
    rerank_model: str,
    top_k: int,
    blend_alpha: float,
) -> list[HitRecord]:
    reranker = _get_reranker(rerank_model)
    if not hits:
        return []

    alpha = max(0.0, min(1.0, float(blend_alpha)))
    pairs = [(query, h.text) for h in hits]
    rerank_raw = np.asarray(reranker.predict(pairs), dtype=np.float32).reshape(-1).tolist()
    vector_raw = [float(h.vector_score if h.vector_score is not None else h.score) for h in hits]

    rerank_norm = minmax_normalize(rerank_raw)
    vector_norm = minmax_normalize(vector_raw)

    merged: list[tuple[float, float, float, HitRecord]] = []
    for hit, vec_raw, rer_raw, vec_n, rer_n in zip(
        hits, vector_raw, rerank_raw, vector_norm, rerank_norm
    ):
        blend_score = alpha * vec_n + (1.0 - alpha) * rer_n
        merged.append((blend_score, rer_raw, vec_raw, hit))
    merged.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)

    blended: list[HitRecord] = []
    for rank, (blend_score, rer_raw, vec_raw, hit) in enumerate(merged[:top_k], start=1):
        blended.append(
            HitRecord(
                rank=rank,
                score=blend_score,
                source_file=hit.source_file,
                source_name=hit.source_name,
                page=hit.page,
                paragraph=hit.paragraph,
                text=hit.text,
                vector_score=vec_raw,
                rerank_score=rer_raw,
            )
        )
    return blended


def rank_first_expected(hits: list[HitRecord], expected: set[str]) -> int | None:
    for item in hits:
        if item.source_name in expected:
            return item.rank
    return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--questions-file",
        default="e:/project-weekly/rag_project/experiments/evaluation/evaluation_questions_zh.json",
    )
    parser.add_argument(
        "--index-file",
        default="e:/project-weekly/rag_project/vector_store/faiss/index.faiss",
    )
    parser.add_argument(
        "--metadata-file",
        default="e:/project-weekly/rag_project/vector_store/faiss/metadata.jsonl",
    )
    parser.add_argument(
        "--output-dir",
        default="e:/project-weekly/rag_project/experiments/evaluation",
    )
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--candidate-top-k", type=int, default=8)
    parser.add_argument(
        "--embed-model",
        default="sentence-transformers/all-MiniLM-L6-v2",
    )
    parser.add_argument(
        "--zh-to-en-model",
        default="Helsinki-NLP/opus-mt-zh-en",
    )
    parser.add_argument(
        "--en-to-zh-model",
        default="Helsinki-NLP/opus-mt-en-zh",
    )
    parser.add_argument(
        "--rerank-model",
        default="cross-encoder/ms-marco-MiniLM-L-6-v2",
    )
    parser.add_argument(
        "--disable-rerank",
        action="store_true",
    )
    parser.add_argument(
        "--blend-scores",
        action="store_true",
    )
    parser.add_argument(
        "--blend-alpha",
        type=float,
        default=0.7,
    )
    args = parser.parse_args()

    questions_path = Path(args.questions_file)
    index_path = Path(args.index_file)
    metadata_path = Path(args.metadata_file)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if not questions_path.exists():
        raise FileNotFoundError(f"questions file not found: {questions_path}")
    if not index_path.exists():
        raise FileNotFoundError(f"index file not found: {index_path}")
    if not metadata_path.exists():
        raise FileNotFoundError(f"metadata file not found: {metadata_path}")

    questions = json.loads(questions_path.read_text(encoding="utf-8"))
    chunks = [
        json.loads(line)
        for line in metadata_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    index = faiss.read_index(str(index_path))

    retrieval_queries: list[str] = []
    retrieval_notes: list[str] = []
    for q in questions:
        query = str(q.get("question_zh", ""))
        rq, note = prepare_query_for_retrieval(query, args.zh_to_en_model)
        retrieval_queries.append(rq)
        retrieval_notes.append(note)

    query_vecs = encode_queries(retrieval_queries, args.embed_model)

    results: list[dict[str, Any]] = []
    hit1 = 0
    hit3 = 0
    hit5 = 0
    mrr_sum = 0.0
    candidate_top_k = max(int(args.top_k), int(args.candidate_top_k))
    rerank_applied_questions = 0
    rerank_fallback_questions = 0
    rerank_last_error = ""
    answer_total_chars = 0
    answer_note_count = 0
    answer_fallback_count = 0
    answer_noisy_count = 0

    for q, rq, note, qv in zip(questions, retrieval_queries, retrieval_notes, query_vecs):
        qid = str(q.get("question_id", ""))
        qzh = str(q.get("question_zh", ""))
        intent = str(q.get("intent", ""))
        expected_sources = [str(x) for x in q.get("expected_sources", [])]
        expected_set = set(expected_sources)

        candidate_hits = search_topk(index, qv, chunks, candidate_top_k)
        rerank_note = ""
        if args.disable_rerank:
            hits = candidate_hits[: args.top_k]
            retrieval_stage = "vector_only_flag"
        else:
            try:
                if args.blend_scores:
                    hits = blend_rerank_hits(
                        rq,
                        candidate_hits,
                        args.rerank_model,
                        args.top_k,
                        args.blend_alpha,
                    )
                    retrieval_stage = "two_stage_blend"
                else:
                    hits = rerank_hits(rq, candidate_hits, args.rerank_model, args.top_k)
                    retrieval_stage = "two_stage_rerank"
                rerank_applied_questions += 1
            except Exception as exc:
                hits = candidate_hits[: args.top_k]
                retrieval_stage = "vector_fallback_after_rerank_error"
                rerank_note = repr(exc)
                rerank_last_error = rerank_note
                rerank_fallback_questions += 1
        rank_expected = rank_first_expected(hits, expected_set)

        q_hit1 = rank_expected == 1
        q_hit3 = rank_expected is not None and rank_expected <= 3
        q_hit5 = rank_expected is not None and rank_expected <= 5
        if q_hit1:
            hit1 += 1
        if q_hit3:
            hit3 += 1
        if q_hit5:
            hit5 += 1
        if rank_expected is not None:
            mrr_sum += 1.0 / float(rank_expected)

        top_for_answer = [(h.score, h) for h in hits]
        chinese_answer, answer_note = build_chinese_answer(
            qzh,
            [
                (
                    score,
                    type(
                        "ChunkObj",
                        (),
                        {
                            "chunk_id": i,
                            "source_file": hr.source_file,
                            "source_type": "pdf",
                            "page": hr.page,
                            "paragraph": hr.paragraph,
                            "text": hr.text,
                        },
                    )(),
                )
                for i, (score, hr) in enumerate(top_for_answer)
            ],
            args.en_to_zh_model,
        )
        answer_total_chars += len(chinese_answer)
        if answer_note:
            answer_note_count += 1
        if "未完成自动翻译" in chinese_answer or "translation_failed" in answer_note:
            answer_fallback_count += 1
        if is_noisy_answer(chinese_answer):
            answer_noisy_count += 1

        results.append(
            {
                "question_id": qid,
                "intent": intent,
                "question_zh": qzh,
                "query_for_retrieval": rq,
                "query_translation_note": note,
                "retrieval_stage": retrieval_stage,
                "candidate_top_k": candidate_top_k,
                "expected_sources": expected_sources,
                "rank_first_expected": rank_expected,
                "hit_at_1": q_hit1,
                "hit_at_3": q_hit3,
                "hit_at_5": q_hit5,
                "chinese_answer": chinese_answer,
                "answer_note": answer_note,
                "rerank_note": rerank_note,
                "top_hits": [
                    {
                        "rank": h.rank,
                        "score": h.score,
                        "vector_score": h.vector_score,
                        "rerank_score": h.rerank_score,
                        "source_name": h.source_name,
                        "source_file": h.source_file,
                        "page": h.page,
                        "paragraph": h.paragraph,
                        "text": h.text[:700],
                    }
                    for h in hits
                ],
            }
        )

    n = max(1, len(results))
    if args.disable_rerank:
        retrieval_mode = "vector_only_flag"
    elif rerank_fallback_questions > 0:
        if args.blend_scores:
            retrieval_mode = "two_stage_blend_with_fallback"
        else:
            retrieval_mode = "two_stage_rerank_with_fallback"
    else:
        if args.blend_scores:
            retrieval_mode = "two_stage_blend"
        else:
            retrieval_mode = "two_stage_rerank"
    summary = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "question_count": len(results),
        "top_k": args.top_k,
        "candidate_top_k": candidate_top_k,
        "retrieval_mode": retrieval_mode,
        "rerank_model": args.rerank_model,
        "blend_scores": bool(args.blend_scores),
        "blend_alpha": float(args.blend_alpha),
        "rerank_applied_questions": rerank_applied_questions,
        "rerank_fallback_questions": rerank_fallback_questions,
        "embed_model": args.embed_model,
        "hit_at_1": hit1 / n,
        "hit_at_3": hit3 / n,
        "hit_at_5": hit5 / n,
        "mrr_at_5": mrr_sum / n,
        "avg_answer_chars": answer_total_chars / n,
        "answer_note_count": answer_note_count,
        "answer_fallback_count": answer_fallback_count,
        "answer_noisy_count": answer_noisy_count,
        "index_file": str(index_path),
        "metadata_file": str(metadata_path),
        "questions_file": str(questions_path),
    }
    if rerank_last_error:
        summary["rerank_last_error"] = rerank_last_error

    results_path = output_dir / "rag_eval_results.json"
    report_path = output_dir / "rag_eval_report.md"
    results_path.write_text(
        json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    lines = [
        "# RAG Evaluation Report",
        "",
        f"- generated_at: {summary['generated_at']}",
        f"- question_count: `{summary['question_count']}`",
        f"- top_k: `{summary['top_k']}`",
        f"- candidate_top_k: `{summary['candidate_top_k']}`",
        f"- retrieval_mode: `{summary['retrieval_mode']}`",
        f"- rerank_model: `{summary['rerank_model']}`",
        f"- blend_scores: `{summary['blend_scores']}`",
        f"- blend_alpha: `{summary['blend_alpha']}`",
        f"- hit@1: `{summary['hit_at_1']:.4f}`",
        f"- hit@3: `{summary['hit_at_3']:.4f}`",
        f"- hit@5: `{summary['hit_at_5']:.4f}`",
        f"- mrr@5: `{summary['mrr_at_5']:.4f}`",
        f"- avg_answer_chars: `{summary['avg_answer_chars']:.1f}`",
        f"- answer_note_count: `{summary['answer_note_count']}`",
        f"- answer_fallback_count: `{summary['answer_fallback_count']}`",
        f"- answer_noisy_count: `{summary['answer_noisy_count']}`",
        f"- rerank_applied_questions: `{summary['rerank_applied_questions']}`",
        f"- rerank_fallback_questions: `{summary['rerank_fallback_questions']}`",
        f"- questions_file: `{questions_path}`",
        f"- index_file: `{index_path}`",
        f"- metadata_file: `{metadata_path}`",
        "",
    ]
    if "rerank_last_error" in summary:
        lines.append(f"- rerank_last_error: `{summary['rerank_last_error']}`")
        lines.append("")

    for item in results:
        lines.append(f"## {item['question_id']} - {item['intent']}")
        lines.append(f"- question_zh: `{item['question_zh']}`")
        lines.append(f"- query_for_retrieval: `{item['query_for_retrieval']}`")
        lines.append(f"- retrieval_stage: `{item['retrieval_stage']}`")
        lines.append(f"- expected_sources: `{', '.join(item['expected_sources'])}`")
        lines.append(f"- rank_first_expected: `{item['rank_first_expected']}`")
        lines.append(f"- hit@1/hit@3/hit@5: `{item['hit_at_1']}/{item['hit_at_3']}/{item['hit_at_5']}`")
        if item.get("rerank_note"):
            lines.append(f"- rerank_note: `{item['rerank_note']}`")
        lines.append("")
        lines.append("### Chinese Answer")
        lines.append(item["chinese_answer"].strip())
        lines.append("")
        lines.append("### Top Evidence")
        for hit in item["top_hits"][:3]:
            extra = ""
            if hit.get("vector_score") is not None:
                extra += f", vector `{float(hit['vector_score']):.4f}`"
            if hit.get("rerank_score") is not None:
                extra += f", rerank `{float(hit['rerank_score']):.4f}`"
            lines.append(
                f"- Top {hit['rank']}: `{hit['source_name']}` page `{hit['page']}` para `{hit['paragraph']}` score `{hit['score']:.4f}`{extra}"
            )
        lines.append("")

    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("RAG evaluation completed")
    print(f"- questions: {len(results)}")
    print(f"- hit@1: {summary['hit_at_1']:.4f}")
    print(f"- hit@3: {summary['hit_at_3']:.4f}")
    print(f"- hit@5: {summary['hit_at_5']:.4f}")
    print(f"- mrr@5: {summary['mrr_at_5']:.4f}")
    print(f"- retrieval_mode: {summary['retrieval_mode']}")
    if summary["blend_scores"]:
        print(f"- blend_alpha: {summary['blend_alpha']:.2f}")
    print(f"- report: {report_path}")
    print(f"- results_json: {results_path}")


if __name__ == "__main__":
    main()

