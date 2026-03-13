"""Build chunk preview from local docs.

This script is intentionally lightweight and can run without LangChain.
It creates chunk artifacts for early pipeline validation.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path


def read_text_file(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def read_pdf_file(path: Path) -> str:
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception as exc:  # pragma: no cover - runtime diagnostic path
        raise RuntimeError("pypdf is not available") from exc

    reader = PdfReader(str(path))
    pages = []
    for page in reader.pages:
        pages.append(page.extract_text() or "")
    return "\n".join(pages)


def chunk_text(text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be > 0")
    if chunk_overlap < 0:
        raise ValueError("chunk_overlap must be >= 0")
    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size")

    chunks: list[str] = []
    step = chunk_size - chunk_overlap
    start = 0
    while start < len(text):
        end = min(len(text), start + chunk_size)
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end == len(text):
            break
        start += step
    return chunks


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--docs-dir",
        default="e:/project-weekly/rag_project/docs/source_docs",
        help="Directory that stores source docs",
    )
    parser.add_argument(
        "--output-dir",
        default="e:/project-weekly/rag_project/experiments/baseline",
        help="Directory to store chunk artifacts",
    )
    parser.add_argument("--chunk-size", type=int, default=500)
    parser.add_argument("--chunk-overlap", type=int, default=100)
    args = parser.parse_args()

    docs_dir = Path(args.docs_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    chunk_file = output_dir / "chunks_v1.jsonl"
    summary_file = output_dir / "chunk_summary.md"

    supported_suffix = {".txt", ".md", ".pdf"}
    files = sorted([p for p in docs_dir.rglob("*") if p.suffix.lower() in supported_suffix])

    chunk_count = 0
    skipped: list[str] = []
    with chunk_file.open("w", encoding="utf-8") as fw:
        for file_path in files:
            suffix = file_path.suffix.lower()
            try:
                if suffix in {".txt", ".md"}:
                    text = read_text_file(file_path)
                elif suffix == ".pdf":
                    text = read_pdf_file(file_path)
                else:
                    continue
            except Exception as exc:  # pragma: no cover - runtime diagnostic path
                skipped.append(f"{file_path}: {exc}")
                continue

            for idx, piece in enumerate(
                chunk_text(text, args.chunk_size, args.chunk_overlap)
            ):
                record = {
                    "chunk_id": chunk_count,
                    "source_file": str(file_path),
                    "source_index": idx,
                    "text": piece,
                }
                fw.write(json.dumps(record, ensure_ascii=False) + "\n")
                chunk_count += 1

    lines = [
        "# Chunk Summary",
        "",
        f"- generated_at: {datetime.now().isoformat(timespec='seconds')}",
        f"- docs_dir: `{docs_dir}`",
        f"- chunk_size: `{args.chunk_size}`",
        f"- chunk_overlap: `{args.chunk_overlap}`",
        f"- source_files_found: `{len(files)}`",
        f"- chunks_created: `{chunk_count}`",
        f"- chunk_file: `{chunk_file}`",
        "",
    ]
    if skipped:
        lines.append("## Skipped files")
        for item in skipped:
            lines.append(f"- {item}")
    else:
        lines.append("## Skipped files")
        lines.append("- none")

    summary_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("Chunk preview build completed")
    print(f"- files: {len(files)}")
    print(f"- chunks: {chunk_count}")
    print(f"- chunk file: {chunk_file}")
    print(f"- summary file: {summary_file}")
    if skipped:
        print(f"- skipped: {len(skipped)} file(s)")


if __name__ == "__main__":
    main()

