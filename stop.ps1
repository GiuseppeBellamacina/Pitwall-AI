<#
.SYNOPSIS
  Stops PitWall AI and resets the race state (Kafka, Spark checkpoints, Elasticsearch).
  The state is always reset: on restart the replayer begins from the start, and with old state
  event time would go backwards (corrupting Spark watermarks and state).
  The race cache (./data) and the Ollama model are kept.
.EXAMPLE
  .\stop.ps1
#>
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

docker compose down --remove-orphans  # also removes GPU-mode containers (ollama)
foreach ($v in "pitwall_kafka", "pitwall_spark-checkpoints", "pitwall_es", "pitwall_tts-audio") { docker volume rm $v *> $null }
Write-Host "PitWall stopped (./data cache and Ollama model kept)." -ForegroundColor Green
