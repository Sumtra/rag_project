"""Run a practical local RAG vector pipeline with FAISS."""

from __future__ import annotations

import argparse
import json
import pickle
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import faiss  # type: ignore
import numpy as np
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader  # type: ignore
from sklearn.feature_extraction.text import TfidfVectorizer  # type: ignore


CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_TRANSLATOR_CACHE: dict[str, Any] = {}
_RERANKER_CACHE: dict[str, Any] = {}
CITATION_RE = re.compile(r"[（(]\s*来源[:：][^()\n]+?[）)]")


@dataclass
class TextUnit:
    source_file: str
    source_type: str
    page: int
    paragraph: int
    text: str


@dataclass
class ChunkRecord:
    chunk_id: int
    source_file: str
    source_type: str
    page: int
    paragraph: int
    text: str


@dataclass
class RetrievedItem:
    final_score: float
    vector_score: float
    rerank_score: float | None
    item: ChunkRecord


def has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text))


def normalize_paragraphs(text: str) -> list[str]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n+", normalized)
    paragraphs: list[str] = []
    for block in blocks:
        merged = " ".join(line.strip() for line in block.splitlines() if line.strip())
        merged = re.sub(r"\s+", " ", merged).strip()
        if merged:
            paragraphs.append(merged)
    return paragraphs


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def read_pdf_units(path: Path) -> list[TextUnit]:
    reader = PdfReader(str(path))
    units: list[TextUnit] = []
    for page_idx, page in enumerate(reader.pages, start=1):
        page_text = page.extract_text() or ""
        paragraphs = normalize_paragraphs(page_text)
        if not paragraphs and page_text.strip():
            paragraphs = [re.sub(r"\s+", " ", page_text).strip()]
        for para_idx, para in enumerate(paragraphs, start=1):
            units.append(
                TextUnit(
                    source_file=str(path),
                    source_type="pdf",
                    page=page_idx,
                    paragraph=para_idx,
                    text=para,
                )
            )
    return units


def read_text_units(path: Path) -> list[TextUnit]:
    text = read_text(path)
    paragraphs = normalize_paragraphs(text)
    units: list[TextUnit] = []
    for para_idx, para in enumerate(paragraphs, start=1):
        units.append(
            TextUnit(
                source_file=str(path),
                source_type=path.suffix.lower().lstrip("."),
                page=1,
                paragraph=para_idx,
                text=para,
            )
        )
    return units


def collect_units(docs_dir: Path) -> list[TextUnit]:
    files = sorted(
        p for p in docs_dir.rglob("*") if p.suffix.lower() in {".txt", ".md", ".pdf"}
    )
    results: list[TextUnit] = []
    for fp in files:
        try:
            if fp.suffix.lower() == ".pdf":
                units = read_pdf_units(fp)
            else:
                units = read_text_units(fp)
        except Exception:
            continue
        for unit in units:
            if unit.text.strip():
                results.append(unit)
    return results


def build_chunks(
    units: list[TextUnit], chunk_size: int, chunk_overlap: int
) -> list[ChunkRecord]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", "。", ".", " ", ""],
    )
    chunks: list[ChunkRecord] = []
    chunk_id = 0
    for unit in units:
        pieces = splitter.split_text(unit.text)
        for piece in pieces:
            piece = piece.strip()
            if not piece:
                continue
            chunks.append(
                ChunkRecord(
                    chunk_id=chunk_id,
                    source_file=unit.source_file,
                    source_type=unit.source_type,
                    page=unit.page,
                    paragraph=unit.paragraph,
                    text=piece,
                )
            )
            chunk_id += 1
    return chunks


def l2_normalize(x: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(x, axis=1, keepdims=True) + 1e-12
    return x / norms


def embed_with_sentence_transformers(
    texts: list[str], model_name: str
) -> tuple[np.ndarray, dict[str, Any]]:
    from sentence_transformers import SentenceTransformer  # type: ignore

    model = SentenceTransformer(model_name)
    vecs = model.encode(
        texts,
        batch_size=32,
        show_progress_bar=False,
        convert_to_numpy=True,
        normalize_embeddings=False,
    )
    return vecs.astype(np.float32), {
        "backend": "sentence_transformers",
        "model": model_name,
    }


def embed_with_tfidf(texts: list[str]) -> tuple[np.ndarray, dict[str, Any], TfidfVectorizer]:
    vectorizer = TfidfVectorizer(max_features=4096)
    mat = vectorizer.fit_transform(texts)
    vecs = mat.toarray().astype(np.float32)
    return vecs, {"backend": "tfidf", "model": "TfidfVectorizer(max_features=4096)"}, vectorizer


def build_index(vectors: np.ndarray) -> faiss.IndexFlatIP:
    vecs = l2_normalize(vectors.astype(np.float32))
    index = faiss.IndexFlatIP(vecs.shape[1])
    index.add(vecs)
    return index


def query_index(
    index: faiss.IndexFlatIP, query_vec: np.ndarray, top_k: int
) -> tuple[np.ndarray, np.ndarray]:
    q = l2_normalize(query_vec.astype(np.float32))
    scores, ids = index.search(q, top_k)
    return scores[0], ids[0]


def query_index_candidates(
    index: faiss.IndexFlatIP, query_vec: np.ndarray, top_k: int
) -> list[tuple[float, int]]:
    scores, ids = query_index(index, query_vec, top_k)
    candidates: list[tuple[float, int]] = []
    for score, idx in zip(scores.tolist(), ids.tolist()):
        if idx < 0:
            continue
        candidates.append((float(score), int(idx)))
    return candidates


def _get_reranker(model_name: str) -> Any:
    if model_name not in _RERANKER_CACHE:
        from sentence_transformers import CrossEncoder  # type: ignore

        _RERANKER_CACHE[model_name] = CrossEncoder(model_name)
    return _RERANKER_CACHE[model_name]


def rank_by_vector_only(
    candidates: list[tuple[float, int]], chunks: list[ChunkRecord], top_k: int
) -> list[RetrievedItem]:
    results: list[RetrievedItem] = []
    for vector_score, idx in candidates[:top_k]:
        if idx < 0 or idx >= len(chunks):
            continue
        results.append(
            RetrievedItem(
                final_score=vector_score,
                vector_score=vector_score,
                rerank_score=None,
                item=chunks[idx],
            )
        )
    return results


def rank_by_reranker(
    query: str,
    candidates: list[tuple[float, int]],
    chunks: list[ChunkRecord],
    rerank_model: str,
    top_k: int,
) -> list[RetrievedItem]:
    reranker = _get_reranker(rerank_model)
    valid: list[tuple[float, int]] = [
        (vec_score, idx) for vec_score, idx in candidates if 0 <= idx < len(chunks)
    ]
    if not valid:
        return []
    pairs = [(query, chunks[idx].text) for _, idx in valid]
    rerank_scores = np.asarray(reranker.predict(pairs), dtype=np.float32).reshape(-1)

    merged: list[tuple[float, float, int]] = []
    for (vec_score, idx), rerank_score in zip(valid, rerank_scores.tolist()):
        merged.append((float(rerank_score), float(vec_score), idx))

    merged.sort(key=lambda x: (x[0], x[1]), reverse=True)

    results: list[RetrievedItem] = []
    for rerank_score, vector_score, idx in merged[:top_k]:
        results.append(
            RetrievedItem(
                final_score=rerank_score,
                vector_score=vector_score,
                rerank_score=rerank_score,
                item=chunks[idx],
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


def rank_by_blend(
    query: str,
    candidates: list[tuple[float, int]],
    chunks: list[ChunkRecord],
    rerank_model: str,
    top_k: int,
    blend_alpha: float,
) -> list[RetrievedItem]:
    reranker = _get_reranker(rerank_model)
    valid: list[tuple[float, int]] = [
        (vec_score, idx) for vec_score, idx in candidates if 0 <= idx < len(chunks)
    ]
    if not valid:
        return []

    pairs = [(query, chunks[idx].text) for _, idx in valid]
    rerank_raw = np.asarray(reranker.predict(pairs), dtype=np.float32).reshape(-1).tolist()
    vector_raw = [float(vec_score) for vec_score, _ in valid]

    vector_norm = minmax_normalize(vector_raw)
    rerank_norm = minmax_normalize(rerank_raw)
    alpha = max(0.0, min(1.0, float(blend_alpha)))

    merged: list[tuple[float, float, float, int]] = []
    for (vec_raw, idx), rer_raw, vec_n, rer_n in zip(
        valid, rerank_raw, vector_norm, rerank_norm
    ):
        blend_score = alpha * vec_n + (1.0 - alpha) * rer_n
        merged.append((blend_score, rer_raw, vec_raw, idx))

    merged.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)

    results: list[RetrievedItem] = []
    for blend_score, rer_raw, vec_raw, idx in merged[:top_k]:
        results.append(
            RetrievedItem(
                final_score=blend_score,
                vector_score=vec_raw,
                rerank_score=rer_raw,
                item=chunks[idx],
            )
        )
    return results


def _get_translator(model_name: str) -> Any:
    if model_name not in _TRANSLATOR_CACHE:
        from transformers import pipeline  # type: ignore

        _TRANSLATOR_CACHE[model_name] = pipeline(
            "translation", model=model_name, tokenizer=model_name
        )
    return _TRANSLATOR_CACHE[model_name]


def clean_english_evidence(text: str) -> str:
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = re.sub(r"(?<=[A-Za-z])-\s+(?=[A-Za-z])", "", cleaned)
    cleaned = cleaned.replace("\n", " ")
    cleaned = re.sub(r"(?<=\D)[.-]\d{2,3}(?=\s|[A-Za-z])", " ", cleaned)
    cleaned = re.sub(r"\b\d{2,3}(?=[A-Za-z])", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def split_english_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[\.\?!;])\s+", text)
    return [p.strip() for p in parts if p.strip()]


def score_evidence_sentence(text: str) -> float:
    score = 0.0
    if len(text) < 40:
        return -1.0
    alpha_chars = sum(ch.isalpha() for ch in text)
    alpha_ratio = alpha_chars / max(1, len(text))
    if alpha_ratio < 0.45:
        return -1.0
    digit_ratio = sum(ch.isdigit() for ch in text) / max(1, len(text))
    if digit_ratio > 0.12:
        return -1.0
    if re.search(r"\b[A-Za-z]+_[A-Za-z0-9_]+\b", text):
        return -1.0
    if text.count("_") > 2:
        return -1.0
    if re.search(r"\b\d+\.\d+\s+\d+\.\d+", text):
        return -1.0

    score += min(len(text), 220) / 220.0
    score += alpha_ratio
    score -= digit_ratio * 1.5
    if re.search(r"(?<=\D)[.-]\d{2,3}(?=\s|[A-Za-z])", text):
        score -= 1.0
    if re.search(r"\[[0-9]{2,3}\]", text):
        score -= 0.2
    if re.search(r"\b(table|appendix|reference)\b", text, flags=re.IGNORECASE):
        score -= 0.15
    return score


def pick_best_evidence_sentence(text: str, max_chars: int = 220) -> str:
    cleaned = clean_english_evidence(text)
    if not cleaned:
        return ""
    candidates = split_english_sentences(cleaned)
    scored: list[tuple[float, str]] = []
    for sent in candidates:
        sentence_score = score_evidence_sentence(sent)
        if sentence_score < 0:
            continue
        if len(sent) > max_chars:
            sent = sent[:max_chars].rstrip() + "..."
        scored.append((sentence_score, sent))
    if scored:
        scored.sort(key=lambda x: x[0], reverse=True)
        return scored[0][1]
    return ""


def translate_text(text: str, model_name: str) -> tuple[str, str]:
    if not text.strip():
        return "", ""
    try:
        translator = _get_translator(model_name)
        out = translator(text, max_length=512, truncation=True)
        translated = str(out[0]["translation_text"]).strip()
        return translated, ""
    except Exception as exc:
        return "", repr(exc)


def fix_chinese_terms(text: str) -> str:
    return text.replace("区域咨询组", "RAG").replace("检索增强生成", "RAG")


def prepare_query_for_retrieval(
    query: str, zh_to_en_model: str
) -> tuple[str, str]:
    if not has_cjk(query):
        return query, ""
    translated, err = translate_text(query, zh_to_en_model)
    if translated:
        return translated, "zh_query_translated_to_en"
    if err:
        return query, f"zh_query_translation_failed: {err}"
    return query, "zh_query_translation_failed"


def select_answer_evidence(
    top_items: list[tuple[float, ChunkRecord]],
    max_points: int = 3,
) -> list[tuple[float, ChunkRecord, str]]:
    candidates: list[tuple[float, int, float, ChunkRecord, str]] = []
    for rank_idx, (retrieval_score, item) in enumerate(top_items, start=1):
        excerpt = pick_best_evidence_sentence(item.text, max_chars=220)
        if not excerpt:
            continue
        evidence_score = score_evidence_sentence(excerpt)
        if evidence_score < 0:
            continue
        rank_bonus = 1.0 / float(rank_idx)
        total_score = evidence_score + rank_bonus
        candidates.append((total_score, -rank_idx, float(retrieval_score), item, excerpt))

    candidates.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)

    selected: list[tuple[float, ChunkRecord, str]] = []
    seen_locations: set[tuple[str, int, int]] = set()
    for _, _, retrieval_score, item, excerpt in candidates:
        loc_key = (item.source_file, int(item.page), int(item.paragraph))
        if loc_key in seen_locations:
            continue
        seen_locations.add(loc_key)
        selected.append((retrieval_score, item, excerpt))
        if len(selected) >= max_points:
            break
    return selected


def build_chinese_answer(
    query: str,
    top_items: list[tuple[float, ChunkRecord]],
    en_to_zh_model: str,
) -> tuple[str, str]:
    if not top_items:
        return "未检索到足够证据，无法生成可靠回答。", ""

    lines = [f"针对问题“{query}”，基于检索证据可得到以下要点："]
    translation_notes: list[str] = []
    kept = 0
    selected_items = select_answer_evidence(top_items, max_points=3)
    skipped_table_like = max(0, len(top_items) - len(selected_items))
    for _, item, excerpt in selected_items:
        source_name = Path(item.source_file).name
        cite = f"（来源: {source_name} p{item.page} para{item.paragraph}）"
        zh_text, err = translate_text(excerpt, en_to_zh_model)
        kept += 1
        if zh_text:
            lines.append(f"{kept}. {fix_chinese_terms(zh_text)} {cite}")
        else:
            lines.append(f"{kept}. （未完成自动翻译）{excerpt} {cite}")
            if err:
                translation_notes.append(err)
    if kept == 0:
        lines.append("1. 当前命中文本多为表格或编号内容，建议直接查看下方英文证据。")
    elif kept < 3 and skipped_table_like > 0:
        lines.append(
            f"{kept + 1}. 其余高分证据以表格或编号片段为主，已在下方保留英文原文供核对。"
        )
    lines.append("如需核对，请以英文原文证据片段为准。")
    note = "; ".join(translation_notes)
    return "\n".join(lines), note


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--docs-dir",
        default="e:/project-weekly/rag_project/docs/source_docs",
    )
    parser.add_argument(
        "--vector-dir",
        default="e:/project-weekly/rag_project/vector_store/faiss",
    )
    parser.add_argument(
        "--output-dir",
        default="e:/project-weekly/rag_project/experiments/baseline",
    )
    parser.add_argument("--chunk-size", type=int, default=500)
    parser.add_argument("--chunk-overlap", type=int, default=100)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--candidate-top-k", type=int, default=8)
    parser.add_argument(
        "--query",
        default="请用中文总结这个知识库的核心内容，并给出英文原文依据。",
    )
    parser.add_argument(
        "--hf-model",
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

    docs_dir = Path(args.docs_dir)
    vector_dir = Path(args.vector_dir)
    output_dir = Path(args.output_dir)
    vector_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    units = collect_units(docs_dir)
    if not units:
        raise RuntimeError(f"No valid docs found in {docs_dir}")

    chunks = build_chunks(units, args.chunk_size, args.chunk_overlap)
    if not chunks:
        raise RuntimeError("Chunk generation produced zero chunks")

    texts = [c.text for c in chunks]
    vectorizer_path = vector_dir / "tfidf_vectorizer.pkl"

    retrieval_query, query_note = prepare_query_for_retrieval(
        args.query, args.zh_to_en_model
    )

    embedding_meta: dict[str, Any]
    try:
        doc_vecs, embedding_meta = embed_with_sentence_transformers(texts, args.hf_model)
        query_vecs, _ = embed_with_sentence_transformers([retrieval_query], args.hf_model)
        backend = "sentence_transformers"
    except Exception as exc:
        doc_vecs, embedding_meta, vectorizer = embed_with_tfidf(texts)
        query_vecs = vectorizer.transform([retrieval_query]).toarray().astype(np.float32)
        with vectorizer_path.open("wb") as fw:
            pickle.dump(vectorizer, fw)
        backend = "tfidf_fallback"
        embedding_meta["fallback_reason"] = repr(exc)

    index = build_index(doc_vecs)
    candidate_top_k = max(int(args.top_k), int(args.candidate_top_k))
    candidates = query_index_candidates(index, query_vecs, candidate_top_k)

    retrieval_mode = "vector_only"
    rerank_note = ""
    if args.disable_rerank:
        top_ranked = rank_by_vector_only(candidates, chunks, args.top_k)
        retrieval_mode = "vector_only_flag"
    else:
        try:
            if args.blend_scores:
                top_ranked = rank_by_blend(
                    retrieval_query,
                    candidates,
                    chunks,
                    args.rerank_model,
                    args.top_k,
                    args.blend_alpha,
                )
                retrieval_mode = "two_stage_blend"
            else:
                top_ranked = rank_by_reranker(
                    retrieval_query,
                    candidates,
                    chunks,
                    args.rerank_model,
                    args.top_k,
                )
                retrieval_mode = "two_stage_rerank"
        except Exception as exc:
            top_ranked = rank_by_vector_only(candidates, chunks, args.top_k)
            retrieval_mode = "vector_fallback_after_rerank_error"
            rerank_note = repr(exc)

    index_path = vector_dir / "index.faiss"
    meta_path = vector_dir / "metadata.jsonl"
    faiss.write_index(index, str(index_path))
    with meta_path.open("w", encoding="utf-8") as fw:
        for c in chunks:
            fw.write(
                json.dumps(
                    {
                        "chunk_id": c.chunk_id,
                        "source_file": c.source_file,
                        "source_type": c.source_type,
                        "page": c.page,
                        "paragraph": c.paragraph,
                        "text": c.text,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

    top_items: list[tuple[float, ChunkRecord]] = [
        (entry.final_score, entry.item) for entry in top_ranked
    ]

    chinese_answer, answer_translation_note = build_chinese_answer(
        args.query, top_items, args.en_to_zh_model
    )

    summary_path = output_dir / "rag_vector_summary.md"
    result_path = output_dir / "rag_query_result.md"

    source_files = {u.source_file for u in units}
    summary_lines = [
        "# RAG Vector Pipeline Summary",
        "",
        f"- generated_at: {datetime.now().isoformat(timespec='seconds')}",
        f"- docs_dir: `{docs_dir}`",
        f"- source_doc_count: `{len(source_files)}`",
        f"- text_unit_count: `{len(units)}`",
        f"- chunk_count: `{len(chunks)}`",
        f"- chunk_size: `{args.chunk_size}`",
        f"- chunk_overlap: `{args.chunk_overlap}`",
        f"- query_original: `{args.query}`",
        f"- query_for_retrieval: `{retrieval_query}`",
        f"- query_translation_note: `{query_note}`",
        f"- retrieval_mode: `{retrieval_mode}`",
        f"- candidate_top_k: `{candidate_top_k}`",
        f"- rerank_model: `{args.rerank_model}`",
        f"- blend_scores: `{bool(args.blend_scores)}`",
        f"- blend_alpha: `{float(args.blend_alpha)}`",
        f"- embedding_backend: `{backend}`",
        f"- embedding_model: `{embedding_meta.get('model', 'unknown')}`",
        f"- vector_index: `{index_path}`",
        f"- metadata_file: `{meta_path}`",
    ]
    if backend == "tfidf_fallback":
        summary_lines.append(f"- tfidf_vectorizer: `{vectorizer_path}`")
        summary_lines.append(
            f"- hf_fallback_reason: `{embedding_meta.get('fallback_reason', '')}`"
        )
    if answer_translation_note:
        summary_lines.append(f"- answer_translation_note: `{answer_translation_note}`")
    if rerank_note:
        summary_lines.append(f"- rerank_note: `{rerank_note}`")
    summary_path.write_text("\n".join(summary_lines) + "\n", encoding="utf-8")

    result_lines = [
        "# RAG Query Result",
        "",
        f"- query_original: `{args.query}`",
        f"- query_for_retrieval: `{retrieval_query}`",
        f"- top_k: `{args.top_k}`",
        f"- candidate_top_k: `{candidate_top_k}`",
        f"- retrieval_mode: `{retrieval_mode}`",
        f"- blend_scores: `{bool(args.blend_scores)}`",
        f"- blend_alpha: `{float(args.blend_alpha)}`",
        "",
        "## Chinese Answer",
        chinese_answer.strip(),
        "",
    ]
    if not top_items:
        result_lines.append("No matched chunks found.")
    else:
        result_lines.append("## English Evidence with Citations")
        result_lines.append("")
        for i, entry in enumerate(top_ranked, start=1):
            item = entry.item
            result_lines.append(f"### Top {i}")
            result_lines.append(f"- final_score: `{entry.final_score:.4f}`")
            result_lines.append(f"- vector_score: `{entry.vector_score:.4f}`")
            if entry.rerank_score is not None:
                result_lines.append(f"- rerank_score: `{entry.rerank_score:.4f}`")
            result_lines.append(f"- source_file: `{item.source_file}`")
            result_lines.append(f"- page: `{item.page}`")
            result_lines.append(f"- paragraph: `{item.paragraph}`")
            result_lines.append("")
            result_lines.append(item.text[:700])
            result_lines.append("")
    result_path.write_text("\n".join(result_lines) + "\n", encoding="utf-8")

    print("RAG vector pipeline completed")
    print(f"- docs: {len(source_files)}")
    print(f"- text_units: {len(units)}")
    print(f"- chunks: {len(chunks)}")
    print(f"- backend: {backend}")
    print(f"- retrieval_mode: {retrieval_mode}")
    if args.blend_scores:
        print(f"- blend_alpha: {float(args.blend_alpha):.2f}")
    print(f"- query_for_retrieval: {retrieval_query}")
    print(f"- index: {index_path}")
    print(f"- summary: {summary_path}")
    print(f"- query_result: {result_path}")


if __name__ == "__main__":
    main()

