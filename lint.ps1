<#
.SYNOPSIS
  Formats and lints all code: ruff (Python services) and Biome + tsc (TypeScript).
.EXAMPLE
  .\lint.ps1          # fix what can be fixed, report the rest
  .\lint.ps1 -Check   # check only (CI): no files are modified
#>
param([switch]$Check)
Set-Location $PSScriptRoot

$failed = @()
function Step($name, $dir, [scriptblock]$cmd) {
    Write-Host "`n== $name" -ForegroundColor Cyan
    Push-Location $dir
    & $cmd
    if ($LASTEXITCODE -ne 0) { $script:failed += $name }
    Pop-Location
}

foreach ($s in "replayer", "spark-stream", "commentator", "tts", "geo") {
    if ($Check) {
        Step "ruff format $s" "services/$s" { uv run --group dev ruff format --check . }
        Step "ruff check $s" "services/$s" { uv run --group dev ruff check . }
    } else {
        Step "ruff format $s" "services/$s" { uv run --group dev ruff format . }
        Step "ruff check $s" "services/$s" { uv run --group dev ruff check --fix . }
    }
}

foreach ($s in "web", "gateway") {
    Step "biome $s" "services/$s" { if ($Check) { bun run lint } else { bun run fix } }
}
Step "tsc web" "services/web" { bun run typecheck }

Write-Host ""
if ($failed) { Write-Host "Failed: $($failed -join ', ')" -ForegroundColor Red; exit 1 }
Write-Host "All clean." -ForegroundColor Green
