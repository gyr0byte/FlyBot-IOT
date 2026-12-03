#!/usr/bin/env bash
set -euo pipefail
umask 022

if [[ $# != 1 || ! $1 =~ ^[0-9a-f]{40}$ || $EUID == 0 ]]; then
    printf 'Run as the deployment operator: bash infra/azure/stage-release.sh <full verified Git SHA>\n' >&2
    exit 2
fi
[[ $(uname -s) == Linux && $(uname -m) == x86_64 ]]
commit=$(git rev-parse --verify "$1^{commit}")
release="/opt/flybot/releases/$commit"
node_dir=/opt/flybot/runtimes/node-v24.23.0-linux-x64
[[ $("$node_dir/bin/node" --version) == v24.23.0 ]]
python3.12 -B -c 'import sys; assert sys.version_info[:2] == (3, 12)'

# Refuse to replace an existing release, including a partial build.
sudo mkdir --mode=0700 -- "$release"
sudo chown "$(id -u):$(id -g)" "$release"
bash "$(dirname "$0")/archive-release.sh" "$commit" | tar -xf - -C "$release"
ln -s -- "$node_dir" "$release/.node"
python3.12 -m venv "$release/.venv"
py="$release/.venv/bin/python"
"$py" -B -m pip install --only-binary=:all: -r "$release/brain/requirements.txt"
"$py" -B -m pip check

"$py" -IB "$release/infra/azure/check-release.py"

(
    cd "$release/dashboard"
    export PATH="$node_dir/bin:$PATH" NEXT_TELEMETRY_DISABLED=1
    unset DASHBOARD_PASSWORD DASHBOARD_SESSION_SECRET MQTT_DASHBOARD_PASS NODE_PATH
    npm ci
    npm run typecheck
    npm run build
    mkdir -p .next/cache
)

# Only sealed, root-owned releases may be activated. Python venv shebangs keep their original paths.
sudo chown -hR root:root "$release"
sudo chmod 0755 "$release"
sudo touch "$release/.ready"
printf 'Release ready for explicit activation: %s\n' "$release"
