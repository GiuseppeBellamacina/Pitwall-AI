# Index template f1-*: tutti i numeri come double (evita che un primo "0" mappi un campo a long e tronchi i decimali)
curl -sf -X PUT http://elasticsearch:9200/_index_template/f1 -H 'Content-Type: application/json' -d '{
  "index_patterns": ["f1-*"],
  "template": {
    "settings": { "number_of_replicas": 0 },
    "mappings": {
      "dynamic_templates": [
        { "numbers": { "match_mapping_type": "long", "mapping": { "type": "double" } } },
        { "strings": { "match_mapping_type": "string", "mapping": { "type": "keyword", "ignore_above": 1024 } } }
      ],
      "properties": { "date": { "type": "date" }, "text": { "type": "text" }, "message": { "type": "text" } }
    }
  }
}' && echo " template ok"
