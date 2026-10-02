<#
.SYNOPSIS
  Ferma PitWall AI e azzera lo stato della gara (Kafka, checkpoint Spark, Elasticsearch).
  Lo stato va sempre azzerato: alla ripartenza il replayer ricomincia da capo, e con lo stato vecchio
  il tempo degli eventi tornerebbe indietro (watermark e stato di Spark si corromperebbero).
  La cache delle gare (./data) e il modello Ollama restano.
.EXAMPLE
  .\stop.ps1
#>
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile ai down
foreach ($v in "pitwall_kafka", "pitwall_spark-checkpoints", "pitwall_es") { docker volume rm $v *> $null }
Write-Host "PitWall fermato (cache ./data e modello Ollama conservati)." -ForegroundColor Green
