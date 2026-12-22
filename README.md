# FlyBot

A small ESP32 wheeled robot whose decisions come from a **fruit-fly-inspired spiking neural
network** running on a server, connected over **MQTT**. The robot seeks odour sources, dodges
fast-approaching objects on its own, learns from "good bot / bad bot" rewards, and shows internal
states such as hunger, fear and sleep. A live web dashboard and a Telegram bot let you watch and
train it.

College IoT project (Cloud Computing and Internet of Things). Background:
[project proposal](docs/FlyBot_Project_Proposal.md) ·
[software implementation plan](docs/FlyBot_Software_Implementation_Plan.md) ·
[current status & evidence](docs/progress.md).

## Architecture

```
  ┌──────────── ROBOT (edge) ────────────┐
  │ ESP32: 2× MQ-3, HC-SR04, LDR, battery │
  │ motors, LED, buzzer, reward buttons   │      sensors, events, status, ping, reward
  │ local reflexes: looming escape,       │ ─────────────────────────────────────────┐
  │ obstacle stop, Wi-Fi-loss fallback    │ ◄────────────────────────────────┐       │
  └───────────────────────────────────────┘  cmd/motor, cmd/manual,          │       ▼
        (or: Python simulator, same topics)   cmd/mode, cmd/sleep, pong   ┌──┴────────────────┐
                                                                          │   MQTT broker     │
                                                                          │   (Mosquitto)     │
                                                                          └──┬──────┬──────┬──┘
                    ┌────────────────────────────────────────────────────────┘      │      │
                    ▼                                                               ▼      ▼
  ┌──────────── brain program (Python) ────────────┐               ┌───────────────┐ ┌───────────┐
  │ brain : spiking network → cmd/motor, cmd/sleep,│               │ Dashboard     │ │ (browser) │
  │         brain/state, brain/weights, pong       │               │ Next.js + TS  │ │ live view,│
  │ logger: every topic → SQLite                   │               │ MQTT → SSE    │ │ controls  │
  │ bot   : Telegram alerts, /good /bad /stop      │               └───────────────┘ └───────────┘
  └────────────────────────────────────────────────┘
```

- **ESP32 → broker → brain → commands back.** The robot publishes sensor readings at 20 Hz.
  The brain runs a sensor-clocked 20 Hz control tick and publishes `cmd/motor` with a short
  time-to-live (300 ms) bound to the robot's boot ID and sensor sequence.
  If commands stop arriving, the robot falls back to local wandering.
- **Fast reflexes stay on the robot.** Looming escape and obstacle stop never wait for the cloud.
- **The Next.js server and Telegram bot connect to MQTT.** The browser receives telemetry through
  authenticated SSE and submits validated controls over same-origin HTTP. Historical and formal
  research data are served through the logger's FastAPI read API (proxied by the Next.js dashboard).
- **Programs only talk through MQTT.** The [message contract](docs/message-contract.md) defines
  every topic and payload, and the broker's access-control list decides who may publish what.
  The simulator can stand in for the robot, and the brain can move from laptop to cloud
  without code changes.
- **Deployment:** development on a Windows laptop with Mosquitto installed natively;
  production on an Azure Ubuntu VM with native Mosquitto, Caddy HTTPS and systemd. **No Docker.**

## Repository layout

| Folder | Contents |
|---|---|
| [`firmware/`](firmware/) | ESP32 firmware: PlatformIO, Arduino framework, ESP-IDF `esp-mqtt`. |
| [`brain/`](brain/) | One Python program: brain, logger (SQLite + read API) and Telegram bot modules. |
| [`sim/`](sim/) | Python simulator (digital twin) that speaks the same messages as the robot. |
| [`contract/`](contract/) | Shared Python package (`flybot_contract`): schema validation, sequence tracking and monotonic robot clock. |
| [`dashboard/`](dashboard/) | Next.js + TypeScript dashboard: live SSE view, validated controls, history and research views. |
| [`infra/`](infra/) | Mosquitto config and ACL, local start script, and Azure systemd/Caddy deployment ([`infra/azure/`](infra/azure/)). |
| [`docs/`](docs/) | Proposal, plan, [progress](docs/progress.md), [conventions](docs/conventions.md), [message contract](docs/message-contract.md), [pin map](docs/pin-map.md), audit and commissioning records. |
| [`docs/schemas/`](docs/schemas/) | JSON Schema (draft 2020-12) for every message type. |
| [`analysis/`](analysis/) | Offline Brian2 validation ([`analysis/brian2/`](analysis/brian2/)), FlyWire extraction/runtime/experiment tools ([`analysis/flywire/`](analysis/flywire/)), and planned evaluation notebooks. |

Configuration: copy [`.env.example`](.env.example) to `.env` for broker/Python services, and
[`dashboard/env.local.example`](dashboard/env.local.example) to `dashboard/.env.local` for the
dashboard. Bench firmware credentials go in `firmware/include/secrets.h`, and production firmware
credentials go in `firmware/.provision/secrets.h` (all git-ignored).

## Decisions that override the implementation plan

- One monorepo for everything.
- No Docker: Mosquitto runs natively on the laptop; the VM runs services under systemd.
- Brain, logger and Telegram bot are modules of **one** Python program (MQTT users `brain` and `bot`).
- SQLite database.
- New topics beyond the plan: `cmd/manual` (dashboard driving), `cmd/sleep` (brain → robot
  sleep/wake), `brain/sleep` (dashboard/bot → brain sleep requests) and `brain/status`
  (brain online/offline with last will, plus sensor-input health).
- `brain/control` (lesions, parameters, save/load/reset) is dashboard-only. The bot cannot use it.
- On stale sensor data the brain goes silent rather than sending stop commands, so the robot's
  watchdog puts it into local fallback.

## Status

| Phase | What | State |
|---|---|---|
| 0 | Repository, conventions, `.gitignore`, `.env.example` | ✅ done |
| 1 | Message contract + JSON Schemas | ✅ done (contract revision 11: binds movement and live mode commands to robot boot ID and sensor sequence) |
| 2 | Local Mosquitto broker with users and ACL | ✅ done (Mosquitto 2.1.4, ACL test 182/182) |
| 3 | Simulator | ✅ done (lockstep ~20× real time; mirrored edge safety, learning-experiment support and accelerated sleep synchronization) |
| 4 | Brain skeleton + rule-based baseline | ✅ done (baseline, re-measured with independent trials: 84% / 61% / 97%, see [brain/README.md](brain/README.md)) |
| 5 | Neural brain | ✅ 5.1–5.12 implemented (designed circuit: 79% / 49% / 91% in simulation; NumPy engine optimized and locally timing-accepted). 5.13A–B verified local FlyWire anatomy and the opt-in [hybrid FlyWire-derived circuit](analysis/flywire/RUNTIME.md); 5.13C frozen analysis, isolated SQLite ingestion, research view and scientific review completed (numerical findings stay private pending publication/rights clearance; designed circuit remains the default). |
| 6 | ESP32 firmware | compiled and audited offline, **not flashed** (no hardware yet): edge logic ported from the simulator and cross-checked bit for bit; actuator/command safety, production TLS verification/provisioning and revision 11 boot/sequence binding implemented (`esp32dev` and `production` images compile, native & loopback checks pass); see [docs/firmware-summary.md](docs/firmware-summary.md), [docs/firmware-readiness-audit.md](docs/firmware-readiness-audit.md) and the [bring-up checklist](docs/hardware-bringup.md) |
| 7 | Integration with the real robot | pending physical bring-up, electrical isolation checks and calibration (see [docs/hardware-bringup.md](docs/hardware-bringup.md)) |
| 8 | Logger and database | ✅ done (module of the brain program: SQLite on D:, reliability counts, CSV export, FastAPI read API, offline simulator/formal trial importer and backup/restore checks; see [brain/README.md](brain/README.md#logger-phase-8)) |
| 9 | Dashboard | ✅ done (Next.js: login, live overview, charts, brain view, controls with missing-range drive interlock, history and isolated [Research](dashboard/README.md#research-history) view; local nominal and interlock browser acceptance passed; see [dashboard/README.md](dashboard/README.md)) |
| 10 | Telegram bot | ✅ done (hardened private-chat controls, PUBACK checks, dashboard e-stop ownership protection; [live private Telegram commissioning](docs/telegram-commissioning.md) passed against the neural brain and simulator; see [brain/README.md](brain/README.md#telegram-bot-phase-10)) |
| 11 | Cloud (Azure) | ✅ commissioned on Azure Ubuntu VM (signed revision 10 release: native Mosquitto, Caddy HTTPS, systemd, digital-twin run, isolated 12-table SQLite restore; VM deallocated and external ESP32 TLS port 8883 remains blocked). Local revision 11 release rehearsal and control/timing gates passed; cloud upgrade pending; see [docs/azure-commissioning.md](docs/azure-commissioning.md), [infra/azure/README.md](infra/azure/README.md) and [docs/release-readiness.md](docs/release-readiness.md) |
| 12 | Evaluation | in progress (simulator experiment tooling, offline Brian2 comparison, trial ingestion and research dashboard done; evaluation notebooks, live trial recording and physical trials pending) |
| 13 | Hardening and demo | in progress (local acceptance suites, bring-up checklists and Azure SQLite backup/restore verified; fresh-VM recovery, full soak, failure drills and demo rehearsal pending) |

**Run everything locally:** `powershell -ExecutionPolicy Bypass -File infra\start-all.ps1` (broker, brain with
logger, logger API, dashboard; `-Sim` adds the simulator). Configure `dashboard/.env.local` and build
the dashboard once first (`cd dashboard; npm run build`).

## Known issues / later

- **Dashboard production setup.** Use HTTPS, the configured external origin and an independent
  session-signing secret. Deploy the dashboard as one Node process so all requests use the same
  session and MQTT state. See [dashboard deployment](dashboard/README.md#deployment).
- **Weight list length is not schema-checked.** JSON Schema cannot check that `brain/weights`
  `ap` and `av` each have exactly `n` items. The brain must check this before publishing, and
  receivers (dashboard, logger) must check it before use (contract §3.11).
- **Single forward ultrasonic sensor.** The robot cannot see obstacles beside it, and turning
  makes the cone sweep across walls, so the looming detector is suppressed while turning
  (`edge_config.loom_max_turn`). A rare false escape can still happen on a wall corner.
- **More collisions with the neural controller on `obstacles`.** It averages 1.79 collisions per
  trial against the baseline's 1.39 (3 base seeds × 50 trials each), although both use the same
  designed motor layer (`controllers/motor.py`). The difference must come from how each steers
  toward the odour around the obstacle, not from the avoidance rules themselves. Investigate later;
  see [Phase 5 regression](brain/README.md#phase-5-regression-after-steps-57512).
- **Pending hardware and cloud gates.** Physical ESP32 commissioning (unpowered inspection,
  independent motor-power isolation, calibration, external TLS 8883 bring-up) and the coordinated
  Azure upgrade from revision 10 to revision 11 remain open; see [docs/progress.md](docs/progress.md)
  and [docs/release-readiness.md](docs/release-readiness.md).
