#!/bin/sh
# Nightly database backup (spec 018 FR-007). Runs in the `backup` compose service (postgres image).
#   backup.sh          loop: one dump every night at BACKUP_HOUR_UTC (default 02), keep 7 days
#   backup.sh once     one dump now (also used by the restore drill)
# Dumps: /backups/rag_assistant-YYYYmmdd-HHMMSS.dump (custom format, pg_restore), and since spec 020
# one per tenant database too (/backups/rag_<slug>-....dump, from tenants.database_name). Written
# to a .tmp file first, so a half-written dump never looks like a good one. Never prints data.
set -eu
DB="${PGDATABASE:-rag_assistant}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-7}"
HOUR="${BACKUP_HOUR_UTC:-02}"

dump_one() {
  name="$1"
  stamp=$(date -u +%Y%m%d-%H%M%S)
  out="/backups/${name}-${stamp}.dump"
  pg_dump -h "${PGHOST:-postgres}" -U "${PGUSER:-rag_owner}" -d "$name" -Fc -f "$out.tmp"
  mv "$out.tmp" "$out"
  # Older than KEEP_DAYS days: removed. Only our own dump names are touched.
  find /backups -maxdepth 1 -name "${name}-*.dump" -mtime +"$((KEEP_DAYS - 1))" -delete
  find /backups -maxdepth 1 -name "${name}-*.dump.tmp" -mmin +120 -delete
  echo "backup ok: $(basename "$out") ($(wc -c < "$out") bytes)"
}

dump() {
  dump_one "$DB"
  # Spec 020: every tenant database named in the directory (names are CHECKed: rag_[a-z0-9_]).
  for tenant_db in $(psql -h "${PGHOST:-postgres}" -U "${PGUSER:-rag_owner}" -d "$DB" -tAc \
      "SELECT database_name FROM rag.tenants WHERE database_name IS NOT NULL ORDER BY 1"); do
    dump_one "$tenant_db"
  done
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
