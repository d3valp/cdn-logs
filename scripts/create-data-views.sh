#!/usr/bin/env bash
# Creates the 4 Kibana data views (index patterns) via the Data Views API.
# Run this once, after `docker compose up -d` and after you've seeded some
# data (a data view needs at least a matching index to pick up field types
# cleanly, though it will also create against an empty pattern).
#
# Usage: scripts/create-data-views.sh
set -euo pipefail

KIBANA_URL="${KIBANA_URL:-http://localhost:5601}"

create_view() {
  local title="$1"
  local name="$2"
  echo "Creating data view: $name ($title)"
  curl -s -X POST "$KIBANA_URL/api/data_views/data_view" \
    -H "kbn-xsrf: true" \
    -H "Content-Type: application/json" \
    -d "{\"data_view\":{\"title\":\"$title\",\"name\":\"$name\",\"timeFieldName\":\"@timestamp\"}}" \
    | python3 -c "import sys,json; d=json.load(sys.stdin); print('  ->', d.get('data_view',{}).get('id', d))"
}

create_view "cdn-logs-access-*"     "CDN Access"
create_view "cdn-logs-cache-*"      "CDN Cache"
create_view "cdn-logs-health-*"     "CDN Origin Health"
create_view "cdn-logs-deadletter-*" "CDN Dead Letter"

echo "Done. Open $KIBANA_URL and check Stack Management > Data Views."
