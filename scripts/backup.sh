#!/usr/bin/env bash
# Backup the Real-Connect Postgres database.
# Usage: ./scripts/backup.sh [output_dir]
# Requires: pg_dump client matching the server major version (e.g. PostgreSQL
# 17 tools for a PG17 server), DATABASE_URL or PG* env vars.
# If multiple versions are installed, put the matching bin dir on PATH first.
set -euo pipefail

OUTPUT_DIR="${1:-./backups}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DUMP_FILE="${OUTPUT_DIR}/realconnect_${TIMESTAMP}.dump"

mkdir -p "${OUTPUT_DIR}"

if [ -n "${DATABASE_URL:-}" ]; then
  pg_dump "${DATABASE_URL}" -Fc -f "${DUMP_FILE}"
else
  pg_dump -Fc -f "${DUMP_FILE}" \
    -h "${PGHOST:-localhost}" -p "${PGPORT:-5432}" \
    -U "${PGUSER:-realconnect}" -d "${PGDATABASE:-realconnect}"
fi

echo "Backup written to ${DUMP_FILE}"
