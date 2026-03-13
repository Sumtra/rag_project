$ErrorActionPreference = "Continue"

$projectRoot = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $projectRoot "outputs\demo"
if (-not (Test-Path $logDir)) {
  New-Item -ItemType Directory -Path $logDir | Out-Null
}

$logPath = Join-Path $logDir "rag_eval.log"
Set-Location $projectRoot

Write-Host "[1/1] run RAG eval over 10 Chinese questions"
cmd /c "python app\evaluate_rag_qa.py --questions-file ""$projectRoot\experiments\evaluation\evaluation_questions_zh.json"" --index-file ""$projectRoot\vector_store\faiss\index.faiss"" --metadata-file ""$projectRoot\vector_store\faiss\metadata.jsonl"" --output-dir ""$projectRoot\experiments\evaluation"" --top-k 5 --candidate-top-k 8 --rerank-model cross-encoder/ms-marco-MiniLM-L-6-v2 --blend-scores --blend-alpha 0.7 2>&1" | Tee-Object $logPath

Write-Host "RAG evaluation finished. log: $logPath"

