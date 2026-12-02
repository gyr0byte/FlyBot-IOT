# FlyBot implementation and verification status

FlyBot is an ESP32 wheeled robot for the Cloud Computing and the Internet of Things module. It uses a spiking controller inspired by the Drosophila olfactory pathway to study navigation, associative learning and edge–cloud behaviour. The current circuit is a designed model of selected pathways.

## Repository snapshot

On 2026-12-02, before the onboarding documentation changes, the checkout at `D:\Python\FlyBot` was on `main` with no staged, unstaged or untracked files outside the ignore rules. Local `HEAD`, cached `origin/main` and the live GitHub `main` all resolved to `5edca9250813d1e93949193c90b313f893eeeb6a` (0 ahead, 0 behind). Direct `git ls-remote` could not connect from the shell. GitHub's commit lookup for `main` verified the live SHA. The initial tip matches the [remote commit](https://github.com/gyr0byte/FlyBot-IOT/commit/5edca9250813d1e93949193c90b313f893eeeb6a).

Repository attributes specify LF for text and CRLF for Windows scripts. The checkout uses `core.autocrlf=true` and SSH commit signing. Ignore rules cover secrets, local runtime state, datasets and build products.

## Architecture and stack

| Component | Implemented architecture and evidence |
| --- | --- |
| Messaging | Native Windows Mosquitto with authenticated MQTT and WebSocket listeners, role ACLs and separate loopback/LAN configs. The [revision 10 contract](message-contract.md) and [Draft 2020-12 schemas](schemas/) define topics, validation, sequencing, clocks and timing. The shared Python validator is in [`contract/`](../contract/). |
| Edge | ESP32 C++ under PlatformIO, Arduino-ESP32, FreeRTOS and ESP-IDF `esp-mqtt`. TB6612FNG motor driver, dual MQ-3 channels, ultrasonic ranger, light and battery sensing. Local obstacle stop, looming escape, habituation, command TTL, 500 ms command watchdog and fallback run without a cloud round trip. See [firmware](../firmware/README.md), [`tasks.cpp`](../firmware/src/tasks.cpp) and the [pin map](pin-map.md). |
| Digital twin | Python, Paho MQTT, seeded YAML scenarios, pygame view, real-time and lockstep modes, CSV batch tools. It uses the robot's MQTT messages and mirrors edge logic. See [simulator](../sim/README.md), [`runner.py`](../sim/flybot_sim/runner.py) and [`edge.py`](../sim/flybot_sim/edge.py). |
| Brain, logging and bot | One Python project with a sensor-clocked controller, rule-based baseline, NumPy LIF engine and data-driven circuits. The mushroom-body model uses dopamine-gated synaptic depression. The logger writes SQLite and serves a loopback FastAPI read API. Telegram long-polls and uses its own MQTT role. See [brain](../brain/README.md), [`__main__.py`](../brain/flybot_brain/__main__.py), [`logger/`](../brain/flybot_brain/logger/) and [`bot/`](../brain/flybot_brain/bot/). |
| Dashboard | Next.js 16, React and TypeScript with session login. Browser MQTT over WebSockets handles live data and control. Server routes proxy historical reads to FastAPI. See [dashboard](../dashboard/README.md) and [`dashboard/app/`](../dashboard/app/). |
| Analysis and deployment | [Offline Brian2 scripts](../analysis/README.md) compare neural firing rates. [Local launch and broker configuration](../infra/README.md) are implemented. Azure Ubuntu with systemd is the deployment plan. |

## Phase status

Testing below refers to recorded repository evidence unless stated otherwise. No physical robot or production verification was found. The current availability of the board and components is unknown.

| Phase | Implementation and verification |
| --- | --- |
| 0 · Project setup | Conventions, shared repo, ignore rules and sanitized environment examples present. D: tooling paths are documented. |
| 1 · MQTT contract | Revision 10 implemented. Contract, schema, ACL and strict parser coverage exists in [`contract/tests/`](../contract/tests/) and the firmware checks. |
| 2 · Broker | Native Mosquitto configuration, generated ACL and password setup present. The [infra README](../infra/README.md) records 182/182 local ACL tests. |
| 3 · Digital twin | Interactive and headless simulation, mirrored edge safety and lockstep implemented. Local unit and real-broker simulation tests are recorded in the [simulator README](../sim/README.md) and [firmware summary](firmware-summary.md). |
| 4 · Baseline | Brain entry point, sensor-clocked control, stale-input handling and rule-based controller implemented. Unit tests and local MQTT simulator batches are documented in the [brain README](../brain/README.md). |
| 5.1–5.12 · Neural controller | Designed circuit and LIF engine, receptor and antennal-lobe layers, steering, mushroom body and dopamine learning, hunger/fear, edge habituation, sleep, lesions, explanations and persistence implemented. Tests, simulation runs and an offline Brian2 comparison are documented in the [brain](../brain/README.md), [simulator](../sim/README.md) and [analysis](../analysis/README.md) READMEs. |
| 5.13 · FlyWire | Pending. Real source files and exploratory counting exist locally. The active controller still runs designed connectivity. See the evidence below. |
| 6 · Firmware | Implemented and historically built for `esp32dev`. The [firmware summary](firmware-summary.md) records 32 passing native tests, Python/C++ edge parity over 100,040 control steps and strict message cross-checks. Flash, electrical, sensor and motor calibration, physical reflex latency, Wi-Fi and TLS remain unverified on hardware. |
| 7 · Robot integration | Pending physical bring-up and calibration. The [checklist](hardware-bringup.md) is the verification route for laptop MQTT, safety and initial trials. |
| 8 · Logger and API | SQLite, reliability counters, retention, CSV export and FastAPI endpoints implemented. Local tests and a 10-minute real-time run with the simulator are recorded in the [overnight summary](overnight-summary.md). Trial ingestion is still missing. |
| 9 · Dashboard | Login, live views, charts, controls and history implemented. Historical typecheck, build and 45/45 integrated checks with headless Chromium are recorded in the [overnight summary](overnight-summary.md). The browser smoke covered about one minute of live operation. |
| 10 · Telegram | Commands and alerts implemented. Mocked Telegram tests and a local real-broker MQTT check are documented. BotFather credentials and live command/alert checks remain pending. |
| 11 · Azure | Pending. Firmware TLS support and dashboard WSS/reverse-proxy handling exist. VM provisioning, systemd units, production broker listeners, certs, firewall and deployed checks have no tracked implementation or verification evidence. |
| 12 · Evaluation | Simulator experiment and CSV tooling, plus an offline neural analysis, exist. The planned trial recorder, evaluation notebooks and physical trials remain pending. |
| 13 · Hardening and demo | Local test and bring-up preparation exists. Full soak, failure drills, demo rehearsal and backup evidence remain pending. |

## Phase 5.13 FlyWire evidence

- **Source data and exploration.** The ignored `data/flywire/` folder contains a FlyWire 783 connectivity Feather file, a neuron-annotation TSV and an annotation commit marker. The ignored `.tmp/flywire_counts.py` is real exploratory extraction/counting code. It selects hemisphere-specific olfactory and mushroom-body populations, filters real edges among them and aggregates synapse counts and predicted transmitters. It does not export a controller circuit. The datasets were identified by filenames and the script. Their contents and provenance were not independently validated during onboarding.
- **Controller integration.** [`brain/config/brain.yaml`](../brain/config/brain.yaml) selects `brain/circuits/designed`. [`controllers/neural.py`](../brain/flybot_brain/controllers/neural.py) loads the configured circuit through the generic [format-v1 loader](../brain/flybot_brain/network/circuit.py). The only tracked circuit [manifest](../brain/circuits/designed/manifest.yaml) declares `source.kind: designed`. The tracked [generator](../brain/tools/make_designed_circuit.py) creates its wiring. The checkout has no processed FlyWire circuit, production extractor or FlyWire runtime configuration.
- **Validation and attribution.** The [network tests](../brain/tests/test_network.py) cover the loader and a randomly generated FlyWire-scale timing fixture. [Brian2](../analysis/README.md) checks the designed circuit. No FlyWire-derived controller tests or behavioural results are documented. The [proposal](FlyBot_Project_Proposal.md) cites the research and the [circuit format](../brain/README.md#circuit-file-format-version-1) illustrates dataset licence/citation fields. Neither provides a release-specific attribution and redistribution record for a processed artifact. The onboarding brief reports that the GitHub description claims real FlyWire wiring. The checkout does not substantiate that claim for the active controller.

## Scientific results and limitations

| Simulator scenario | Rule-based success | Final designed neural success |
| --- | ---: | ---: |
| Default | 84% | 79% |
| Obstacles | 61% | 49% |
| Two sources | 97% | 91% |

The final regression used three base seeds with 50 trials per scenario per seed for each controller. The neural controller underperformed the baseline in all three and averaged 1.79 collisions in the obstacle arena versus 1.39 for the baseline. The root README's 2.17 figure is from the earlier neural version. See the [regression](../brain/README.md#phase-5-regression-after-steps-57512).

- Punishment reduced approaches to the trained cue with partial generalisation. The final regression's preference-index change did not meet statistical significance. The reward setup showed learned valence but no behavioural gain at the existing ceiling. See the [learning results](../brain/README.md#learning-phase-5-steps-5556).
- [Habituation](../sim/README.md#looming-habituation-plan-step-58) showed attenuation, recovery and dishabituation in simulation. [Sleep](../brain/README.md#sleep-and-wake-phase-5-step-59) preserved synaptic depression and cue valence without a demonstrated post-rest behavioural effect. Lockstep timeouts affected the sleep rest phase and occurred in the navigation regression.
- The [Brian2 comparison](../brain/README.md#brian2-check-phase-5-step-512) met the threshold in 35 of 36 group comparisons after aligning the refractory convention. The weak-odour right local-neuron rate remained outside tolerance. The comparison covers the input path through the mushroom body and excludes output and dopamine cells.

## Lockstep reliability (2026-12-02)

- The [runner](../sim/flybot_sim/runner.py) used to check whether a motor reply was expected only at the start of a wait. If an inbound command changed the edge state to sleep, manual, or e-stop during the wait, it could still expire and count toward free run. The runner now rechecks the expectation as it handles incoming messages. Matching still uses the current sensor sequence, and genuine command silence still triggers the existing timeout and fallback paths. [Deterministic regression tests](../sim/tests/test_lockstep.py) cover these transitions, a late sleep refresh after a watchdog wake, replies to earlier frames, and command silence.
- A bounded live check used native loopback Mosquitto, the real neural brain link, and a 60 s diagnostic `sleep_learning` rest (sim seed 716, brain seed 1, dawn at 50 s, existing 2 s wait). Before the change, 300 motor replies matched, 3 waits timed out, and free run started once. Afterward, 300 replies matched and all 3 remaining waits cancelled when the edge entered sleep. Timeouts and free-run entries were both zero. This check did not rerun the 600 s research rest or its training and test trials.
- Over the same broker, the `default` navigation batch used two 12 s trials with sim seeds 1 and 2, brain seed 1, and per-boot resets. Each controller ran the batch twice before and after the fix. All trials had zero lockstep timeouts and zero reported message loss. For each controller the result rows matched across all four runs, apart from wall-clock duration.
- The sleep trace still showed an unpaced simulator reaching the existing 15 s sleep watchdog before the brain could process and deliver its 5 s sleep refresh. It also showed an inbound backlog. A zero timeout count therefore does not establish that every sleep tick was processed on time. The rare historical awake timeouts did not reproduce in the short navigation batch, so their cause remains unverified. The bounded evidence supports starting Phase 5.13 with awake lockstep comparisons under the existing protocol.

## Discrepancies, risks and remaining dependencies

- The original plan calls for Docker and production Compose. Current architecture uses native Mosquitto and planned systemd services. The root README lists systemd units and evaluation notebooks in its layout. The tracked tree has local launch scripts and Brian2 scripts, with the units and notebooks still pending.
- The dashboard returns its role's broker credentials to an authenticated browser via [`/api/mqtt-config`](../dashboard/app/api/mqtt-config/route.ts). Production requires the contract's TLS, authentication and ACL protections and a verified firewall/reverse-proxy configuration. Keep the logger API loopback-only in the deployed layout. See [contract security](message-contract.md#9-security-notes) and [dashboard decisions](overnight-decisions.md#phase-9--dashboard).
- The single forward ranger limits side coverage and can produce corner-triggered escapes. The hardware checklist calls out MQ-3 directionality, motor trim, ADC calibration, real reflex timing and watchdog/reconnect tests. No bench, physical latency or battery figures are available as verified results. A [historical broker timing test](firmware-summary.md#test-results) failed once while suites ran concurrently and passed in isolation.
- `brain/weights` needs receiver-side length checks against `n`. The logger has a [trial insertion method](../brain/flybot_brain/logger/core.py) and the simulator writes CSV results, with no recorder feeding the SQLite trial table. The [overnight notes](overnight-summary.md#unfinished--not-done) also record that the launcher was checked with `-DryRun` and the longer dashboard smoothness run remains open.

## Next work in dependency order

1. Confirm hardware availability and execute the [initial bench bring-up](hardware-bringup.md), starting with safe power, flash and sensor/motor checks. This is the immediate priority because physical safety, calibration and Phase 7 integration depend on it.
2. Verify local robot MQTT, fallback and reconnection, then record calibrated robot trials. In parallel, Phase 5.13 can proceed independently with a provenance and licence decision followed by a reproducible circuit export and validation against an approved protocol.
3. Verify Telegram against a real account and close trial-ingestion and deployment prerequisites. Provision the approved Azure/systemd layout, validate TLS and ACLs, and verify end-to-end connections before remote trials.
4. Run physical baseline/neural comparisons and reliability evaluation under the agreed methods, then finish soak testing, failure drills and the demonstration.
