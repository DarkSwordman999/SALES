#!/usr/bin/env bash
# PostgreSQL retries nonzero exits. Publish complete, immutable files only.
set -euo pipefail
umask 077
dst="/export/$2.age"
if [[ -f "$dst" ]]; then
    # A previous invocation may have been interrupted after linking the file.
    cmp -s <(sha256sum < "$1") "$dst.sha256"
    exit
fi
tmp=$(mktemp /export/.wal-XXXXXXXX)
trap 'rm -f -- "$tmp" "$tmp.sha256"' EXIT
sha256sum < "$1" > "$tmp.sha256"
gzip -1c "$1" | age -R /recipient > "$tmp"
chmod 444 "$tmp" "$tmp.sha256"
mv "$tmp.sha256" "$dst.sha256"
ln "$tmp" "$dst"
