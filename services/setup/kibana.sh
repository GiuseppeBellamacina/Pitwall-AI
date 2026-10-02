# One data view per topic, over its daily indices; the race time ("date") is the time field
for i in f1-timing f1-insights f1-events f1-commentary f1-race_control f1-weather f1-telemetry-agg f1-dlq; do
  curl -s -X POST http://kibana:5601/api/data_views/data_view -H 'kbn-xsrf: true' -H 'Content-Type: application/json' \
    -d "{\"override\": true, \"data_view\": {\"id\": \"$i\", \"title\": \"$i-*\", \"name\": \"$i\", \"timeFieldName\": \"date\"}}" > /dev/null && echo "data view $i"
done
