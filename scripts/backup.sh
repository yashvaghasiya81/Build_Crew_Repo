#!/bin/sh
# Nightly database backup (spec 018 FR-007). Runs in the `backup` compose service (postgres image).
#   backup.sh          loop: one dump every night at BACKUP_HOUR_UTC (default 02), keep 7 days
#   backup.sh once     one dump now (also used by the restore drill)
# Dumps: /backups/rag_assistant-YYYYmmdd-HHMMSS.dump (custom format, pg_restore). Written to a
# .tmp file first, so a half-written dump never looks like a good one. Never prints data.
set -eu
DB="${PGDATABASE:-rag_assistant}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-7}"
HOUR="${BACKUP_HOUR_UTC:-02}"

dump() {
  stamp=$(date -u +%Y%m%d-%H%M%S)
  out="/backups/${DB}-${stamp}.dump"
  pg_dump -h "${PGHOST:-postgres}" -U "${PGUSER:-rag_owner}" -d "$DB" -Fc -f "$out.tmp"
  mv "$out.tmp" "$out"
  # Older than KEEP_DAYS days: removed. Only our own dump names are touched.
  find /backups -maxdepth 1 -name "${DB}-*.dump" -mtime +"$((KEEP_DAYS - 1))" -delete
  find /backups -maxdepth 1 -name "${DB}-*.dump.tmp" -mmin +120 -delete
  echo "backup ok: $(basename "$out") ($(wc -c < "$out") bytes)"
}

if [ "${1:-}" = "once" ]; then
  dump
  exit 0
fi

until pg_isready -h "${PGHOST:-postgres}" -U "${PGUSER:-rag_owner}" -q; do sleep 2; done
while true; do
  now=$(date -u +%s)
  next=$(date -u -d "$(date -u +%Y-%m-%d) ${HOUR}:00:00" +%s)
  [ "$next" -le "$now" ] && next=$((next + 86400))
  sleep $((next - now))
  dump || echo "backup failed"
done
