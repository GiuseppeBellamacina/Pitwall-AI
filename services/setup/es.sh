# Retention: daily indices (f1-<topic>-YYYY.MM.dd, by ingestion day) deleted after 2 days, since races loop forever
curl -sf -X PUT http://elasticsearch:9200/_ilm/policy/f1-retention -H 'Content-Type: application/json' -d '{
  "policy": { "phases": { "delete": { "min_age": "2d", "actions": { "delete": {} } } } }
}' && echo " ilm ok"
# Index template f1-*: map all numbers as double (otherwise a first "0" maps the field to long and truncates decimals)
curl -sf -X PUT http://elasticsearch:9200/_index_template/f1 -H 'Content-Type: application/json' -d '{
  "index_patterns": ["f1-*"],
  "template": {
    "settings": { "number_of_replicas": 0, "index.lifecycle.name": "f1-retention" },
    "mappings": {
      "dynamic_templates": [
        { "numbers": { "match_mapping_type": "long", "mapping": { "type": "double" } } },
        { "strings": { "match_mapping_type": "string", "mapping": { "type": "keyword", "ignore_above": 1024 } } }
      ],
      "properties": { "date": { "type": "date" }, "text": { "type": "text" }, "message": { "type": "text" } }
    }
  }
}' && echo " template ok"
