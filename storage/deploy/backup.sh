#!/usr/bin/env bash
# BACKUP_DIR must point to a dedicated, access-controlled backup filesystem.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
: "${BACKUP_DIR:?absolute backup directory required}" "${AGE_RECIPIENT:?age public recipient required}"
[[ "$BACKUP_DIR" = /* && "$AGE_RECIPIENT" = age1* ]]
mkdir -p "$BACKUP_DIR"
tmp=$(mktemp "$BACKUP_DIR/.sales-XXXXXXXX")
trap 'rm -f -- "$tmp"' EXIT
destination="$BACKUP_DIR/sales-$(date -u +%Y%m%dT%H%M%SZ)-${tmp##*-}.dump.age"
docker compose exec -T postgres pg_dump -U postgres -d sales -Fc \
  --exclude-table='bridge.batch_*' | age -r "$AGE_RECIPIENT" > "$tmp"
test -s "$tmp"
mv -- "$tmp" "$destination"
(cd "$BACKUP_DIR" && sha256sum "${destination##*/}" > "${destination##*/}.sha256")
printf '%s\n' "$destination"
