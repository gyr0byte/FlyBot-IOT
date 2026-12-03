#!/usr/bin/env bash
set -euo pipefail

# Keep this selection shared by production staging and the preflight rehearsal.
git archive --format=tar "$1" -- \
    brain/flybot_brain brain/config brain/circuits/designed brain/requirements.txt \
    contract/flybot_contract docs/message-contract.md 'docs/schemas/*.schema.json' \
    dashboard/app dashboard/components dashboard/lib dashboard/next.config.ts \
    dashboard/package.json dashboard/package-lock.json dashboard/proxy.ts dashboard/tsconfig.json \
    infra/azure/check-broker.py infra/azure/check-release.py
