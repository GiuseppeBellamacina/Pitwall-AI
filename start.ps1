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
$races = ((Select-String -Path .env -Pattern '^RACES=(.+)' | Select-Object -First 1).Matches[0].Groups[1].Value) -split ','

# Everything must be operational BEFORE the UI is opened. The replayer itself holds each race until a UI connects (WAIT_UI).
function Wait-Until($what, [scriptblock]$test, $timeoutMin = 30) {
    Write-Host "Waiting for $what" -NoNewline
    $deadline = (Get-Date).AddMinutes($timeoutMin)
    while (-not (& $test)) {
        if ((Get-Date) -gt $deadline) { throw "Timeout waiting for $what" }
        Write-Host "." -NoNewline; Start-Sleep 5
    }
    Write-Host " ok" -ForegroundColor Green
}
function Http-Ok($url) { try { (Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200 } catch { $false } }
function Svc($json) { docker compose @files ps -a --format json | ForEach-Object { $_ | ConvertFrom-Json } }

Wait-Until "containers (healthy / init jobs completed)" {
    $bad = Svc | Where-Object {
        if ($_.Service -match '-(init|setup|pull)$') { $_.State -ne 'exited' -or $_.ExitCode -ne 0 }
        else { $_.State -ne 'running' -or ($_.Health -and $_.Health -ne 'healthy') }
    }
    -not $bad
}
Wait-Until "gateway" { Http-Ok "http://localhost:$port/health" } 5
Wait-Until "voice engine (tts)" { [bool](docker compose @files logs tts 2>$null | Select-String "tts ready") }
foreach ($r in $races) { Wait-Until "3D scene of race $r" { Http-Ok "http://localhost:$port/api/scene?session=$r" } 30 }
if ($GPU) {
    $wav = @("voices\telecronista.wav") + @(Get-ChildItem voices -Filter *.wav -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName }) | Where-Object { Test-Path $_ } | Select-Object -First 1
    Write-Host "Voice: $(if ($wav) { "cloning $(Split-Path $wav -Leaf)" } else { 'built-in (put a .wav in voices\ to clone yours)' })" -ForegroundColor Cyan
}
docker compose @files ps --format "table {{.Service}}\t{{.Status}}"

Write-Host ""
Write-Host "PitWall    http://localhost:$port" -ForegroundColor Green
Write-Host "From another PC: http://$($env:COMPUTERNAME.ToLower()):$port (LAN or Tailscale; see README, 'Remote server')"
if (-not $Lite) {
    Write-Host "Kafka UI   http://localhost:8080   (server-only unless ADMIN_BIND is set)"
    Write-Host "Kibana     http://localhost:5601"
}
Write-Host "ALL SYSTEMS READY. The race starts only once a browser is on the UI (WAIT_UI)." -ForegroundColor Green
Start-Process "http://localhost:$port"
