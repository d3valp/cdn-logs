#!/bin/sh
# Applies every index template in this directory to Elasticsearch.
# Run automatically by the `es-setup` service in docker-compose.yml, before
# Logstash is allowed to start — so the FIRST document ever written already
# hits an explicit mapping, never a dynamically-guessed one.
set -e

ES_URL="${ES_URL:-http://elasticsearch:9200}"

echo "Waiting for Elasticsearch at $ES_URL ..."
until curl -sf "$ES_URL/_cluster/health" > /dev/null; do
  sleep 2
done

for f in /mappings/*.json; do
  name=$(basename "$f" .json)
  echo "Applying template: $name"
  curl -sf -X PUT "$ES_URL/_index_template/$name" \
    -H "Content-Type: application/json" \
    --data-binary "@$f" \
    | sed 's/^/  -> /'
  echo
done

echo "All templates applied."
