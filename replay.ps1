<#
.SYNOPSIS
  Rigioca la gara da capo: azzera Kafka, checkpoint Spark ed Elasticsearch, poi riavvia.
  La cache della gara (./data) e il modello Ollama restano.
.EXAMPLE
  .\replay.ps1                 # da capo, velocita' da .env
  .\replay.ps1 -Speed 2        # piu' lento (1 = tempo reale)
  .\replay.ps1 -StartAt 20     # salta i primi 20 minuti di gara
  .\replay.ps1 -Session 9515   # un'altra gara (Imola 2024)
  .\replay.ps1 -GPU -Lite      # stesse opzioni di start.ps1
  .\replay.ps1 -List           # elenca le gare disponibili (anno con -Year, default 2024)
#>
param([double]$Speed, [double]$StartAt, [int]$Session, [switch]$GPU, [switch]$Lite, [switch]$List, [int]$Year = 2024)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if ($List) { # gare disponibili su OpenF1; "in cache" = gia' scaricate in .\data (funzionano anche offline)
    $races = Invoke-RestMethod "https://api.openf1.org/v1/sessions?year=$Year&session_name=Race"
    $races | Sort-Object date_start | Select-Object session_key, @{n = "circuito"; e = { $_.circuit_short_name } }, country_name,
        @{n = "data"; e = { ([datetime]$_.date_start).ToString("yyyy-MM-dd") } },
        @{n = "in cache"; e = { if (Test-Path "data\$($_.session_key)\session.json") { "si" } else { "" } } } | Format-Table -AutoSize
    Write-Host "Avvia una gara con: .\replay.ps1 -Session <session_key>"
    return
}

if (-not (Test-Path .env)) { Copy-Item .env.example .env }

# aggiorna .env solo per i parametri passati
function Set-EnvValue($key, $value) {
    $lines = Get-Content .env
    if ($lines -match "^$key=") { $lines = $lines -replace "^$key=.*", "$key=$value" } else { $lines += "$key=$value" }
    [IO.File]::WriteAllText("$PSScriptRoot\.env", ($lines -join "`n") + "`n")  # UTF-8 senza BOM e fine riga LF
}
if ($PSBoundParameters.ContainsKey("Speed"))   { Set-EnvValue "SPEED" $Speed }
if ($PSBoundParameters.ContainsKey("StartAt")) { Set-EnvValue "START_AT_MIN" $StartAt }
if ($PSBoundParameters.ContainsKey("Session")) { Set-EnvValue "SESSION_KEY" $Session }

Write-Host "Fermo i servizi e azzero lo stato della gara..." -ForegroundColor Cyan
& "$PSScriptRoot\stop.ps1"

& "$PSScriptRoot\start.ps1" -GPU:$GPU -Lite:$Lite
