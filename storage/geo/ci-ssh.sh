#!/usr/bin/env bash
# Verify the SSH transport against an isolated loopback server on the B runner.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]]
umask 077
dir=$(mktemp -d "$RUNNER_TEMP/ssh-XXXXXXXX")
source_dir="$RUNNER_TEMP/transfer/live"
test -s "$source_dir/receipts"
ssh-keygen -q -t ed25519 -N '' -f "$dir/host"
ssh-keygen -q -t ed25519 -N '' -f "$dir/client"
printf 'restrict,command="%s -ro %s" %s\n' "$(command -v rrsync)" "$source_dir" "$(cat "$dir/client.pub")" > "$dir/authorized_keys"
printf '[127.0.0.1]:22222 %s\n' "$(cat "$dir/host.pub")" > "$dir/known_hosts"
cat > "$dir/server.conf" <<EOF
ListenAddress 127.0.0.1
Port 22222
HostKey $dir/host
PidFile $dir/pid
AllowUsers $(id -un)
PermitRootLogin no
AuthenticationMethods publickey
PasswordAuthentication no
KbdInteractiveAuthentication no
DisableForwarding yes
AuthorizedKeysFile $dir/authorized_keys
EOF
cat > "$dir/client.conf" <<EOF
Host sales-archive
    HostName 127.0.0.1
    Port 22222
    IdentityFile $dir/client
    IdentitiesOnly yes
    UserKnownHostsFile $dir/known_hosts
EOF
printf '#!/bin/sh\nexec /usr/bin/ssh -F "%s/client.conf" "$@"\n' "$dir" > "$dir/ssh"
chmod 700 "$dir/ssh"
sudo mkdir -p /run/sshd
sudo /usr/sbin/sshd -f "$dir/server.conf"
trap 'sudo kill "$(sudo cat "$dir/pid")"' EXIT
PATH="$dir:$PATH" bash ../geo/receive.sh --ssh sales-archive
for file in "$source_dir"/*.age; do
    cmp "$file" ".runtime/geo-in/${file##*/}"
done
test ! -e .runtime/geo-in/receipts
