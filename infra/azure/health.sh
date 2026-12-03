#!/usr/bin/env bash
set -euo pipefail

systemctl is-active mosquitto flybot-brain flybot-history flybot-dashboard caddy
sudo ss -lntp '( sport = :1883 or sport = :8883 or sport = :3000 or sport = :8000 or sport = :80 or sport = :443 )'
curl --fail --show-error --silent --max-time 5 http://127.0.0.1:8000/api/health
printf '\n'
curl --fail --show-error --silent --max-time 5 --output /dev/null http://127.0.0.1:3000/
