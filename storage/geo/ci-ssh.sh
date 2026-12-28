#!/usr/bin/env bash
# Verify the SSH transport against an isolated loopback server on the B runner.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]]
umask 077
# Keep authorized_keys under a mode-0700 directory in the real runner home,
# with StrictModes enabled. GitHub-hosted runners use a locked password;
# PAM permits public-key authentication without enabling password login.
install -d -m 700 "$HOME/.ssh"
dir=$(mktemp -d "$HOME/.ssh/sales-ci-XXXXXXXX")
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
PubkeyAuthentication yes
UsePAM yes
StrictModes yes
LogLevel VERBOSE
PasswordAuthentication no
KbdInteractiveAuthentication no
DisableForwarding yes
AuthorizedKeysFile $dir/authorized_keys
EOF
cat > "$dir/client.conf" <<EOF
Host sales-archive
    HostName 127.0.0.1
    User $(id -un)
    Port 22222
    BatchMode yes
    IdentityFile $dir/client
    IdentitiesOnly yes
    UserKnownHostsFile $dir/known_hosts
EOF
printf '#!/bin/sh\nexec /usr/bin/ssh -F "%s/client.conf" "$@"\n' "$dir" > "$dir/ssh"
chmod 700 "$dir/ssh"
sudo mkdir -p /run/sshd
sudo /usr/sbin/sshd -t -f "$dir/server.conf"
sudo /usr/sbin/sshd -E "$dir/server.log" -f "$dir/server.conf"
cleanup() {
    local rc=$?
    if (( rc != 0 )); then
        sudo tail -n 40 "$dir/server.log" >&2 || true
    fi
    sudo kill "$(sudo cat "$dir/pid")" || true
    exit "$rc"
}
trap cleanup EXIT
PATH="$dir:$PATH" bash ../geo/receive.sh --ssh sales-archive
for file in "$source_dir"/*.age; do
    cmp "$file" ".runtime/geo-in/${file##*/}"
done
test ! -e .runtime/geo-in/receipts
