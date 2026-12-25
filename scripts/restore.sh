#!/usr/bin/env bash
# Restore a Real-Connect Postgres backup created by backup.sh.
# WARNING: drops and recreates the target database contents.
# Usage: ./scripts/restore.sh <dump_file>
set -euo pipefail

DUMP_FILE="${1:?Usage: restore.sh <dump_file>}"
[ -f "${DUMP_FILE}" ] || { echo "Dump file not found: ${DUMP_FILE}"; exit 1; }

if [ -n "${DATABASE_URL:-}" ]; then
  pg_restore --clean --if-exists --no-owner -d "${DATABASE_URL}" "${DUMP_FILE}"
else
  pg_restore --clean --if-exists --no-owner -Fc \
    -h "${PGHOST:-localhost}" -p "${PGPORT:-5432}" \
    -U "${PGUSER:-realconnect}" -d "${PGDATABASE:-realconnect}" \
    "${DUMP_FILE}"
fi

echo "Restore complete from ${DUMP_FILE}"
