#!/usr/bin/env bash
set -euo pipefail
src="/import/$1.age"
[[ -s "$src" ]] || exit 1
umask 077
tmp=$(mktemp "$2.XXXXXXXX")
trap 'rm -f -- "$tmp"' EXIT
age -d -i /identity "$src" | gzip -dc > "$tmp"
mv -f "$tmp" "$2"
