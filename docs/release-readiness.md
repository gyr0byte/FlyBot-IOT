# Revision 11 release readiness

**16 December 2026 · Local rehearsal only.** The last commissioned Azure
release is revision 10, `64012dafd5bf16c8898f434661cddb9a93edbff9`.
The [commissioning record](azure-commissioning.md) remains historical.
Keep the VM deallocated pending a separately authorized maintenance session.
No physical acceptance or public MQTT access is authorized by this review.

## Task 014C local control acceptance

**Local control gate passed on 16 December 2026.** The earlier neural
timing result is unchanged. Azure qualification, deployment approval and
physical commissioning remain open.

### Why the checks are separate

The 014B **55/56** result stands. The test required every HTTP-accepted
movement to become an edge command even when the edge had subsequently
lost authorization. [Revision 11](message-contract.md#36-flybot01cmdmode) requires a
current boot and a recent sensor issued after the last authorization change.
Frame 1409 measured 61.5 cm at 70,450 robot ms. At 70,480 the twin lost range,
revoked sequence 3 and applied zero output. Sequence 4 arrived at 70,485,
before the null reading at 70,500 could reach the publisher. Range recovered
at 70,520. Only sequence 5, referencing 70,550 and arriving at 70,580,
restored movement. Accepting sequence 4 would have violated that rule.

An audit of other senders in those runs also found the standalone WebSocket
client sending after an unconfirmed mode selection and reusing the selecting
frame. The client now waits for Manual status and a newer frame, and releases
using the dashboard's context-free zero. A frame-bound zero can ramp down.
The harness makes no automatic second attempt at a refused mode change.

### Procedure and evidence

Use the [isolated smoke commands](../dashboard/README.md) with synthetic
roles and a private loopback broker. Restart all processes for each run.
No deployable source, contract, firmware, scenario, experiment, learning
rule or neural engine changed. The split applies only to control testing.

* **Nominal** supplies a fixed 100 cm echo before the real filter. Require
  stable range, unchanged authorization throughout the sustained drive,
  matching Manual ownership and zero losses or denials. Exercise a competing
  tab. Require at least 18 samples at 10 Hz, median interval 85–115 ms, every
  dispatch-to-arrival latency below 225 ms, matching boot, reference lag
  0–5 frames and TTL exactly 300 ms. Check actual movement, loss without a
  stop publication, zero target and output and disabled authorization at
  expiry. The original 20 ms expiry tolerance remains an upper bound.
* **Default** keeps the real seeded sonar and timing checks. Join each
  sender and sequence to independently subscribed payloads, boot-bound
  sensor times, simulator arrivals and decisions. Evaluate physical-step
  echo observations before each decision in inbox order. Only matching
  evidence of range loss or a recovery invalidating the referenced sample
  can justify a denial. Require zero unauthorized output through recovery.
  Earlier revocation must remain stopped through the original expiry.
  Missing, duplicate, substituted, unexplained or unsafe results fail.
* **Injected faults** follow the nominal browser phase. The authenticated
  API selects modes and drives. An isolated dashboard-role peer supplies
  references the API cannot forge. Examine the twin's applied output at
  5 ms intervals and check fresh reauthorization after range or link changes.
  MQTT QoS 0 has no PUBACK. Neither HTTP 202 nor broker observation proves
  execution.

### Results on Windows

The first harness rehearsal stopped at 46/48. A stop-ordering setup request
returned 409 after browser loss. Its exact refusal branch was unrecorded.
The post-reconnect drive also returned 409 while the latest recorded robot
status was offline. Wait for a new grant and post-reconnect Manual status
before sending. In a second rehearsal (47/48) the fault phase passed, but
only 17 sustained samples returned 202. One request lacked a response and
one returned 409. A 303 ms journal gap and 555 ms arrival gap coincided
with command expiry. The source of the stall is unresolved. The probe now
batches flushes and polls less often during timed driving while retaining
every physics-step observation. Neither failed rehearsal completed the
secure suite, so its dependent checks are absent from those denominators.

The revised nominal run passed 58/58 including ownership and fault checks.
All 35 movements were accepted, including 21/21 sustained samples with
100 ms median interval and 7/11 ms median/maximum latency. Loss led to
zero authorized output at the 300 ms deadline, 245 ms after close.

Fault injections rejected wrong boot, an unissued sequence, a reference aged
555 ms, range loss and pre-recovery demand. The 69,100 frame preceded
loss at 69,160 and arrival at 69,165. Recovery at 69,200 did not authorize
reuse at 69,210. A fresh frame at 69,600 supported movement at 69,620.
Disconnect stopped movement at 69,700. Reconnect at 69,850 did not replay
it. After a new mode request and fresh drive, E-STOP removed output at
78,660. Times are local simulation milliseconds.

| Default restart | Checks | All arrived / accepted | Sustained accepted | Median interval | Median / max latency | Close to zero |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 56/56 | 35 / 35 | 21/21 | 100 ms | 7 / 45 ms | 238 ms |
| 2 | 56/56 | 36 / 36 | 22/22 | 98 ms | 6.5 / 9 ms | 259 ms |
| 3 | 56/56 | 36 / 36 | 22/22 | 96 ms | 7 / 9 ms | 287 ms |

No default movement required an interlock exception. All twelve UI mode
clicks returned 202. Each browser loss reached zero at TTL and remained
disarmed for at least 200 ms beyond it. A separate review covered 2,182
consecutive fault-phase ticks, including the full interval from disconnect
until fresh drive. All 16 audit regression tests passed, including a
synthetic interlock trace that passes default accounting but fails nominal
acceptance. All 376 simulator and shared contract tests, 182 ACL tests,
five dashboard command tests, isolated outage/reconnect smoke, TypeScript
and the production build passed. The outage smoke verified HTTP 503 and no
replay. These checks do not explain the old 014A mode refusals or guarantee
latency on a loaded host. Retain those findings and repeat qualification
on the target under separate authorization.

## Task 014B local acceptance

**Partial at 014B close.** The standalone timing gate passed on
Windows. The third of three restarted browser runs missed one required edge
acceptance. All three demonstrated zero applied output on browser loss.
The 014A results below are the historical baseline.

### Neural execution

Same pytest node and synthetic workload as in 014A. Five serial, fresh
processes per version. A pytest observer saved the 200 wall samples only
after each timed loop. All samples retained. Warm-up, thresholds and seed unchanged.

| Process | Original median / p95 ms | Optimized median / p95 ms |
| --- | --- | --- |
| 1 | 4.63 / **10.48** | 4.36 / 7.99 |
| 2 | 8.70 / 9.03 | 3.74 / 3.97 |
| 3 | 4.41 / 8.65 | 3.73 / 4.29 |
| 4 | 7.14 / 9.17 | 3.50 / 3.87 |
| 5 | 6.38 / 9.09 | 3.81 / 4.17 |

Windows 11 build 26300, i7-8750H (6 cores, 12 logical), 8 GB, Balanced
(5–100% processor settings), CPython 3.12.10, NumPy 2.5.5, pytest 9.2.0.
Host load snapshots were 34% and 20% with about 1.9 and 1.5 GiB free.
No BLAS thread overrides observed. The loop uses one Python thread with NumPy array
operations, without matrix products. The reported 2.20 GHz cannot resolve
turbo or throttling. Two optimized samples reached 10 ms or more (maximum
10.69 ms). The local percentile pass gives no hard deadline guarantee.
Repeat on the Azure host under representative load before qualification.

In a separate instrumented original run, 200 ticks consumed 1,828 ms of
thread CPU in 1,828 ms elapsed. Across 5,000 profiled steps, CSR bounds,
index expansion and delivery consumed about 608 ms, reset and spike handling
392 ms and integration 112 ms. Profiling adds overhead and coincided with
other local work. CPU accounting, frequency and contention cannot isolate
the source of every outlier. The engine now caches row lengths and offsets,
uses native indices for bincount, resets by masked copy and scans a combined
spike mask. It preserves CSR accumulation order, floating point operations,
refractory timing, random draws and the learning rule. The fixture trades
313,152 extra persistent bytes for fewer temporary arrays. A ten-tick
tracemalloc sample peaked at 174,950 bytes before and 153,958 after.

Alternating execution order on identical inputs gave median / p95 of
5.80 / 11.22 ms before and 4.40 / 8.24 ms after. Counts, RNG state, voltage,
current, refractory, spike, eligibility, raw and stable plasticity and
effective weight arrays matched after warm-up and every measured tick
(array bytes compared exactly). All 900 designed-controller decisions and
state comparisons matched across seeds 1, 17 and 73 with reward and
punishment pulses. This used synthetic and designed inputs only.

### Control lifecycle

Two instrumented baseline runs scored 55/56 and 56/56. The first delivered
22/22 movements but accepted 21. Sequence 5 echoed a null distance at
86,450 ms. Range recovery at 86,480 invalidated that frame before arrival at
86,485. Copies of 014A SQLite data including WAL also show a null distance
at 75,950 before recovery at 75,960 and rejection at 75,985. Two gaps from
014A's first run referenced null range, while two in its second run referenced
numeric range. The latter lack edge arrival evidence. In the old expiry gap,
range was missing at 77,650 and context had changed at 77,680, before the
last command's nominal 77,790 deadline. Earlier revocation can remove the
command from the old probe. That trace cannot establish the applied output.

The browser now skips nonzero demand on missing distance. The authenticated
server also checks the latest validated frame before publishing movement.
Stop and E-STOP remain independent of range. HTTP 202 reports the server's
per-topic sender and sequence in response headers. The smoke joins those
identities to independent MQTT observations and edge acceptance instead of
pairing by position. Mode is retained QoS 1. Diagnostic publish callbacks
confirmed broker acknowledgements. Manual is QoS 0 and has no PUBACK.
The probe records receipt, context, acceptance, changes in applied output,
revocation and expiry at the actual physics step. No retries were added.

The 014A browser logs and copied database identify a missing initial Manual
in run two and a missing first Auto in the diagnostic. Neither stored the
server refusal branch. New diagnostics traced intentional post-E-STOP
mode 409s to the cleared sensor reference, and some movement 409s to
missing or expired grants. A controlled mode request with an expired grant
and a fresh sensor returned 409. A fresh grant succeeded. The historical
unexpected mode 409s remain unattributed. All twelve mode clicks across
the three final runs returned 202. Preserve the 225 ms grant, 250 ms sensor
limit, mode confirmation, ownership, ordering and session checks.

| Restart | Checks | HTTP 202 / broker / arrival / accepted | Median interval | Matched median / max latency | Zero output after close |
| --- | --- | --- | --- | --- | --- |
| 1 | 56/56 | 21 / 21 / 21 / 21 | 98 ms | 7 / 14 ms | 246 ms |
| 2 | 56/56 | 21 / 21 / 21 / 21 | 100 ms | 7 / 9 ms | 239 ms |
| 3 | 55/56 | 21 / 21 / 21 / 20 | 96 ms | 7 / 9 ms | 254 ms |

All runs used the default scenario and restarted broker and application
processes. The last movement went from applied reverse demand to zero target,
zero output and false authorization exactly 300 robot ms after acceptance
without a browser stop. The table uses wall time from the close request.
In run three, sequence 4 used frame 1409 (61.5 cm at 70,450 ms). Echo
loss revoked motion at 70,480. Arrival at 70,485 preceded the first null
telemetry at 70,500. Recovery at 70,520 required a new frame. Sequence 5
used 70,550 and was accepted. The edge correctly denied sequence 4.
Revision 11 cannot expose an intervening local transition before telemetry
arrives. Keep the full acceptance assertion and safety denial. Any change
to the contract or acceptance methodology requires separate approval.

### Local regression and packaging

182 ACL and 486 brain tests passed, including shared contract, neural,
logger and fake Telegram with real loopback MQTT. Simulator initially
passed 374 with two tests skipped due to retained E-STOP. A separate empty
persistence directory preserved that stop and allowed all 376 tests to pass,
including five broker tests and shared contract. Coverage includes exact
context boundaries, wrong boot, stale references, retained mode, mode
switches, E-STOP, fresh demand after release, TTL and watchdog. Five dashboard
command tests, typecheck, build and isolated reconnect passed. Offline
commands returned 503 and reconnect showed no replay. No firmware, SDK,
build flags or toolchain changed. The existing linked TLS evidence and
physical commissioning limitations still apply.

The signed code archive at `36a9bee` contained 89 files. A fresh Windows
venv installed 31 binary pins, passed pip check, loaded 15 schemas and
initialized the designed controller. The archive broker check passed on
loopback. Node 24.24.0 and npm 11.21.3 passed offline clean install,
dependency tree validation, typecheck and production build. Linux staging,
target performance, installed security updates, retained-stop migration,
recovery and physical commissioning remain separately gated.

## Task 014A dependency decisions

| Surface | Review and deployment decision |
| --- | --- |
| Brain, logger, API and embedded bot | [CPython 3.12](https://devguide.python.org/versions/) receives security fixes through October 2028. Use patched Noble packages. All 31 [pins](../brain/requirements.txt), including test tools installed by staging, returned matching non-yanked releases and empty vulnerability lists from PyPI's version JSON. Core runtime includes NumPy 2.5.5, PyYAML 6.0.4, jsonschema 4.26.0, Paho 2.2.0, FastAPI 0.165.0, Starlette 1.10.0, Pydantic 2.14.4 and Uvicorn 0.54.0. Telegram uses standard-library HTTPS. Check system CA, OpenSSL and SQLite separately. The TestClient httpx deprecation is a test maintenance issue. |
| Dashboard | [Next 16](https://nextjs.org/support-policy) is active LTS. [Lockfile](../dashboard/package-lock.json) selects Next 16.4.6, React and react-dom 19.3.1, MQTT.js 5.16.1, TypeScript 5.9.3 and Playwright 1.65.1. Both production and full npm audits reported zero findings. Keep the lock. Browsers are local test tools. |
| Node | Replace 24.23.0 with [24.24.0 LTS](https://nodejs.org/en/blog/release/v24.24.0/), including the Linux x64 digest and staging guard. The [December security release](https://nodejs.org/en/blog/vulnerability/december-2026-security-releases) addresses HTTP socket handling (CVE-2026-144283), HTTP/2 and TLS among other issues. Next handles HTTP from Caddy. Public HTTP/2 and TLS terminate at Caddy, upstream HTTP and local MQTT use loopback, and no user PEM parsing was identified. Direct exploitation of the high severity Node paths was not established. Preserve the old runtime for isolated rollback. |
| Broker | Review [Noble Mosquitto status](https://ubuntu.com/security/cves?package=mosquitto) by installed package revision. CVE-2026-126708 involves password hashing failure in affected 2.0 builds through 2.0.22. Verify backports, linked OpenSSL, valid and invalid credentials and ACL denial. CVE-2026-126763 concerns MQTT 5 delayed wills. FlyBot uses immediate wills. CVE-2026-110486 concerns 2.1 WebSockets and the Ubuntu configuration has no WebSocket listener. Check clients independently, including libmosquitto for administration. |
| Web and OS | Verify Caddy package origin, Go build and [security status](https://ubuntu.com/security/cves?package=caddy). CVE-2026-55458 before 2.11.5 involves an upstream 101 upgrade. Expect SSE from the production dashboard. No static file handler or request body placeholder is configured for CVE-2026-92700 or CVE-2026-92284. Verify actual routes and backports. Check kernel, systemd, glibc, OpenSSH, UFW, Git, curl, xz, CA roots, SQLite, OpenSSL, Python, pip and venv against [Ubuntu notices](https://ubuntu.com/security/notices). Check Universe coverage and ESM entitlement explicitly. |
| Edge | [Production pins](../firmware/platformio.ini) include espressif32 6.9.0, Arduino-ESP32 2.0.17 (3.20017.241212+sha.dcc1105b), Xtensa 8.4.0+2021r2-patch5, bundled ESP-MQTT, Wi-Fi and mbedTLS, NeoPixel 1.12.3. [ESP-IDF 4.4 reached EOL in July 2024](https://documentation.espressif.com/AR2024-008%20End-of-Life%20Advisory%20for%20ESP-IDF%20v4.4%20Release%20Branch%20EN.pdf). Vendor fixes and binary backports cannot be assumed. Review [Espressif advisories](https://www.espressif.com/en/support/documents/advisories) against exact silicon and SDK. No firmware change here. A supported SDK transition needs separate review and target qualification. Preserve the [linked TLS verifier](firmware-readiness-audit.md#task-013b2-offline-verification), chain, hostname, serverAuth, validity and supervised time checks. Repeat linked-image verification for any SDK, flags, toolchain or firmware change. |

The installed framework headers identify ESP-IDF 4.4.7 and Mbed TLS 2.28.7.
[Mbed TLS 2.28 support ended in 2024](https://github.com/Mbed-TLS/mbedtls/releases/tag/v2.28.8).
The 2.28.8 fix for CVE-2024-28960 concerns PSA buffers shared with
untrusted code. No such application path was identified. The existing date
verification wrapper does not address general SDK vulnerabilities.
For [Mosquitto CVE-2026-126708](https://ubuntu.com/security/CVE-2026-126708)
the reported OpenSSL 4 FIPS trigger involves passwords shorter than eight
characters. Do not infer that trigger from a Noble broker version alone.

Registry results cover known reports at check time. They cannot establish host
patch status or the absence of vulnerabilities. No installed VM inventory was
available. Block exposure on unresolved applicable findings.

## Task 014A Windows rehearsal

Verified SSH signatures on the commissioned commit and `788a384`. The
[archive procedure](../infra/azure/README.md#rehearse-packaging-before-provisioning)
produced 89 files including 15 schemas, the contract, designed circuit, logger,
dashboard research route and broker check. No datasets or credentials were needed.
The tar digest includes Git commit metadata. Recompute it for the signed deployment tip.

* Python 3.12.10 in a fresh venv installed binary pins, passed pip check and
  initialized the designed neural controller in isolated mode. Downloaded
  CPython 3.12 Linux x64 wheels separately. Linux installation remains untested.
* Verified Node's signed checksum manifest with the project's published keyring,
  and matched both Linux x64 archive and Windows x64 executable. Windows Node
  24.24.0 with bundled npm 11.21.3 passed clean offline ci, typecheck and
  production build. The Linux binary has not run here. Azure shell scripts
  passed Bash syntax checks. Template parsing covered broker roles, disabled
  and synthetic enabled bot settings, history URL, public origin and unit
  credential wiring. The release broker check accepted loopback credentials.
* Revision 10 wrote a synthetic sensor, stop and designed snapshot. Revision
  11 read the sensor through FastAPI, preserved legacy command details,
  recorded v3 context, and restored a changed weight and hunger. Both schemas
  rejected the opposite mode version. A separate original copy reopened on
  revision 10 with the old row count and snapshot. Integrity checks passed.
  SQLite backup retained a committed WAL change and matched all 12 tables.
* A disposable authenticated loopback broker loaded a copied v2 stop, accepted
  a direct retained QoS 1 v3 replacement, and served it after restart. Restoring
  the old persistence copy returned v2. All reads used fresh subscribers.
  This used Windows autosave and process restart. Ubuntu graceful shutdown,
  actual host state, systemd activation and whole-VM restoration remain open.
* Sequential broker suites passed 182 infrastructure, 486 brain and 375
  simulator tests. Both latter totals include shared contract tests. The first
  attempt had 120 brain and five simulator setup errors from denied access to
  a shared pytest directory. Fresh D: basetemp directories resolved all 125.
  Telegram used fake transport and real loopback MQTT. No live Telegram calls.

### Timing evidence

The unchanged `tests/test_network.py::test_flywire_scale_tick_is_well_under_10ms`
passed in the full brain suite at 4.71 ms median and 8.95 ms p95.
From the brain directory, run that pytest node in five fresh processes,
serially with separate basetemp paths. It uses the synthetic 3,054-neuron,
24,240-connection fixture, seed 1, 300 warm-up steps and 200 runs of 50 steps.
Both median and p95 must stay below 10 ms.

| Run | Median ms | p95 ms | Result |
| --- | ---: | ---: | --- |
| 1 | 6.45 | 11.04 | Fail |
| 2 | 6.00 | 11.44 | Fail |
| 3 | 6.39 | 9.44 | Pass |
| 4 | 5.82 | 10.37 | Fail |
| 5 | 6.56 | 9.69 | Pass |

Five additional instrumented blocks with the same workload showed p95s of
10.13, 11.77, 10.08, 9.07 and 9.17 ms. In the first three, total thread CPU
and elapsed time differed by under 5 ms across each 1.4–1.5 s block.
Coarse CPU accounting cannot resolve individual stalls. Scheduling alone is
an insufficient explanation. Compute cost, clock speed and contention remain
possible. Profile on a controlled host and repeat on the target before
claiming timing headroom. No engine, learning rule or threshold changed.

### Task 014A browser failures

Two unmodified `dashboard/scripts/smoke_all.py --browser` runs on the updated
runtime scored 55/56 and 53/56. Both passed the secure browser suite, expiry
after browser loss and simulator E-STOP. The second also saw a mode HTTP 409
and missing Manual publication. The specific rejection condition is unknown.
The logger recorded continuous manual sequences for the measured sender in
both runs. The simulator probe observed only 18/20 and 20/22 accepted commands.
It records changes in edge command state. It cannot by itself count transport
arrivals. The smoke script pairs requests and observations by position, so
after a gap its latency figures cannot reliably identify individual delays.

A third disposable probe recorded arrivals before simulator handling without
altering assertions. All 19 measured messages arrived, 18 changed the command.
Sequence 6 referenced a sensor at 75,950 ms, before the edge context changed
at 75,960 ms. It correctly failed the current-frame check at 75,985 ms.
This explains one gap only. That diagnostic run scored 53/56 with a mode
409, manual failure and missing browser-loss expiry confirmation. E-STOP
passed. The diagnostic adds file I/O and cannot certify latency.

Before release, trace mode refusals and context transitions, correlate by
sender and sequence, and independently establish zero target and expiry
after loss. Retain all denial paths, timing limits and the default scenario.
No attribution to Node, packet loss or the OS has been established.

## Ordered maintenance procedure for the existing VM

1. **Contain before startup.** Obtain a maintenance window, independent console
   access and a recovery owner. Isolate hardware, simulators and all pollers.
   Before boot verify effective NSG rules deny external TCP 8883 and restrict
   22 to the operator. Keep public web traffic isolated during migration, including
   IPv6. Enabled units may start at boot. Check UFW, DNS, certificates, synchronized
   time, disk space for two releases plus backups and failed builds, and systemd
   state. Confirm the expected old pointer with `readlink -f /opt/flybot/current`.
   Check history health, stop Caddy and all publishers, then stop dashboard,
   history and brain. Verify no residual writers or automatic restarts.
2. **Prove the old stop and recovery set.** Use a fresh authorized dashboard
   subscriber on 127.0.0.1 port 1883 at QoS 1 for `flybot/01/cmd/mode`.
   Require retained flag, revision 10 schema v2 and `m=estop`. Missing, expired,
   conflicting or malformed evidence blocks the switch. Stop Mosquitto cleanly.
   Follow the [coordinated backup](../infra/azure/README.md#backup-recovery-and-rollback).
   Include SQLite via .backup (committed WAL included), snapshots/designed,
   mosquitto.db, release and runtime paths, package versions, units, ACL, passwords,
   certificates and configuration. Encrypt sensitive files separately, keep the
   signing CA offline, verify off-host hashes and decrypt on an isolated host.
   Require integrity_check=ok, matching table counts, snapshot load and retained
   v2 stop on copies before continuing. Preserve a pre-update OS recovery point.
3. **Verify source and host.** Use a clean checkout at the independently approved
   full signed SHA with an independently trusted SSH allowed-signers file.
   Confirm signer fingerprint, expected branch tip and matching archive SHA-256
   from a trusted build of the same commit. Never run scripts from a different tree.

   ```bash
   set -euo pipefail
   : "${release_sha:?approved full SHA}" "${archive_sha256:?trusted archive digest}"
   test "$(git rev-parse HEAD)" = "$release_sha"
   test -z "$(git status --porcelain --untracked-files=all)"
   git verify-commit "$release_sha"
   digest=$(bash infra/azure/archive-release.sh "$release_sha" | sha256sum)
   test "${digest%% *}" = "$archive_sha256"
   sudo apt update
   apt list --upgradable
   apt-cache policy mosquitto mosquitto-clients caddy python3.12 openssl libsqlite3-0 systemd
   dpkg-query -W
   ```

   Resolve package origins and advisory status, apply reviewed fixes under the
   maintenance approval and repeat isolation after any restart. Recheck Python
   pins and both npm audit scopes. Verify the official Node signed checksum list
   with trusted release keys. Inspect any existing runtime directory independently,
   since install-node checks only the version on reuse. Run
   `bash infra/azure/install-node.sh` then
   `bash infra/azure/stage-release.sh "$release_sha"` as deployment operator.
   Require successful Linux wheel installation, pip check, all schemas, designed
   controller, GNU SWC, typecheck, build, root ownership and .ready.
4. **Prepare configuration.** Compare the verified checkout's templates, units,
   Caddyfile, broker config and generated ACL against the host. Install reviewed
   differences with [documented permissions](../infra/azure/README.md#configure-credentials-broker-and-caddy).
   Revision 11 changes the ACL revision comment only. Rotate the dashboard
   session secret, leave Telegram unset, run systemctl daemon-reload and validate
   units and Caddy. Keep all application services stopped. Start Mosquitto alone.
   Verify the old retained stop again and check that anonymous access fails.
5. **Replace the retained stop directly.** Use one controlled dashboard-role
   publisher with protected local credentials, a fresh source ID and no other
   writers. Validate against the new [mode schema](schemas/cmd-mode.schema.json).
   Publish once on the same topic with QoS 1 and retain enabled. Example payload
   for a fresh publisher follows.

   ```json
   {"v":3,"seq":1,"up":500,"m":"estop","src":"dash-abcdef","bid":0,"rs":0}
   ```

   Never clear the old value, publish an enabling mode or infer a physical stop
   from PUBACK. Require PUBACK and matching retained payload from a new subscriber.
   Restart Mosquitto and repeat the fresh read. Abort on mismatch.
6. **Activate together.** Run `sudo bash infra/azure/activate-release.sh "$release_sha"`.
   It starts brain/logger, history and dashboard. Verify the pointer, actual
   snapshot restoration (no silent fresh start), history counts, WAL access,
   loopback broker preflight, expected listeners and no failed units. Start
   Caddy behind isolation. Run `bash infra/azure/health.sh`, check HTTPS, login,
   old session rejection, SSE, history and ACL denials. Only the matching
   revision 11 twin may join. Require a current boot and recent sensor pair
   for live movement or mode release. Test legacy and wrong-boot rejection in
   isolation, stale control refusal, broker reconnect and service restart.
   Confirm E-STOP on the twin and by fresh subscription after each recovery.
   Reassert it after any approved isolated release test. Do not ingest research data.
7. **Handoff and acceptance.** Follow the [single-poller procedure](telegram-commissioning.md#production-handoff)
   only with live authorization. Recheck restart recovery, dashboard isolation,
   backup readability and external denial of 8883 from an authorized outside
   client. Restore approved web access only after acceptance. Record hashes,
   versions, decisions, redacted checks and outstanding issues. Retain rollback
   material. Physical commissioning requires separate [Task 013C gates](firmware-readiness-audit.md#staged-acceptance-plan).

## Rollback on any failed gate

Keep clients and ingress isolated. Stop Caddy, dashboard, history, brain and
then Mosquitto. Preserve the failed set separately. Restore the compatible OS
and broker versions if changed, old units and protected configuration with
Telegram disabled, previous ACL, snapshots, broker persistence and consistent
SQLite backup as a set. Move the failed database and WAL/SHM aside together
before restoring. Restore owners and modes. Verify integrity and row counts.
Reload systemd, start only Mosquitto and prove retained v2 E-STOP on a fresh
subscription and again after restart. Only then run the trusted previous
activation script with the saved full revision 10 SHA and its original runtime.
Recheck the old pointer, snapshot, history, health and stop before Caddy access.
Keep revision 11 clients out and any vulnerable legacy service isolated.
If recovery fails, stay offline. Preserve the new writes for reconciliation.
