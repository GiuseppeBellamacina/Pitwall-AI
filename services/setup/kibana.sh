# One data view per topic, over its daily indices. The time field is @timestamp (ingestion time), so the default
# "Last 15 minutes" shows the live data; "date" is the race time (2024), which would show nothing in Kibana's default range.
for i in f1-timing f1-insights f1-events f1-commentary f1-race_control f1-weather f1-telemetry-agg f1-dlq; do
  curl -s -X POST http://kibana:5601/api/data_views/data_view -H 'kbn-xsrf: true' -H 'Content-Type: application/json' \
    -d "{\"override\": true, \"data_view\": {\"id\": \"$i\", \"title\": \"$i-*\", \"name\": \"$i\", \"timeFieldName\": \"@timestamp\"}}" > /dev/null && echo "data view $i"
done
# Saved searches + the "PitWall AI: live" dashboard (generated file, see kibana-objects.ndjson)
curl -s -X POST "http://kibana:5601/api/saved_objects/_import?overwrite=true" -H 'kbn-xsrf: true' -F file=@/setup/kibana-objects.ndjson | head -c 300; echo
# Open Kibana on the dashboard, last 15 minutes, refreshing every 5 s
curl -s -X POST http://kibana:5601/api/kibana/settings -H 'kbn-xsrf: true' -H 'Content-Type: application/json' \
  -d '{"changes": {"defaultRoute": "/app/dashboards#/view/pitwall-live", "timepicker:timeDefaults": "{\"from\":\"now-15m\",\"to\":\"now\"}", "timepicker:refreshIntervalDefaults": "{\"pause\":false,\"value\":5000}"}}' > /dev/null && echo "kibana defaults"
