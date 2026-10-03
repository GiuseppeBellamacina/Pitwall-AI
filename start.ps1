<#
.SYNOPSIS
  Starts PitWall AI.
.EXAMPLE
  .\start.ps1           # everything, no LLM
  .\start.ps1 -GPU      # NVIDIA GPU PC: Ollama (LLM) + Chatterbox voice on GPU
  .\start.ps1 -Lite     # only the services the UI needs (less RAM: no Kibana, Kafka UI, engineer)
#>
param([switch]$GPU, [switch]$Lite)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Starting Docker Desktop..." -ForegroundColor Yellow
    Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"
    do { Start-Sleep 3; docker info *> $null } until ($LASTEXITCODE -eq 0)
}

if (-not (Test-Path .env)) { Copy-Item .env.example .env }

$files = if ($GPU) { @("-f", "docker-compose.yml", "-f", "docker-compose.gpu.yml") } else { @() }
$services = if ($Lite) {
    @("kafka", "kafka-init", "replayer", "spark-stream", "commentator", "tts", "geo", "gateway", "elasticsearch", "es-setup", "logstash")
} else { @() }

Write-Host "Starting PitWall$(if ($GPU) { ' with GPU (LLM + Chatterbox voice)' })$(if ($Lite) { ' (lite)' })..." -ForegroundColor Cyan
docker compose @files up -d --build @services
if ($LASTEXITCODE -ne 0) { throw "docker compose up failed" }

$port = 3000  # UI_PORT is optional in .env
$m = Select-String -Path .env -Pattern '^UI_PORT=(\d+)' | Select-Object -First 1
if ($m) { $port = $m.Matches[0].Groups[1].Value }

Write-Host "Waiting for the gateway..." -NoNewline
for ($i = 0; $i -lt 120; $i++) {
    try { Invoke-WebRequest "http://localhost:$port/health" -UseBasicParsing -TimeoutSec 2 | Out-Null; break } catch { Write-Host "." -NoNewline; Start-Sleep 2 }
}
Write-Host ""
docker compose @files ps --format "table {{.Service}}\t{{.Status}}"

Write-Host ""
Write-Host "PitWall    http://localhost:$port" -ForegroundColor Green
Write-Host "From another PC: http://$($env:COMPUTERNAME.ToLower()):$port (LAN or Tailscale; see README, 'Remote server')"
if (-not $Lite) {
    Write-Host "Kafka UI   http://localhost:8080   (server-only unless ADMIN_BIND is set)"
    Write-Host "Kibana     http://localhost:5601"
}
Write-Host "If the race has already finished, replay it with .\replay.ps1"
