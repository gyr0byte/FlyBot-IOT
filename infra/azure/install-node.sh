#!/usr/bin/env bash
set -euo pipefail
[[ $(uname -s) == Linux && $(uname -m) == x86_64 && $EUID != 0 ]]

# The exact archive and checksum are from the signed Node.js v24.23.0 release.
runtime=node-v24.23.0-linux-x64
sha256=2fc22187ff0f84142061112bb34fa8e1f5161172f0735b8aa98ba45917fa2369
destination="/opt/flybot/runtimes/$runtime"
if [[ -e $destination ]]; then
    [[ $("$destination/bin/node" --version) == v24.23.0 ]]
    printf 'Node is already installed at %s\n' "$destination"
    exit 0
fi

scratch=$(mktemp -d)
archive="$scratch/$runtime.tar.xz"
trap 'rm -f -- "$archive"; rmdir -- "$scratch"' EXIT
curl --fail --show-error --silent --proto '=https' --location \
    --output "$archive" "https://nodejs.org/dist/v24.23.0/$runtime.tar.xz"
printf '%s  %s\n' "$sha256" "$archive" | sha256sum --check

# The temporary install directory stays beside the target for an atomic rename.
stage=$(sudo mktemp -d /opt/flybot/runtimes/.node.XXXXXXXX)
sudo tar -xJf "$archive" -C "$stage" --strip-components=1 --no-same-owner --no-same-permissions
sudo chmod 0755 "$stage"
[[ $("$stage/bin/node" --version) == v24.23.0 ]]
sudo mv -T -- "$stage" "$destination"
printf 'Installed Node at %s\n' "$destination"
