$ErrorActionPreference = "Continue"

$projectRoot = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $projectRoot "outputs\demo"
if (-not (Test-Path $logDir)) {
  New-Item -ItemType Directory -Path $logDir | Out-Null
}

Set-Location $projectRoot

Write-Host "[1/4] env check"
python app\env_check_rag.py 2>&1 | Tee-Object (Join-Path $logDir "rag_env_check.log")

Write-Host "[2/4] build chunks"
python app\build_chunk_preview.py --docs-dir "$projectRoot\docs\source_docs" --output-dir "$projectRoot\experiments\baseline" --chunk-size 500 --chunk-overlap 100 2>&1 | Tee-Object (Join-Path $logDir "rag_chunk_build.log")

Write-Host "[3/4] keyword retrieval demo"
$chunkFile = Join-Path $projectRoot "experiments\baseline\chunks_v1.jsonl"
if (Test-Path $chunkFile) {
  python app\keyword_retrieval_demo.py --query "summarize the core topic of this knowledge base" --top-k 5 --chunks-file $chunkFile --output-file "$projectRoot\experiments\baseline\query_result_v1.md" 2>&1 | Tee-Object (Join-Path $logDir "rag_keyword_retrieval.log")
} else {
  "Skip retrieval demo: chunks file not found." | Tee-Object (Join-Path $logDir "rag_keyword_retrieval.log")
}

Write-Host "[4/4] streamlit check (optional)"
python -c "import streamlit as s; print('streamlit_version', s.__version__)" 2>&1 | Tee-Object (Join-Path $logDir "rag_streamlit_check.log")

Write-Host "RAG setup script finished."

