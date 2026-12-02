# FlyBot repository instructions

## Work within the existing design

- FlyBot is an ESP32 wheeled robot with a spiking controller inspired by the Drosophila olfactory pathway. The monorepo includes the Python brain, SQLite logger and Telegram bot modules, Python digital twin, ESP32 firmware, Next.js/TypeScript dashboard and native Mosquitto configuration. Production is planned for Ubuntu on Azure with systemd. Keep the setup Docker-free.
- Preserve the MQTT boundary. The simulator and robot must be interchangeable for their MQTT peers. Follow [conventions](docs/conventions.md) and the [message contract](docs/message-contract.md), with [JSON Schemas](docs/schemas/) and the shared Python [contract package](contract/). Keep validation strict and the ACL aligned with the contract. The dashboard serves historical data through the logger's read API.
- Keep obstacle stop, looming escape and habituation, command expiry, watchdog and fallback local to the edge. Follow the [pin map](docs/pin-map.md) and use the established PlatformIO/Arduino-ESP32 and ESP-IDF `esp-mqtt` stack.
- The live controller uses the custom NumPy leaky integrate-and-fire engine and data-driven circuits. The designed mushroom-body learning rule uses dopamine-gated synaptic depression. Brian2 is used for offline validation. Preserve [circuit provenance](brain/README.md#circuit-file-format-version-1).
- Read [progress](docs/progress.md) for evidence and open work, [CLAUDE.md](CLAUDE.md) for the companion instructions, and component READMEs for execution details. Treat the proposal and original plan as historical where they conflict with current code or later decisions.
- Obtain explicit approval before changing the MQTT contract, core architecture, experimental methodology, agreed scope, biological learning rules, hardware pins or deployment architecture. For an approved contract change, update the specification and schemas first, then keep implementations, fixtures and permissions consistent. Keep routine changes targeted and avoid speculative fixes or unjustified dependencies.

## Keep all development storage on D:

- Inspect the current environment before running anything that writes. Keep virtual environments, pip and npm caches, PlatformIO packages and toolchains, Playwright browsers, scratch files, logs, databases, datasets, simulation outputs, build artifacts and new tools on D:.
- Use process-local `TEMP` and `TMP` on D:, such as the ignored repository `.tmp/`. Check `PIP_CACHE_DIR`, `PYTHONPYCACHEPREFIX`, `npm_config_cache`, `PLATFORMIO_CORE_DIR` and `PLAYWRIGHT_BROWSERS_PATH` as relevant. Use `python -B` for ad hoc checks. Follow the existing paths in [infra](infra/README.md), [firmware](firmware/README.md) and [dashboard](dashboard/README.md).
- Report any operation that requires writing development data to C:. Leave global settings and IDE configuration alone.

## Verify changes and preserve experimental evidence

- Run the relevant existing checks for each implementation change and capture the actual `$LASTEXITCODE` immediately after each native command in PowerShell. Use focused checks for documentation. Never weaken assertions or suppress failures to produce a pass.
- The brain and simulator pytest configurations include `contract/tests`. Run broker-backed checks with the documented local broker and avoid concurrent suites on the same broker. Firmware checks include `pio test -e native` and `pio run -e esp32dev`. Dashboard checks include `npm run typecheck`, `npm run build` and the documented smoke tests as appropriate.
- Preserve seeds, protocols, controls and existing outputs. Document approved changes to experiments and retain negative and null results. Label simulation, mocked integration, bench results and production verification accurately. Describe the neural controller as biologically inspired and claim measured connectivity only with traceable source data, attribution and validation.

## Git and secrets

- Work on the agreed branch and inspect the tree, index, untracked files and upstream state before changing anything. Preserve existing work and the developer's Git identity and signing configuration. Report branch or staging conflicts before modifying shared state. Avoid history rewrites and destructive Git commands.
- For each completed logical unit, verify the change, review the diff, stage only task files, scan the staged change, and make one conventional commit. For substantive Codex-assisted work, include exactly one of the following trailers, separated from preceding text by a blank line, then verify the commit and tree.

  ```text
  Co-authored-by: Codex <267193182+codex@users.noreply.github.com>
  ```

- Before declaring a branch ready to push, scan `origin/main..HEAD` commit by commit and as a combined diff. Review additions even if a later commit deletes them. Check for real env files, tokens, password files, private keys or TLS material, `secrets.h`, databases, raw FlyWire data, caches, build outputs and ignored local state. Compare known local secret values privately where accessible. Approved sanitized examples may be tracked. Report scan coverage and limits. On a hit, stop and report only the location and redacted category. Never print secret values or rewrite history automatically.
- The human developer pushes `main`.
