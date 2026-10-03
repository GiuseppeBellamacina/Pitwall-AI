<#
.SYNOPSIS
  Replays the race playlist from the start: resets Kafka, Spark checkpoints and Elasticsearch, then restarts.
  The race cache (./data) and the Ollama model are kept.
.EXAMPLE
  .\replay.ps1                 # playlist from the start (RACES in .env), speed from .env
  .\replay.ps1 -Speed 2        # slower (1 = real time)
  .\replay.ps1 -StartAt 20     # skip the first 20 race minutes
  .\replay.ps1 -Session 9515   # only Imola 2024, in a loop
  .\replay.ps1 -Session "9590,9515,9523"   # back to the default playlist (Monza, Imola, Monaco)
  .\replay.ps1 -GPU -Lite      # same options as start.ps1
  .\replay.ps1 -List           # list available races (year with -Year, default 2024)
#>
param([double]$Speed, [double]$StartAt, [string]$Session, [switch]$GPU, [switch]$Lite, [switch]$List, [int]$Year = 2024)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if ($List) { # "cached" = already downloaded to .\data (works offline)
    $races = Invoke-RestMethod "https://api.openf1.org/v1/sessions?year=$Year&session_name=Race"
    $races | Sort-Object date_start | Select-Object session_key, @{n = "circuit"; e = { $_.circuit_short_name } }, country_name,
        @{n = "date"; e = { ([datetime]$_.date_start).ToString("yyyy-MM-dd") } },
        @{n = "cached"; e = { if (Test-Path "data\$($_.session_key)\session.json") { "yes" } else { "" } } } | Format-Table -AutoSize
    Write-Host "Start a race with: .\replay.ps1 -Session <session_key>"
    return
}

if (-not (Test-Path .env)) { Copy-Item .env.example .env }

# update .env only for the parameters passed
function Set-EnvValue($key, $value) {
    $lines = Get-Content .env
    if ($lines -match "^$key=") { $lines = $lines -replace "^$key=.*", "$key=$value" } else { $lines += "$key=$value" }
    [IO.File]::WriteAllText("$PSScriptRoot\.env", ($lines -join "`n") + "`n")  # UTF-8 without BOM, LF line endings
}
if ($PSBoundParameters.ContainsKey("Speed"))   { Set-EnvValue "SPEED" $Speed }
if ($PSBoundParameters.ContainsKey("StartAt")) { Set-EnvValue "START_AT_MIN" $StartAt }
if ($PSBoundParameters.ContainsKey("Session")) { Set-EnvValue "RACES" $Session }

Write-Host "Stopping services and resetting race state..." -ForegroundColor Cyan
& "$PSScriptRoot\stop.ps1"

& "$PSScriptRoot\start.ps1" -GPU:$GPU -Lite:$Lite
