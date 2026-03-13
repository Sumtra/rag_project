$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $projectRoot "outputs\demo"
$outputDir = Join-Path $projectRoot "experiments\evaluation"
$evalResults = Join-Path $outputDir "rag_eval_results.json"
$logPath = Join-Path $logDir "rag_answer_quality.log"

foreach ($dir in @($logDir, $outputDir)) {
  if (-not (Test-Path $dir)) {
    New-Item -ItemType Directory -Path $dir | Out-Null
  }
}

if (-not (Test-Path $evalResults)) {
  throw "eval results not found: $evalResults"
}

Set-Location $projectRoot
$env:PYTHONIOENCODING = "utf-8"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

python app\evaluate_rag_answer_quality.py `
  --eval-results $evalResults `
  --output-dir $outputDir `
  --output-prefix answer_quality 2>&1 | Tee-Object $logPath

Write-Host "Answer-quality evaluation finished."
Write-Host "log: $logPath"

