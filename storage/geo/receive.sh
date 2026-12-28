#!/usr/bin/env bash
# Pull immutable ciphertext only. rsync publishes each file by rename.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../deploy"
test -s .runtime/identity
exec 9>.runtime/geo-receive.lock
flock -n 9 || exit 75
case "${1:-}" in
    --local)
        [[ ${2:-} == /* && -d $2 ]]
        source="$2/"
        ;;
    --ssh)
        [[ ${2:-} =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]]
        source="$2:./"
        ;;
    *) echo 'Use --ssh <pinned SSH alias> or --local <absolute trusted export>' >&2; exit 2 ;;
esac
mkdir -p .runtime/geo-in
chmod 755 .runtime/geo-in
rsync -rtp --ignore-existing --timeout=90 --chmod=F444,D755 \
    -e 'ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10' \
    --include='/base.tar.gz.age' --include='/????????????????????????.age' \
    --include='/????????.history.age' --exclude='*' -- "$source" .runtime/geo-in/
