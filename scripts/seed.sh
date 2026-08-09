#!/usr/bin/env bash
# THE one seed command.
#
# Usage:
#   scripts/seed.sh              # deterministic batch of 5000 events, then exit
#   scripts/seed.sh --batch 2000 # smaller/larger deterministic batch
#   scripts/seed.sh --continuous # ~20 events/s until Ctrl-C
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ "${1:-}" == "--continuous" ]]; then
  echo "Starting continuous generator (Ctrl-C to stop)..."
  python3 generator/generate.py
else
  BATCH="5000"
  if [[ "${1:-}" == "--batch" && -n "${2:-}" ]]; then
    BATCH="$2"
  fi
  echo "Seeding a deterministic batch of $BATCH events into logs/ ..."
  python3 generator/generate.py --batch "$BATCH"
  echo "Done. Logstash (already running and tailing logs/) will pick these up within a few seconds."
fi
