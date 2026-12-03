#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || ! $1 =~ ^[0-9a-f]{40}$ || $EUID != 0 ]]; then
    printf 'Usage: sudo bash infra/azure/activate-release.sh <full staged Git SHA>\n' >&2
    exit 2
fi
target="/opt/flybot/releases/$1"
[[ -f $target/.ready && $(stat -c %u "$target") == 0 && ! -L $target ]]

# Stop release consumers before switching. Leave the broker and its retained state in place.
systemctl stop flybot-dashboard.service flybot-history.service flybot-brain.service
previous=$(readlink /opt/flybot/current || true)
slot=$(mktemp -d /opt/flybot/.activate.XXXXXXXX)
trap 'rm -f -- "$slot/current"; rmdir -- "$slot"' EXIT
ln -s -- "$target" "$slot/current"
mv -T -- "$slot/current" /opt/flybot/current
printf 'Previous release: %s\nActive release: %s\n' "$previous" "$target"
systemctl start flybot-brain.service flybot-history.service flybot-dashboard.service
