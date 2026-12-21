<#
Restore a nightly dump (spec 018 FR-007) into a database of the running postgres container.

  .\scripts\restore.ps1 -Dump backups\rag_assistant-20261221-020000.dump -Database restore_check
  .\scripts\restore.ps1 -Dump <file> -Database rag_assistant -Replace   # overwrite the live DB

Without -Replace the target must not exist yet: it is created, restored and its row counts
printed, so you can compare them with the live database. -Replace drops and recreates the target
(stop api, telegram and the ingestion worker first). Never prints any row content.
#>
param(
  [Parameter(Mandatory = $true)][string]$Dump,
  [Parameter(Mandatory = $true)][ValidatePattern('^[a-z_][a-z0-9_]{0,62}$')][string]$Database,
  [string]$Container = "build_crew-postgres-1",
  [switch]$Replace
)
$ErrorActionPreference = "Stop"
if (-not (Test-Path $Dump)) { throw "Dump not found: $Dump" }

$exists = docker exec $Container psql -U rag_owner -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '$Database'"
if ($exists -eq "1") {
  if (-not $Replace) { throw "Database $Database exists. Use another name, or -Replace to overwrite it." }
  docker exec $Container psql -U rag_owner -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE `"$Database`" WITH (FORCE)" | Out-Null
}
docker exec $Container psql -U rag_owner -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE `"$Database`"" | Out-Null

docker cp $Dump "${Container}:/tmp/restore.dump"
docker exec $Container pg_restore -U rag_owner -d $Database --no-owner --role=rag_owner --exit-on-error /tmp/restore.dump
docker exec $Container rm -f /tmp/restore.dump
# pg_dump does not carry database-level settings: re-apply the search path of migration 0005,
# without which every unqualified query (the whole app) fails on the restored database.
docker exec $Container psql -U rag_owner -d postgres -v ON_ERROR_STOP=1 -c "ALTER DATABASE `"$Database`" SET search_path = rag, public" | Out-Null
docker exec $Container psql -U rag_owner -d $Database -c "SELECT 'tenants' AS t, count(*) FROM tenants UNION ALL SELECT 'users', count(*) FROM users UNION ALL SELECT 'documents', count(*) FROM documents UNION ALL SELECT 'chunks', count(*) FROM chunks UNION ALL SELECT 'version ' || version_num, 0 FROM alembic_version"
Write-Host "Restored $Dump into $Database."
