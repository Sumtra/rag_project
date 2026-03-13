"""Evaluate answer-level quality from RAG evaluation outputs."""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any


CITATION_RE = re.compile(
    r"[\uFF08(]\s*\u6765\u6E90[:\uFF1A]\s*([^()\n]+?)\s+p(\d+)\s+para(\d+)\s*[\uFF09)]"
)
CLAIM_PREFIX_RE = re.compile(r"^\s*\d+\.\s*")
NUMBER_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?")
LATIN_TOKEN_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9\-_]{1,}\b")

LATIN_STOPWORDS = {
    "rag",
    "llm",
    "pdf",
    "para",
    "page",
    "table",
    "fig",
    "section",
    "appendix",
}


def strip_citation_text(text: str) -> str:
    return CITATION_RE.sub("", text)


def is_noisy_line(text: str) -> bool:
    body = strip_citation_text(text)
    if re.search(r"(?<=\D)[.-]\d{2,3}(?=\s|[A-Za-z])", body):
        return True
    if "\u533A\u57DF\u54A8\u8BE2\u7EC4" in body:
        return True
    if "\u68C0\u7D22\u589E\u5F3A\u751F\u6210" in body:
        return True
    if re.search(r"\b\d{4};\s*\d+\(\d+\)\b", body):
        return True
    return False


def split_claim_lines(answer: str) -> list[str]:
    lines = [ln.strip() for ln in answer.splitlines() if ln.strip()]
    claim_lines = [ln for ln in lines if re.match(r"^\d+\.\s*", ln)]
    if claim_lines:
        return claim_lines

    body = answer.strip()
    if not body:
        return []
    sentences = [x.strip() for x in re.split(r"(?<=[\u3002\uff01\uff1f!?])\s*", body) if x.strip()]
    return sentences


def normalize_anchor_line(text: str) -> str:
    return strip_citation_text(CLAIM_PREFIX_RE.sub("", text)).strip()


def extract_anchor_tokens(text: str) -> tuple[set[str], set[str]]:
    numbers = set(NUMBER_TOKEN_RE.findall(text))
    latin_terms: set[str] = set()
    for token in LATIN_TOKEN_RE.findall(text):
        low = token.lower()
        if len(low) < 3:
            continue
        if low in LATIN_STOPWORDS:
            continue
        latin_terms.add(low)
    return numbers, latin_terms


def build_evidence_lookup(top_hits: list[dict[str, Any]]) -> dict[tuple[str, int, int], str]:
    lookup: dict[tuple[str, int, int], str] = {}
    for hit in top_hits:
        source = str(hit.get("source_name", "")).strip()
        page = int(hit.get("page", 0) or 0)
        para = int(hit.get("paragraph", 0) or 0)
        text = str(hit.get("text", "")).strip()
        if source and text:
            lookup[(source, page, para)] = text
    return lookup


def token_in_text(token: str, text: str) -> bool:
    if not token:
        return False
    pattern = r"\b" + re.escape(token) + r"\b"
    return bool(re.search(pattern, text))


def estimate_line_support(
    line: str,
    citations: list[tuple[str, int, int]],
    evidence_lookup: dict[tuple[str, int, int], str],
    fallback_evidence: str,
) -> dict[str, Any]:
    body = normalize_anchor_line(line)
    numbers, terms = extract_anchor_tokens(body)
    anchor_count = len(numbers) + len(terms)
    if anchor_count == 0:
        return {
            "has_anchor": False,
            "anchor_count": 0,
            "matched_anchor_count": 0,
            "low_support": False,
        }

    evidence_parts: list[str] = []
    for source, page, para in citations:
        text = evidence_lookup.get((source, page, para), "")
        if text:
            evidence_parts.append(text)
    evidence_text = " ".join(evidence_parts).lower().strip()
    if not evidence_text:
        evidence_text = fallback_evidence.lower()

    number_match = sum(1 for n in numbers if token_in_text(n, evidence_text))
    term_match = sum(1 for t in terms if token_in_text(t, evidence_text))
    matched_anchor_count = number_match + term_match

    number_ratio = number_match / max(1, len(numbers))
    term_ratio = term_match / max(1, len(terms))
    low_support = False
    if numbers and number_ratio < 0.5:
        low_support = True
    if terms and term_ratio < 0.5:
        low_support = True

    return {
        "has_anchor": True,
        "anchor_count": anchor_count,
        "matched_anchor_count": matched_anchor_count,
        "low_support": low_support,
    }


def evaluate_one(item: dict[str, Any]) -> dict[str, Any]:
    answer = str(item.get("chinese_answer", ""))
    claim_lines = split_claim_lines(answer)
    top_hits = [x for x in item.get("top_hits", []) if isinstance(x, dict)]
    top_sources = {str(h.get("source_name", "")).strip() for h in top_hits}
    top_sources.discard("")

    evidence_lookup = build_evidence_lookup(top_hits)
    fallback_evidence = " ".join(str(h.get("text", "")) for h in top_hits).strip()

    citation_sources: list[str] = []
    cited_lines = 0
    uncited_lines = 0
    noisy_lines = 0
    source_mismatch_lines = 0
    anchor_lines = 0
    low_support_lines = 0
    anchor_token_count = 0
    matched_anchor_token_count = 0

    for line in claim_lines:
        citations_raw = CITATION_RE.findall(line)
        citations: list[tuple[str, int, int]] = []
        if citations_raw:
            cited_lines += 1
            for source_name, page, para in citations_raw:
                source_name = source_name.strip()
                citation_sources.append(source_name)
                if source_name and source_name not in top_sources:
                    source_mismatch_lines += 1
                citations.append((source_name, int(page), int(para)))
        else:
            uncited_lines += 1

        if is_noisy_line(line):
            noisy_lines += 1

        support = estimate_line_support(line, citations, evidence_lookup, fallback_evidence)
        if support["has_anchor"]:
            anchor_lines += 1
            anchor_token_count += int(support["anchor_count"])
            matched_anchor_token_count += int(support["matched_anchor_count"])
            if support["low_support"]:
                low_support_lines += 1

    citation_count = len(citation_sources)
    has_mismatch = source_mismatch_lines > 0
    has_uncited = uncited_lines > 0
    has_noisy = noisy_lines > 0
    has_low_support = low_support_lines > 0
    anchor_token_match_ratio = matched_anchor_token_count / max(1, anchor_token_count)

    is_clean = citation_count > 0 and not has_mismatch and not has_uncited and not has_noisy
    is_faithful_proxy = is_clean and not has_low_support

    return {
        "question_id": str(item.get("question_id", "")),
        "intent": str(item.get("intent", "")),
        "answer_chars": len(answer),
        "claim_line_count": len(claim_lines),
        "cited_line_count": cited_lines,
        "uncited_line_count": uncited_lines,
        "citation_count": citation_count,
        "source_mismatch_line_count": source_mismatch_lines,
        "noisy_line_count": noisy_lines,
        "anchor_line_count": anchor_lines,
        "low_support_line_count": low_support_lines,
        "anchor_token_count": anchor_token_count,
        "matched_anchor_token_count": matched_anchor_token_count,
        "anchor_token_match_ratio": anchor_token_match_ratio,
        "has_uncited_claim": has_uncited,
        "has_source_mismatch": has_mismatch,
        "has_noisy_line": has_noisy,
        "has_low_support_line": has_low_support,
        "is_clean_answer": is_clean,
        "is_faithful_proxy_answer": is_faithful_proxy,
        "top_sources": sorted(top_sources),
        "citation_sources": citation_sources,
    }


def build_markdown(summary: dict[str, Any], details: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    lines.append("# RAG Answer Quality Report")
    lines.append("")
    lines.append(f"- generated_at: {summary['generated_at']}")
    lines.append(f"- question_count: `{summary['question_count']}`")
    lines.append(f"- source_eval_file: `{summary['source_eval_file']}`")
    lines.append(f"- retrieval_hit@1: `{summary['retrieval_hit_at_1']:.4f}`")
    lines.append(f"- retrieval_hit@3: `{summary['retrieval_hit_at_3']:.4f}`")
    lines.append(f"- retrieval_hit@5: `{summary['retrieval_hit_at_5']:.4f}`")
    lines.append(f"- retrieval_mrr@5: `{summary['retrieval_mrr_at_5']:.4f}`")
    lines.append(f"- avg_answer_chars: `{summary['avg_answer_chars']:.1f}`")
    lines.append(f"- avg_claim_lines_per_answer: `{summary['avg_claim_lines_per_answer']:.2f}`")
    lines.append(f"- avg_citations_per_answer: `{summary['avg_citations_per_answer']:.2f}`")
    lines.append(f"- uncited_claim_line_ratio: `{summary['uncited_claim_line_ratio']:.4f}`")
    lines.append(f"- noisy_line_ratio: `{summary['noisy_line_ratio']:.4f}`")
    lines.append(f"- low_support_line_ratio: `{summary['low_support_line_ratio']:.4f}`")
    lines.append(f"- anchor_token_match_ratio: `{summary['anchor_token_match_ratio']:.4f}`")
    lines.append(
        f"- answer_with_source_mismatch_ratio: `{summary['answer_with_source_mismatch_ratio']:.4f}`"
    )
    lines.append(f"- clean_answer_ratio: `{summary['clean_answer_ratio']:.4f}`")
    lines.append(f"- faithful_proxy_answer_ratio: `{summary['faithful_proxy_answer_ratio']:.4f}`")
    lines.append("")
    lines.append("## Per Question")
    lines.append("")
    lines.append(
        "| question_id | chars | claims | citations | uncited | noisy | low_support | mismatch | clean | faithful_proxy |"
    )
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for row in details:
        lines.append(
            "| {qid} | {chars} | {claims} | {cites} | {uncited} | {noisy} | {low} | {mismatch} | {clean} | {faithful} |".format(
                qid=row["question_id"],
                chars=row["answer_chars"],
                claims=row["claim_line_count"],
                cites=row["citation_count"],
                uncited=row["uncited_line_count"],
                noisy=row["noisy_line_count"],
                low=row["low_support_line_count"],
                mismatch=row["source_mismatch_line_count"],
                clean="yes" if row["is_clean_answer"] else "no",
                faithful="yes" if row["is_faithful_proxy_answer"] else "no",
            )
        )
    lines.append("")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--eval-results",
        default="e:/project-weekly/rag_project/experiments/evaluation/rag_eval_results.json",
    )
    parser.add_argument(
        "--output-dir",
        default="e:/project-weekly/rag_project/experiments/evaluation",
    )
    parser.add_argument(
        "--output-prefix",
        default="answer_quality",
    )
    args = parser.parse_args()

    eval_path = Path(args.eval_results)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if not eval_path.exists():
        raise FileNotFoundError(f"evaluation file not found: {eval_path}")

    data = json.loads(eval_path.read_text(encoding="utf-8"))
    summary_in = data.get("summary", {})
    results_in = data.get("results", [])
    if not isinstance(results_in, list):
        raise RuntimeError("invalid eval results: 'results' must be a list")

    details = [evaluate_one(item) for item in results_in if isinstance(item, dict)]
    n = max(1, len(details))

    total_chars = sum(x["answer_chars"] for x in details)
    total_claim_lines = sum(x["claim_line_count"] for x in details)
    total_citations = sum(x["citation_count"] for x in details)
    total_uncited_lines = sum(x["uncited_line_count"] for x in details)
    total_noisy_lines = sum(x["noisy_line_count"] for x in details)
    total_low_support_lines = sum(x["low_support_line_count"] for x in details)
    total_anchor_tokens = sum(x["anchor_token_count"] for x in details)
    total_matched_anchor_tokens = sum(x["matched_anchor_token_count"] for x in details)
    total_anchor_lines = sum(x["anchor_line_count"] for x in details)
    answer_with_mismatch = sum(1 for x in details if x["has_source_mismatch"])
    answer_with_uncited = sum(1 for x in details if x["has_uncited_claim"])
    answer_with_noisy = sum(1 for x in details if x["has_noisy_line"])
    answer_with_low_support = sum(1 for x in details if x["has_low_support_line"])
    clean_answers = sum(1 for x in details if x["is_clean_answer"])
    faithful_proxy_answers = sum(1 for x in details if x["is_faithful_proxy_answer"])

    line_den = max(1, total_claim_lines)
    anchor_line_den = max(1, total_anchor_lines)
    anchor_token_den = max(1, total_anchor_tokens)
    summary = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source_eval_file": str(eval_path),
        "question_count": len(details),
        "retrieval_hit_at_1": float(summary_in.get("hit_at_1", 0.0) or 0.0),
        "retrieval_hit_at_3": float(summary_in.get("hit_at_3", 0.0) or 0.0),
        "retrieval_hit_at_5": float(summary_in.get("hit_at_5", 0.0) or 0.0),
        "retrieval_mrr_at_5": float(summary_in.get("mrr_at_5", 0.0) or 0.0),
        "avg_answer_chars": total_chars / n,
        "avg_claim_lines_per_answer": total_claim_lines / n,
        "avg_citations_per_answer": total_citations / n,
        "uncited_claim_line_ratio": total_uncited_lines / line_den,
        "noisy_line_ratio": total_noisy_lines / line_den,
        "low_support_line_ratio": total_low_support_lines / anchor_line_den,
        "anchor_token_match_ratio": total_matched_anchor_tokens / anchor_token_den,
        "answer_with_uncited_claim_ratio": answer_with_uncited / n,
        "answer_with_noisy_line_ratio": answer_with_noisy / n,
        "answer_with_low_support_ratio": answer_with_low_support / n,
        "answer_with_source_mismatch_ratio": answer_with_mismatch / n,
        "clean_answer_ratio": clean_answers / n,
        "faithful_proxy_answer_ratio": faithful_proxy_answers / n,
    }

    out_json = output_dir / f"{args.output_prefix}_results.json"
    out_md = output_dir / f"{args.output_prefix}_report.md"

    out_json.write_text(
        json.dumps({"summary": summary, "results": details}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    out_md.write_text(build_markdown(summary, details), encoding="utf-8")

    print("answer quality evaluation completed")
    print(f"- questions: {summary['question_count']}")
    print(f"- clean_answer_ratio: {summary['clean_answer_ratio']:.4f}")
    print(f"- faithful_proxy_answer_ratio: {summary['faithful_proxy_answer_ratio']:.4f}")
    print(f"- uncited_claim_line_ratio: {summary['uncited_claim_line_ratio']:.4f}")
    print(f"- noisy_line_ratio: {summary['noisy_line_ratio']:.4f}")
    print(f"- low_support_line_ratio: {summary['low_support_line_ratio']:.4f}")
    print(f"- report: {out_md}")
    print(f"- results_json: {out_json}")


if __name__ == "__main__":
    main()

