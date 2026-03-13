"""Simple keyword retrieval demo over chunk artifacts.

This is a deterministic fallback retriever for early-stage validation.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path


TOKEN_RE = re.compile(r"[A-Za-z0-9_\u4e00-\u9fff]+")


def tokenize(text: str) -> set[str]:
    return {m.group(0).lower() for m in TOKEN_RE.finditer(text)}


def score(query_tokens: set[str], text_tokens: set[str]) -> float:
    if not query_tokens or not text_tokens:
        return 0.0
    overlap = len(query_tokens & text_tokens)
    return overlap / max(1, len(query_tokens))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--chunks-file",
        default="e:/project-weekly/rag_project/experiments/baseline/chunks_v1.jsonl",
    )
    parser.add_argument("--query", required=True)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument(
        "--output-file",
        default="e:/project-weekly/rag_project/experiments/baseline/query_result_v1.md",
    )
    args = parser.parse_args()

    chunks_file = Path(args.chunks_file)
    if not chunks_file.exists():
        raise FileNotFoundError(f"missing chunks file: {chunks_file}")

    records = []
    with chunks_file.open("r", encoding="utf-8") as fr:
        for line in fr:
            line = line.strip()
            if not line:
                continue
            records.append(json.loads(line))

    query_tokens = tokenize(args.query)
    ranked = []
    for rec in records:
        text = rec.get("text", "")
        chunk_tokens = tokenize(text)
        s = score(query_tokens, chunk_tokens)
        if s > 0:
            ranked.append((s, rec))
    ranked.sort(key=lambda x: x[0], reverse=True)
    top = ranked[: args.top_k]

    output_path = Path(args.output_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    lines = [
        "# Query Result",
        "",
        f"- generated_at: {datetime.now().isoformat(timespec='seconds')}",
        f"- query: `{args.query}`",
        f"- top_k: `{args.top_k}`",
        f"- chunks_file: `{chunks_file}`",
        "",
    ]
    if not top:
        lines.append("No matching chunks found.")
    else:
        for i, (s, rec) in enumerate(top, start=1):
            lines.append(f"## Top {i}")
            lines.append(f"- score: `{s:.3f}`")
            lines.append(f"- source_file: `{rec.get('source_file', '')}`")
            lines.append(f"- source_index: `{rec.get('source_index', '')}`")
            lines.append("")
            lines.append(rec.get("text", "")[:500].strip())
            lines.append("")

    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("Keyword retrieval demo completed")
    print(f"- query: {args.query}")
    print(f"- ranked_hits: {len(ranked)}")
    print(f"- output: {output_path}")


if __name__ == "__main__":
    main()
