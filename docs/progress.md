# FlyBot implementation and verification status

FlyBot is an ESP32 wheeled robot for the Cloud Computing and the Internet of Things module. It uses a spiking controller inspired by the Drosophila olfactory pathway to study navigation, associative learning and edge–cloud behaviour. The current circuit is a designed model of selected pathways.

## Repository snapshot

On 2026-12-02, before the onboarding documentation changes, the checkout at `D:\Python\FlyBot` was on `main` with no staged, unstaged or untracked files outside the ignore rules. Local `HEAD`, cached `origin/main` and the live GitHub `main` all resolved to `5edca9250813d1e93949193c90b313f893eeeb6a` (0 ahead, 0 behind). Direct `git ls-remote` could not connect from the shell. GitHub's commit lookup for `main` verified the live SHA. The initial tip matches the [remote commit](https://github.com/gyr0byte/FlyBot-IOT/commit/5edca9250813d1e93949193c90b313f893eeeb6a).

Repository attributes specify LF for text and CRLF for Windows scripts. The checkout uses `core.autocrlf=true` and SSH commit signing. Ignore rules cover secrets, local runtime state, datasets and build products.

## Architecture and stack

| Component | Implemented architecture and evidence |
| --- | --- |
| Messaging | Native Mosquitto with authenticated MQTT and role ACLs. Windows has loopback and LAN configurations. Azure uses loopback MQTT and a configured ESP32 TLS listener with external access blocked. The [revision 11 contract](message-contract.md) and [Draft 2020-12 schemas](schemas/) define topics, validation, sequencing, clocks and timing. The shared Python validator is in [`contract/`](../contract/). |
| Edge | ESP32 C++ under PlatformIO, Arduino-ESP32, FreeRTOS and ESP-IDF `esp-mqtt`. TB6612FNG motor driver, dual MQ-3 channels, ultrasonic ranger, light and battery sensing. Local obstacle stop, looming escape, habituation, command TTL, 500 ms command watchdog and fallback run without a cloud round trip. See [firmware](../firmware/README.md), [`tasks.cpp`](../firmware/src/tasks.cpp) and the [pin map](pin-map.md). |
| Digital twin | Python, Paho MQTT, seeded YAML scenarios, pygame view, real-time and lockstep modes, CSV batch tools. It uses the robot's MQTT messages and mirrors edge logic. See [simulator](../sim/README.md), [`runner.py`](../sim/flybot_sim/runner.py) and [`edge.py`](../sim/flybot_sim/edge.py). |
| Brain, logging and bot | One Python project with a sensor-clocked controller, rule-based baseline, NumPy LIF engine and data-driven circuits. The mushroom-body model uses dopamine-gated synaptic depression. The logger writes SQLite and serves a loopback FastAPI read API. Telegram long-polls and uses its own MQTT role. See [brain](../brain/README.md), [`__main__.py`](../brain/flybot_brain/__main__.py), [`logger/`](../brain/flybot_brain/logger/) and [`bot/`](../brain/flybot_brain/bot/). |
| Dashboard | Next.js 16, React and TypeScript with session login. The Node server connects to MQTT, streams live telemetry over authenticated SSE and validates HTTP command requests. Server routes proxy historical reads to FastAPI. See [dashboard](../dashboard/README.md) and [`dashboard/app/`](../dashboard/app/). |
| Analysis and deployment | [Offline Brian2 scripts](../analysis/README.md) compare neural firing rates. The native Ubuntu systemd stack was deployed and commissioned on Azure. See the [acceptance report](azure-commissioning.md) and [deployment runbook](../infra/azure/README.md). |

## Phase status

Testing below refers to recorded repository evidence. The Azure acceptance report identifies the operator-reported production observations. Physical robot commissioning remains pending, and hardware availability still needs confirmation.

| Phase | Implementation and verification |
| --- | --- |
| 0 · Project setup | Conventions, shared repo, ignore rules and sanitized environment examples present. D: tooling paths are documented. |
| 1 · MQTT contract | Revision 11 implemented. Contract, schema, ACL and strict parser coverage exists in [`contract/tests/`](../contract/tests/) and the firmware checks. |
| 2 · Broker | Native Mosquitto configuration, generated ACL and password setup present. The [infra README](../infra/README.md) records 182/182 local ACL tests. |
| 3 · Digital twin | Interactive and headless simulation, mirrored edge safety and lockstep implemented. Local unit and real-broker simulation tests are recorded in the [simulator README](../sim/README.md) and [firmware summary](firmware-summary.md). |
| 4 · Baseline | Brain entry point, sensor-clocked control, stale-input handling and rule-based controller implemented. Unit tests and local MQTT simulator batches are documented in the [brain README](../brain/README.md). |
| 5.1–5.12 · Neural controller | Designed circuit and LIF engine, receptor and antennal-lobe layers, steering, mushroom body and dopamine learning, hunger/fear, edge habituation, sleep, lesions, explanations and persistence implemented. Tests, simulation runs and an offline Brian2 comparison are documented in the [brain](../brain/README.md), [simulator](../sim/README.md) and [analysis](../analysis/README.md) READMEs. |
| 5.13 · FlyWire | 5.13A structurally validated. 5.13B implements an opt-in hybrid. Tasks 016A and 016B verified the frozen Phase 5.13C analysis and isolated SQLite ingestion. The default neural path uses designed connectivity. |
| 6 · Firmware | Task 013B.1 corrected the reproduced software actuator and command-lifecycle blockers from [Task 013A](firmware-readiness-audit.md#task-013b1-software-closure). The firmware builds for `esp32dev`. Physical acceptance and TLS commissioning remain pending. |
| 7 · Robot integration | Pending physical bring-up and calibration. The [checklist](hardware-bringup.md) is the verification route for laptop MQTT, safety and initial trials. |
| 8 · Logger and API | SQLite, reliability counters, retention, CSV export and FastAPI endpoints implemented. The offline trial importer validates simulator CSVs and Phase 5.13C artifacts, including returned ZIPs verified by the transfer kit. |
| 9 · Dashboard | Login, live views, charts, controls and history implemented. Historical typecheck, build and 45/45 integrated checks with headless Chromium are recorded in the [overnight summary](overnight-summary.md). The browser smoke covered about one minute of live operation. |
| 10 · Telegram | [Live private Telegram commissioning](telegram-commissioning.md) passed on 2026-12-16 with the neural brain, simulator and isolated native Mosquitto. Unauthorized and duplicate inputs were tested synthetically. |
| 11 · Azure | [Task 012B closed](azure-commissioning.md). The cloud stack passed the reported security, digital-twin and SQLite recovery checks. The VM was deallocated and external MQTT remains blocked. |
| 12 · Evaluation | Simulator experiment tooling, offline neural analysis and trial ingestion exist. Live trial recording, evaluation notebooks and physical trials remain pending. |
| 13 · Hardening and demo | Local test and bring-up preparation exists. Azure SQLite backup and isolated recovery passed. Fresh-VM recovery, full soak, failure drills and demo rehearsal remain pending. |

## Phase 5.13 FlyWire evidence

- **5.13A structural evidence.** The [offline extractor and validation notes](../analysis/flywire/README.md) pin FlyWire 783 and annotation revision `a83b2776`. The independently verified right-side export contains 2,950 neurons, 25,159 directed pairs and 321,240 synapses at the inclusive five-synapse threshold. All functional signs remain unresolved. The ignored export records provenance and transmitter evidence. It remains local under conservative CC BY-NC 4.0 handling because Zenodo and FlyWire state different terms.
- **5.13B opt-in runtime.** The [offline converter, policy and smoke results](../analysis/flywire/RUNTIME.md) cover a hybrid with 2,997 runtime neurons, 27,127 membrane edges and 682 plastic edges. The existing LIF engine ran the actual circuit at 5.72 ms p99 for 50 ms ticks on the laptop. Both targeted pulses, the dataset-specific snapshot fingerprint, and awake MQTT lockstep were verified. The reward mapping rests on one eligible anatomical KC pair. [`brain/config/flywire.yaml`](../brain/config/flywire.yaml) opts in to the local data, while [`brain/config/brain.yaml`](../brain/config/brain.yaml) continues to name the designed neural circuit.
- **5.13C commissioning.** The [predeclared protocol](../analysis/flywire/EXPERIMENT_PROTOCOL.md) freezes configs, matched seeds, analysis and infrastructure retries for 1,350 navigation trials and 180 learning agents. The loopback MQTT smoke completed three navigation trials and 12 within-agent trials in 34 s, matching 1,669 of 1,669 waits with no timeouts, free run, stale replies, disconnects or reported loss. A second run reproduced all 15 trial results apart from wall-clock fields and all four weight files byte for byte. Both legacy configuration flags independently started a brain that logged the hybrid circuit. Local phase snapshots resolved the single reward-associated edge and 681 punishment-associated edges. The smoke is technical verification with shortened trials. Rare awake timeouts and full-run throughput remain unverified.

### Task 016A · Formal Phase 5.13C verification

The returned archive matched the operator's fingerprint before and after analysis.
The inventory, checksums, attempt histories and trial records agreed with the
[frozen protocol](../analysis/flywire/EXPERIMENT_PROTOCOL.md) and approved manifest.
The revision 10 analyzer at `a7e844bbd96e6432d30c90ff30468b5875a09d34`
reproduced the complete analysis byte for byte in a separate checkout. An independent
calculation from trial records agreed on all primary comparisons. No trials were rerun.

The analysis retained behavioral non-arrivals and excluded infrastructure failures
under the original retry rule. Learning inference uses matched agents. Preference
conditions on arrival, so interpretation also requires overall approach and separate
lit and dark rates. Bootstrap intervals are pointwise. Decisions use Holm-adjusted
exact tests. Nonsignificant comparisons do not establish equivalence.

The approved reference confirms the expected hybrid fingerprints. Local runtime
files were inaccessible for direct hashing. The archive cannot independently establish
the execution host's checkout state, loaded runtime or seeds on failed attempts.
Keep numerical findings and research artifacts private pending publication review
under the [FlyWire handling policy](../analysis/flywire/README.md).

### Task 016B · Isolated SQLite verification

The [offline importer](../brain/README.md#import-simulator-trials-offline) in the
revision 11 application ingested the verified revision 10 ZIP as formal history
in a dedicated private database. Independent checks matched the preserved trial
fields, diagnostics, retry relationships and provenance to the archive. Behavioral
non-arrivals remained in the trial data. Live telemetry tables stayed empty.

Formal ZIP imports now require an attempt for each scheduled unit. A different
archive fingerprint under an existing experiment identity causes a conflict.
Synthetic failures confirmed transaction rollback and recovery. Repeating the
import preserved all logical records. SQLite backup and restore passed integrity,
foreign key and read-only history API checks, including filters and pagination.
Imported records lack absolute trial timestamps. Keep the original archive for
evidence outside the database.

### Task 016C · Local research dashboard

The authenticated Research page separates formal simulation summaries, paired
learning results, frozen primary comparisons and execution reliability from live
history. Trial and attempt pages support retry inspection. The isolated mode
disables MQTT and command handling. See the [dashboard guide](../dashboard/README.md#research-history).

A loopback production build and read-only API passed private Chromium acceptance,
including narrow layouts, session checks, retry filters, missing analysis and
simulated empty or malformed responses. Descriptions and matched tests reconciled
with the verified private tables. Archive and snapshot hashes remained unchanged.
The ordinary Live page rendered separately with MQTT credentials disabled.
No new trials, broker integration, hardware tests or cloud deployment were performed.
Hybrid runtime file identity, numerical publication and FlyWire redistribution
clearance remain open. Historical absolute recording times are unavailable.

### Task 016D · Scientific interpretation and publication review

An independent calculation from archived trial records agreed with the frozen
primary comparisons, including matched counts, intervals and adjusted tests.
The private academic draft distinguishes planned comparisons from exploratory
observations and documents validity limits, source credits and proposed studies.

Local source data matched the approved fingerprints. Read restrictions prevented
direct verification of the hybrid runtime files and structural export manifests.
The original execution host remains unverified. The review assessed aggregate
reporting separately from data and model redistribution. Publication still
requires a rights decision for the proposed materials and owner approval.
No new trials or physical tests were performed.

## Scientific results and limitations

| Simulator scenario | Rule-based success | Final designed neural success |
| --- | ---: | ---: |
| Default | 84% | 79% |
| Obstacles | 61% | 49% |
| Two sources | 97% | 91% |

The final regression used three base seeds with 50 trials per scenario per seed for each controller. The neural controller underperformed the baseline in all three and averaged 1.79 collisions in the obstacle arena versus 1.39 for the baseline. The root README's 2.17 figure is from the earlier neural version. See the [regression](../brain/README.md#phase-5-regression-after-steps-57512).

- Punishment reduced approaches to the trained cue with partial generalisation. The final regression's preference-index change did not meet statistical significance. The reward setup showed learned valence but no behavioural gain at the existing ceiling. See the [learning results](../brain/README.md#learning-phase-5-steps-5556).
- [Habituation](../sim/README.md#looming-habituation-plan-step-58) showed attenuation, recovery and dishabituation in simulation. The historical [sleep experiment](../brain/README.md#sleep-and-memory-experiment-e3) reported retained synaptic depression and cue valence with no clear behavioural benefit. The rest synchronization defect requires reevaluating those contrasts.
- The [Brian2 comparison](../brain/README.md#brian2-check-phase-5-step-512) met the threshold in 35 of 36 group comparisons after aligning the refractory convention. The weak-odour right local-neuron rate remained outside tolerance. The comparison covers the input path through the mushroom body and excludes output and dopamine cells.

## Lockstep reliability (2026-12-02)

- The [runner](../sim/flybot_sim/runner.py) used to check whether a motor reply was expected only at the start of a wait. If an inbound command changed the edge state to sleep, manual, or e-stop during the wait, it could still expire and count toward free run. The runner now rechecks the expectation as it handles incoming messages. Matching still uses the current sensor sequence, and genuine command silence still triggers the existing timeout and fallback paths. [Deterministic regression tests](../sim/tests/test_lockstep.py) cover these transitions, a late sleep refresh after a watchdog wake, replies to earlier frames, and command silence.
- A bounded live check used native loopback Mosquitto, the real neural brain link, and a 60 s diagnostic `sleep_learning` rest (sim seed 716, brain seed 1, dawn at 50 s, existing 2 s wait). Before the change, 300 motor replies matched, 3 waits timed out, and free run started once. Afterward, 300 replies matched and all 3 remaining waits cancelled when the edge entered sleep. Timeouts and free-run entries were both zero. This check did not rerun the 600 s research rest or its training and test trials.
- Over the same broker, the `default` navigation batch used two 12 s trials with sim seeds 1 and 2, brain seed 1, and per-boot resets. Each controller ran the batch twice before and after the fix. All trials had zero lockstep timeouts and zero reported message loss. For each controller the result rows matched across all four runs, apart from wall-clock duration.
- The sleep trace still showed an unpaced simulator reaching the existing 15 s sleep watchdog before the brain could process and deliver its 5 s sleep refresh. It also showed an inbound backlog. A zero timeout count therefore does not establish that every sleep tick was processed on time. The rare historical awake timeouts did not reproduce in the short navigation batch, so their cause remains unverified. The bounded evidence supports starting Phase 5.13 with awake lockstep comparisons under the existing protocol.

## Accelerated sleep synchronization (2026-12-03)

- **Cause.** With motor waits correctly disabled in sleep, the unpaced edge advanced 15 simulated seconds before the brain could process enough frames to deliver its 5 s refresh. A 60 s rest reproduced two watchdog wakes with zero motor timeouts. At loop return, the simulator had sent 1,300 frames and the brain had processed 611, reached 30.55 s of robot time and consolidated for 10.60 s. The worker queue peaked at 436. It eventually processed all frames after the loop, too late for the in-trial refreshes.
- **Fix.** The sleep experiment uses the real brain MQTT worker in the simulator process. Lockstep waits for completion of the exact boot and sensor sequence, and for the corresponding MQTT sleep refresh or wake when emitted. The experiment rejects a missing frame or loss of synchronization. General lockstep with a separately launched brain paces sleep at 1×. The edge's watchdog can still wake it if refresh stops. The wire contract, firmware and sensor-uptime learning rules retain their existing behaviour.
- **Native loopback evidence.** The `sleep_learning` rest used simulator seed 716, neural seed 1 and a synthetic weight deviation to exercise consolidation. The rest starts after 5 s of boot. The diagnostic shortened the first rest to 60 s and kept dawn 10 s from the end. The second used the full 600 s scenario rest.

| Rest | Wall time | Frames processed / sent at return | Peak brain queue | Edge asleep | Brain consolidated at return | Watchdog / light wakes | Motor timeouts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 60 s, original | 3.71 s | 611 / 1,300 | 436 | 44.915 s | 10.600 s | 2 / 0 | 0 |
| 60 s, synchronized | 14.92 s | 1,300 / 1,300 | 1 | 37.000 s | 37.000 s | 0 / 1 | 0 |
| 600 s, synchronized | 99.96 s | 12,100 / 12,100 | 1 | 577.000 s | 577.000 s | 0 / 1 | 0 |

The full rest ended at 605 s of simulator uptime, with the brain's final frame at 604.95 s.
The edge slept from 20.005 s until light woke it at 597.005 s. The worker queue peaked at one
outside sleep and zero during the sleep samples. Both synchronized runs had zero sequence
gaps, drops and synchronization failures. A fresh brain replayed the exact input frames
and produced the same integration steps and bit-identical stable and raw weights.
The full rest ran at about 6× wall-clock speed.

Disconnecting only the brain at 22 s preserved the simulator's MQTT connection. The edge
woke 15.005 simulated seconds after the last refresh, then entered motor fallback after
three awake timeouts. There was one sleep synchronization failure. Native MQTT checks
also passed five existing broker tests, four 12 s awake trials (rule-based and neural,
seeds 1 and 2, 960/960 motor replies and zero loss or timeouts), and a 45 s smoke through
the sleep experiment tool. Focused simulator and brain suites passed 269 and 243 tests,
respectively, including their contract regressions.

The 600 s verification covered rest and dawn. Reevaluate the historical E3 retained-weight
and valence contrasts and the post-test PI, approach counts and behavioural interpretation.
The full historical and formal FlyWire comparisons were outside this verification.

## Telegram readiness (2026-12-03)

- The bot previously replied before checking MQTT results, could process pending control messages after startup and took ownership of e-stop from its local cache. It now requires a direct allowlisted private chat, checks command age and update order, waits for MQTT 5 PUBACK and discards pending publications on transport loss. Cached state expires and is cleared on disconnect. The outgoing queue is bounded and HTTP retries respect Telegram rate limits.
- The shared retained mode topic has no atomic ownership check. The bot refuses a dashboard-owned or unconfirmed stop and delegates every resume to the dashboard, including after a bot-originated stop. Broker acknowledgement and actual execution are checked separately.
- Native local acceptance observed both reward signs, simulator sleep and wake, a Telegram-originated stop, dashboard ownership protection, an ACL rejection, broker recovery and an offline alert. The neural worker continued processing during Telegram failures. No physical robot or real Telegram endpoint was used. The local configuration still requires a live token before the manual acceptance checklist can run.

## Azure deployment preparation (2026-12-03)

- [Task 012A deployment files](../infra/azure/README.md) define an Ubuntu 24.04 x86-64 host, pinned Node 24.23.0, protected systemd credentials, a loopback-only dashboard and history API, and a TLS-only external ESP32 MQTT listener. The designed neural controller is the default. Application release switches leave SQLite, snapshots and Mosquitto's retained state on persistent storage.
- On Windows, Git Bash parsed all four shell scripts and the Bash examples. Caddy 2.6.2 validated and adapted the Caddyfile. Native Mosquitto 2.1.4 accepted the production options on test loopback endpoints, enforced the unchanged ACL and listener credential separation, rejected untrusted or mismatched TLS certificates, and retained an e-stop across process restart. SQLite passed an online WAL backup and quick check.
- The focused brain, logger, bot and contract suite passed 251 tests. The existing Python environment passed dependency checks, public release metadata listed Linux wheels for the four locked native Python dependencies, and the dashboard passed typecheck and a Windows production build. These were Task 012A local checks.

## Production release packaging correction (Task 012A.1)

- The original archive included the Python packages and dashboard but omitted the shared contract Markdown and schemas. The staging and rehearsal commands now share an explicit allowlist containing those resources and the designed circuit. Generated FlyWire data, development tests, credentials and local state stay outside the archive.
- A fresh Windows scratch extraction on D: initialized all 15 MQTT schemas and the designed brain. The release checker rejected the original layout and an extraction with a command schema missing. The dashboard was typechecked and built using its own fresh lockfile dependencies from the extracted archive.

## Azure production commissioning (Task 012B)

On 2026-12-03 the operator commissioned signed release `64012dafd5bf16c8898f434661cddb9a93edbff9`. The [acceptance report](azure-commissioning.md) records nine MQTT authentication cases, targeted publish denials, public HTTPS and dashboard login, one same-VM digital-twin run, and a 12-table isolated SQLite restore with matching row counts. All five services recovered after a service restart, with the broker retaining the original e-stop. The operator verified the encrypted off-VM backups and deallocated the VM. Automatic recovery from deallocation and external ESP32 TLS remain open.

## ESP32 readiness and hardware safety audit (Task 013A)

The [readiness audit](firmware-readiness-audit.md) recorded seven P0 and four P1 findings. The Task 013A baseline reproduced stale motion after release, residual expired output and blind offline fallback. The installed ESP32 X.509 library returns false for both certificate date predicates despite the firmware's NTP gate.

## Actuator and command lifecycle corrections (Task 013B.1)

The [closure register](firmware-readiness-audit.md#task-013b1-software-closure) maps the failing baseline and correction for P0-1 through P0-7 and P1-4. The ESP32 final standby gate now enforces a queue-independent stop and inhibits portal and calibration entry. Commands require a recent current-context sensor reference, expire from callback receipt time and stop mixed output when the applicable deadline is reached. Both edge implementations require verified range and retain eligible local fallback. Revision 10 cannot disambiguate a delayed response with a sequence that collides after reboot. The ESP32 image built, and 36 native, 365 deterministic simulator/contract and five loopback MQTT tests passed.

**Hardware commissioning remains blocked.** Task 013B.2 offline results are recorded below. Board measurements, wiring and pull-down verification, and independent motor-power isolation remain open. The edge corrections can affect future simulator outcomes. Historical experimental outputs remain attributed to the source commit recorded with them.

## Discrepancies, risks and remaining dependencies

- The original plan calls for Docker and production Compose. The current deployment uses native Mosquitto, Caddy and systemd. Production service and configuration templates are in [infra/azure](../infra/azure/README.md).
- The previous dashboard returned its broker credentials to browsers. MQTT now belongs to the Node server, and browsers use session-authenticated SSE and bounded same-origin commands. Azure commissioning verified HTTPS and authenticated dashboard and history access. The dashboard's process-local sessions and command ordering require one Node process. See [dashboard deployment](../dashboard/README.md#deployment) and [contract security](message-contract.md#9-security-notes).
- Loopback Mosquitto, Chromium and the real-time simulator passed 56 dashboard checks. The simulator received 21 of 21 manual samples at a median interval of 100 ms. Browser dispatch to simulator receipt was 7 ms median and 9 ms maximum. Browser loss left the edge to expire the last command at its 300 ms TTL. Separate checks verified broker recovery without replay and rendered both retained 2,597-cell FlyWire weight arrays. These timings are local simulation evidence.
- The single forward ranger limits side coverage and can produce corner-triggered escapes. The hardware checklist calls out MQ-3 directionality, motor trim, ADC calibration, real reflex timing and watchdog/reconnect tests. No bench, physical latency or battery figures are available as verified results. A [historical broker timing test](firmware-summary.md#test-results) failed once while suites ran concurrently and passed in isolation.
- `brain/weights` needs receiver-side length checks against `n`. [Offline imports](../brain/README.md#import-simulator-trials-offline) distinguish historical, commissioning and formal records and exclude invalid attempts from descriptive arrival rates. Physical trial recording is pending.
- Trial ingestion was checked against an older SQLite schema, the existing 15-trial commissioning batch, and a synthetic returned ZIP verified by the transfer kit. Reimporting the ZIP added zero duplicate rows. Chromium verified full-filter totals with limited details and separate infrastructure counts. The formal experiment results were not used.

## Task 013B.2 firmware TLS and provisioning

P1-1 and P1-2 have production software corrections and [offline evidence](firmware-readiness-audit.md#task-013b2-offline-verification).
The pinned Arduino build adds a per-chain date check, exact DNS SAN and serverAuth requirement.
Production requires supervised serial UTC, an approved private CA, dedicated credentials, TLS 8883
and no saved bench keys. HTTP setup is bench-only. Both images built, 39 native tests passed,
and host callback and loopback tests passed. No board handshake, at-rest protection, motor
acceptance or cloud access was established. See [reproduction and provisioning](../firmware/README.md#provisioning-and-tls).

## Task 013B.3 coordinated engineering revision (2026-12-15)

A delayed motor reply from another boot moved the revision 10 simulator because the
new boot reused the sensor sequence. Revision 11 binds automatic, manual and live
mode requests to the originating frame. Legacy movement fails closed. The [audit
register](firmware-readiness-audit.md#task-013b3-engineering-verification) records
the failing baseline, fixes, host tests, linked image and outstanding measurements.

**Research boundary.** Task 013B.3 changed the simulator and MQTT contract.
Task 016A used the frozen revision 10 checkout separately. Its findings do not
validate revision 11 behavior or physical hardware.

## Task 014A · Offline production readiness (2026-12-16)

The [dependency review and upgrade procedure](release-readiness.md) covers
the signed revision 10 baseline and revision 11 rehearsal. Updated the
deployment runtime to Node 24.24.0 with verified Linux digest. The clean
Windows archive build, designed controller, synthetic SQLite and snapshot
restore, retained v2 to v3 E-STOP and reverse recovery passed. Broker suites
passed 182 infrastructure, 486 brain and 375 simulator checks, with contract
coverage shared across the latter two. The [Telegram handoff](telegram-commissioning.md#production-handoff)
retains one embedded poller. This rehearsal used fake Telegram transport.

**At 014A close**, three of five standalone synthetic
timing runs exceeded the unchanged 10 ms p95 limit. Both unmodified browser
runs missed manual commands at the simulator. No production host, Telegram
service, physical board or frozen research evidence was used.

## Task 014B · Neural timing and manual control (2026-12-16)

[Local evidence and limits](release-readiness.md#task-014b-local-acceptance)
cover the original and optimized NumPy engine, matched controller outputs,
revision 11 traces and archive rehearsal. Five of five fresh timing runs
passed locally. The dashboard now inhibits movement on missing range and
the smoke checks server publication identities and actual edge output.
Restarted browser scores were 56/56, 56/56 and 55/56. All three proved
zero target and output at expiry. In run three, range loss after a valid
sensor invalidated one command before arrival. Correct rejection leaves
the strict browser gate open. The historical unexpected mode 409s lack
server-side cause records. Deployment remains blocked.

## Task 014C · Manual control acceptance (2026-12-16)

**Local gate passed.** The [acceptance report](release-readiness.md#task-014c-local-control-acceptance)
preserves 014B's 55/56 and two failed 014C rehearsals. A stable-range
browser run and injected faults passed 58/58. Three independently restarted
default runs each passed 56/56. All 107 default movements were accounted
for and accepted. Faults independently demonstrated rejection on range
loss, pre-recovery references, wrong boot, stale and unissued references,
plus zero output on disconnect and E-STOP. No unexplained loss or unsafe
output was observed in the final set. The change is confined to tests and
documentation. Neural timing remains locally accepted from 014B.

## Next work in dependency order

1. Obtain separate Task 013C approval. Complete unpowered inspection and independent
   isolation, then follow the [staged checks](firmware-readiness-audit.md#staged-acceptance-plan).
   Motor power remains disconnected until separately cleared.
2. Qualify timing and controls on the target, verify installed packages and rehearse
   the [coordinated upgrade](release-readiness.md) during a separately approved
   VM session. Verify recovery, E-STOP, snapshot and
   history compatibility. Keep external 8883 blocked until explicit commissioning approval.
3. Verify on-target provisioning, certificate rejection, supervised time expiry,
   queue pressure, runtime heap and stack, GPIO, watchdog and worst-case motion timing.
   The [local Telegram smoke test](telegram-commissioning.md) subsequently passed. Production recovery rehearsal remains open.
