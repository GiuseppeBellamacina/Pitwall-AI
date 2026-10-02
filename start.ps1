<#
.SYNOPSIS
  Avvia PitWall AI.
.EXAMPLE
  .\start.ps1           # tutto, senza LLM
  .\start.ps1 -GPU      # PC con GPU NVIDIA: Ollama (LLM) + voce Chatterbox su GPU
  .\start.ps1 -Lite     # solo i servizi per la UI (meno RAM: niente Kibana, Kafka UI, engineer)
#>
param([switch]$GPU, [switch]$Lite)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# Docker Desktop acceso?
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Avvio Docker Desktop..." -ForegroundColor Yellow
    Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"
    do { Start-Sleep 3; docker info *> $null } until ($LASTEXITCODE -eq 0)
}

if (-not (Test-Path .env)) { Copy-Item .env.example .env }

$profileArgs = if ($GPU) { @("-f", "docker-compose.yml", "-f", "docker-compose.gpu.yml", "--profile", "ai") } else { @() }
$services = if ($Lite) {
    @("kafka", "kafka-init", "replayer", "spark-stream", "commentator", "tts", "geo", "gateway", "elasticsearch", "es-setup", "logstash")
} else { @() }

Write-Host "Avvio PitWall$(if ($GPU) { ' con GPU (LLM + voce Chatterbox)' })$(if ($Lite) { ' (lite)' })..." -ForegroundColor Cyan
docker compose @profileArgs up -d --build @services
if ($LASTEXITCODE -ne 0) { throw "docker compose up non riuscito" }

# aspetta il gateway (la UI)
Write-Host "Attendo il gateway..." -NoNewline
for ($i = 0; $i -lt 120; $i++) {
    try { Invoke-WebRequest http://localhost:3000/health -UseBasicParsing -TimeoutSec 2 | Out-Null; break } catch { Write-Host "." -NoNewline; Start-Sleep 2 }
}
Write-Host ""
docker compose @profileArgs ps --format "table {{.Service}}\t{{.Status}}"

Write-Host ""
Write-Host "PitWall    http://localhost:3000" -ForegroundColor Green
if (-not $Lite) {
    Write-Host "Kafka UI   http://localhost:8080"
    Write-Host "Kibana     http://localhost:5601"
}
Write-Host "Se la gara e' gia' finita, rigiocala con .\replay.ps1"
