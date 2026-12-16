# Task 012B Azure commissioning and recovery acceptance

**Closed on 2026-12-03 for the commissioned cloud stack.** This report records the operator's deployment, test results and Azure Portal observation. The documentation closure used the supplied evidence and did not rerun the Azure checks. Physical robot acceptance remains a separate milestone.

## Deployment

| Item | Commissioned configuration |
| --- | --- |
| Production release | `64012dafd5bf16c8898f434661cddb9a93edbff9`, independently verified by the operator using its SSH Git signature |
| Azure subscription and placement | Azure for Students, India South Central, Availability Zone 2, as reported by the operator |
| VM and OS | `Standard_D2as_v4`, 2 vCPUs, 8 GiB RAM, Ubuntu 24.04 LTS x86-64 |
| Persistent OS disk | 64 GiB Standard SSD LRS |
| VM security | Trusted Launch with Secure Boot and vTPM enabled |
| Addressing | Static public IPv4 and Azure-provided DNS hostname |
| Release layout | Staged under `/opt/flybot/releases/<sha>`, with `/opt/flybot/current` selecting the active release |

Five native systemd services ran under dedicated unprivileged accounts. They were Mosquitto, the designed neural brain with embedded SQLite logger, the read-only FastAPI history service, the Next.js dashboard and Caddy. The commissioned brain used the designed circuit. The optional FlyWire hybrid and live Telegram integration were outside this acceptance. [Deployment runbook](../infra/azure/README.md)

| TCP port | Exposure at commissioning |
| --- | --- |
| 22 | Administrative SSH restricted by both Azure NSG and Ubuntu UFW |
| 80, 443 | Public HTTP and HTTPS through Caddy |
| 1883 | Loopback-only MQTT |
| 3000 | Loopback-only dashboard |
| 8000 | Loopback-only FastAPI history |
| 8883 | ESP32 TLS listener configured. External access remains blocked |

## MQTT and web acceptance

The operator reported **nine of nine MQTT authentication cases passed**.

| Case | Observed result |
| --- | --- |
| Brain on local listener | Accepted |
| Dashboard on local listener | Accepted |
| Bot on local listener | Accepted |
| ESP32 account on TLS listener from the VM | Accepted |
| Anonymous on local listener | Rejected |
| Anonymous on TLS listener | Rejected |
| Incorrect password | Rejected |
| Brain account on ESP32 listener | Rejected |
| ESP32 account on local listener | Rejected |

Each of the four authenticated accounts above also received MQTT v5 PUBACK reason code `135` for an unauthorized publication. The server certificate was verified against the private CA and expected hostname. This covers loopback TLS and the tested denials. External ESP32 connectivity, certificate rejection on the board and exhaustive positive topic ACL coverage remain open.

External Windows curl and browser checks reached public HTTPS without certificate errors. Unauthenticated requests for `/` and `/history` returned HTTP 307 to `/login`. An unauthenticated request to `/api/live` returned HTTP 401 with `login required`. HSTS and `X-Content-Type-Options` were present, and Caddy used a private Unix administration socket. After login, the live dashboard and History page rendered.

During commissioning, a dashboard credential mismatch was resolved by securely regenerating the dashboard login password and session-signing secret, then restarting only the dashboard.

## Cloud digital twin

The simulator ran headless on the Azure VM with the existing production Python dependencies and a separate MQTT account on the private listener. The operator used the designed neural controller, the default scenario, seed `1`, real-time execution and a configured maximum of 60 seconds. The physical robot was disconnected.

| Metric | Observed value |
| --- | ---: |
| Reached target | true |
| Time to source | 15.97 s |
| Path length | 2.308 m |
| Collisions | 0 |
| Escapes | 1 |
| Fallback time | 0.0 s |
| Messages lost | 0 |
| Motor commands | 320 |
| Minimum source distance | 0.15 m |
| Median MQTT round trip | 50 ms |
| Median sensor-to-command latency | 5 ms |
| Simulation duration | 20.98 s |
| Wall-clock duration | 20.98 s |

The operator observed live sensor graphs, neural activity, internal state updates, simulated battery telemetry, dashboard reward publication, history integration and offline detection after the run. Reward publication establishes that the dashboard sent a reward, while synaptic learning was unmeasured. The simulator and brain shared one VM, so the latency figures characterize this run on that host. This single commissioning record stays outside the frozen Phase 5.13C dataset.

## Database, recovery and backups

The history API returned healthy responses. The following values describe one observed database snapshot. Final database totals were outside the check.

| Record type | Rows observed |
| --- | ---: |
| Sensors | 534 |
| Events | 4 |
| Commands | 334 |
| Brain states | 1,157 |
| Weights | 3 |
| Latency | 115 |
| Status | 117 |
| Reliability | 10 |

- **Online SQLite backup.** SQLite's backup operation produced a copy that returned `ok` from `PRAGMA quick_check`.
- **Coordinated backup and restart.** After stopping the application services and Mosquitto, the operator backed up the SQLite history, designed neural `latest.json` snapshot, Mosquitto persistence database and active release reference. The backup was approximately 764 KiB. All five services recovered on restart with zero failed systemd units, and historical sensor records remained available.
- **Retained e-stop.** The operator read the command before and after the broker restart. The original `estop` mode survived with the retained flag set. Physical motor shutdown remains untested.
- **Isolated SQLite recovery.** The operator restored a copy into a separate directory. `PRAGMA integrity_check` passed and row counts matched across all 12 tables. The live database remained healthy and untouched.
- **Encrypted off-VM backups.** `flybot-state.tar.gpg` and `flybot-config.tar.gpg` were encrypted with GPG AES-256. Both passed decryption and archive readability checks on the VM. The operator transferred them to D: and confirmed both SHA-256 hashes matched the original manifest. The MQTT root CA private key remains offline and separate.

This evidence covers SQLite recovery and encrypted archive readability. Full restoration of a neural snapshot and broker state, and a fresh-VM recovery rehearsal, remain open. [Backup, recovery and rollback runbook](../infra/azure/README.md#backup-recovery-and-rollback)

## Utilization and final VM state

During commissioning the operator observed approximately **767 MiB RAM used**, **6.9 GiB RAM available**, **3.3 GiB root filesystem used**, **58 GiB available** and **6% disk utilization**. The observed workload fit the commissioned VM. Peak physical-robot traffic and hybrid performance remain unmeasured.

The operator deallocated the VM and confirmed **Stopped (deallocated)** in Azure Portal. The managed disk and static public IP allocation remained intact. The dashboard is intentionally unavailable in that state. Deallocation stops VM compute billing. Persistent storage and applicable networking charges can continue. [Azure VM states and billing](https://learn.microsoft.com/azure/virtual-machines/states-billing)

The operator verified retained e-stop before deallocation. Automatic service recovery from deallocation remains unverified. Keep external TCP 8883 blocked and hardware disconnected until the next separately authorized startup has confirmed the services, history and retained e-stop again.

## Open acceptance and follow-up

- Commission physical ESP32 firmware, Wi-Fi, sensors and local MQTT. Establish external MQTT TLS from the intended network and use the board to verify rejection of a mismatched hostname and an untrusted CA.
- Exercise physical motor isolation, watchdog and fallback, local and retained e-stop, and supervised movement safety.
- Verify automatic service recovery after Azure deallocation. Rehearse full neural snapshot and broker restoration and recovery onto a fresh VM. Complete a comprehensive dependency security review.
- Configure a real Telegram token and authorized private chat and perform live acceptance.
- Ingest formal experiment results and complete the predeclared statistical analysis, reevaluate historical sleep findings where applicable, and finish the research documentation.

### Task 013B.3 coordinated release and rollback

For the next maintenance window use the [Task 014A dependency review,
rehearsal and ordered procedure](release-readiness.md). Keep the existing
deployment isolated until the host and timing gates there are addressed.

The recorded release `64012dafd5bf16c8898f434661cddb9a93edbff9` speaks revision 10.
Keep the VM deallocated, external TCP 8883 blocked and the motor supply physically
isolated. The following procedure requires a separately authorized maintenance window.

1. Verify the new commit against trusted SSH signers. Produce the archive with
   `infra/azure/archive-release.sh`, verify its digest against the signed source and
   run `check-release.py` in the extracted release. Review production dependencies
   and the linked firmware verifier before exposing hardware.
2. With clients isolated, verify recovery of the existing services, history and retained
   E-STOP. Quiesce all publishers. Back up SQLite including pending WAL, neural snapshots,
   broker persistence, configuration and release pointer with services stopped. Verify
   recovery on copies, including loading the designed snapshot and historical rows.
3. Keep hardware disconnected. Stage brain/logger/bot, shared schemas and the dashboard
   together. With only a controlled publisher connected, replace the retained v2
   E-STOP directly with v3 E-STOP using bid and rs zero. Never clear it first.
   Check the retained payload with a new subscriber and after a broker restart.
4. Switch the release as one unit, expire dashboard sessions, restart services and
   check history, snapshot load, status, version rejection and retained stop using
   the matching synthetic twin. Reassert E-STOP after any isolated release test.
   Keep TCP 8883 blocked until separate approval for the designated commissioning path.
5. On mismatch, isolate again and stop writers. Save failed-release evidence. Restore
   the previous pointer, database, snapshots and broker backup together. Verify a
   retained revision 10 E-STOP before restarting the previous applications. Keep
   revision 11 devices disconnected. Never roll back just the robot or a publisher.
