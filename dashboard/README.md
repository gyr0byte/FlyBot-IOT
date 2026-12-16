# FlyBot dashboard

Next.js and TypeScript serve the live view and controls. The Node server connects to MQTT. Browsers use authenticated Server-Sent Events (SSE) for live telemetry, HTTP POSTs for commands and the logger API proxy for history.

## Local setup

```powershell
cd dashboard
$env:npm_config_cache = 'D:\DevCache\npm'
$env:NEXT_TELEMETRY_DISABLED = '1'
Copy-Item env.local.example .env.local
# Set DASHBOARD_PASSWORD and DASHBOARD_SESSION_SECRET before starting.
npm.cmd run build
npm.cmd run start
```

Use the local broker on TCP 1883 and the logger API on TCP 8000. Broker settings, the robot ID and the dashboard MQTT role credentials come from the root `.env` and server environment. The dashboard signs a 12-hour HttpOnly, SameSite=Lax login cookie, marked Secure on HTTPS. A production build requires a separate cryptographically random 32-byte secret in hex. Sessions are bounded and process-local. Logout revokes the cookie immediately for command authorization and closes streams on the next check. A restart requires users to sign in again. Failed logins are throttled per process, and a single shared dashboard password grants the dashboard's full control role.

## Live telemetry and controls

The shared Node MQTT client subscribes to live and retained robot and brain state. Streams have a bounded queue and close when their browser disconnects, the client falls behind, or the session ends. The dashboard preserves sensor charts, brain state, spike activity and weight heat maps. The history server route retains its read-only logger API.

Same-origin command POSTs use a five-topic allowlist and the revision 11 JSON Schemas. The server chooses the robot, topic policy, sender, MQTT sequence and monotonic uptime. Each SSE stream gets its own dashboard sender so multiple tabs can identify their brain acknowledgements. The server attaches a validated sensor boot ID and sequence to live Auto and Manual requests. E-STOP uses a zero pair. Rewards, sleep and wake, lesions, state, parameters, snapshots and resets keep their existing MQTT fields and policies.

The drive pad samples at 10 Hz. The server accepts movement only with a live tab, recent sensors, current manual mode and a short-lived grant. It attaches the same sensor frame’s boot ID and sequence with a 300 ms TTL. A zero-wheel release needs no frame. Stop or mode changes invalidate earlier grants, and movement requests are dropped under backpressure. A broker reconnect creates a new MQTT connection with no outgoing replay. HTTP 202 means the server submitted the command to MQTT. The edge still controls expiry, the watchdog, fallback and e-stop.

The history page shows imported trial counts and descriptive arrival rates across all matching
records. Use the filters to isolate an experiment, controller, condition, phase or validity state.
The detail list shows a limited page of matching rows. Imported rows are ordered by ingestion time.
Phase filters count attempts only when they contain a recorded row in that phase. Learning trials
repeat within agents. See
[offline trial import](../brain/README.md#import-simulator-trials-offline).

## Deployment

The [Azure setup](../infra/azure/README.md) installs the production dashboard with protected
systemd credentials and checks HTTPS, streaming and private history access.

Run one Node process on loopback behind Caddy HTTPS with the exact external
DASHBOARD_ORIGIN. Caddy flushes text/event-stream responses immediately. The dashboard
uses authenticated loopback MQTT and proxies private FastAPI history through its
authenticated routes. Rotate the previously browser-exposed dashboard MQTT password
before production rollout. [Caddy streaming](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy#streaming)

## Verification

From `dashboard/`, run `node --test scripts/commands.test.ts`, `npm.cmd run typecheck`, and `npm.cmd run build`. With the local broker running and Chromium already installed on D:, run from the repository root:

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = 'D:\DevCache\ms-playwright'
$env:TEMP = $env:TMP = (Resolve-Path .tmp).Path
brain\.venv\Scripts\python.exe -B dashboard\scripts\smoke_all.py --browser --nominal
brain\.venv\Scripts\python.exe -B dashboard\scripts\smoke_all.py --browser
brain\.venv\Scripts\python.exe -B -m unittest discover -s dashboard/scripts -v
```

Use a disposable authenticated **loopback-only** broker, synthetic roles and no
other clients. Both runs publish retained modes. The nominal run also creates
intentionally invalid movement references, interrupts the simulator MQTT
connection and exercises E-STOP. Use a separate empty
`FLYBOT_DASHBOARD_SMOKE_DIR` for each run and restart the stack between runs.

* `--browser --nominal` supplies a constant one-metre echo to the test twin.
  Every movement must arrive and be accepted. The sustained drive must satisfy
  the original timing, ownership, expiry and output checks. A separate fault
  phase follows the browser checks.
* `--browser` uses unmodified default sonar. A denied movement requires a
  matching observed range transition, independently captured sensor, edge
  receipt and zero unauthorized output. Missing messages, contradictory
  evidence or unexplained decisions fail. Inspect `trace.json`,
  `sim-probe.jsonl`, `controls.json`, `motion.json` and nominal `faults.json`.

The orchestrator starts the existing brain, logger, real-time simulator and dashboard. It validates MQTT independently and tests the rendered panels, controls and history with headless Chromium. Focused tests cover rejected requests, stream and session lifecycle, credential exposure, manual timing at the simulator and expiry after browser loss. The standalone MQTT smoke client still uses the loopback WebSocket diagnostic listener.

Run `brain\.venv\Scripts\python.exe -B dashboard\scripts\mqtt_reconnect_smoke.py` from the root to verify startup and recovery on an isolated loopback broker. This test uses ports 3107 and 31883.

## Research history

Open **Research** from Live or History. The formal selector lists up to 100 formal imports in name order.
Overview separates execution attempts from accepted units. Navigation pools accepted trials for overall
rates. Learning shows individual paired differences and phase counts. The explorer uses the existing
history proxy with 20 rows per list per page. Select a unit to clear other filters and follow retries.
Selecting another source leaves the formal analysis unchanged and searches that source separately.
Use the keyboard to focus wide tables and scroll horizontally.

### Isolated local demonstration

Use a dedicated, already verified, single-experiment SQLite snapshot. Keep it and all evidence private.
Check its hash and ensure there is no outstanding WAL content before and after use. Start only the logger
read API as described in the brain README. Keep both servers on loopback on a trusted workstation.
The logger API itself has no login. Do not expose its listener or put research records on a live host.

Build normally. In the dashboard process set `FLYBOT_RESEARCH_ONLY=1`, supply a fresh local
`DASHBOARD_PASSWORD` and independent random `DASHBOARD_SESSION_SECRET` as described above.
Set `LOGGER_API_URL` to the loopback API origin and `DASHBOARD_ORIGIN` to the exact loopback browser
origin. From dashboard run `node node_modules/next/dist/bin/next start -H 127.0.0.1 -p 3163`.
This mode replaces Live with a signed-in landing page, disables MQTT configuration and refuses streams
and commands. The session check on HEAD remains available. Stop both servers when finished.
Keep these settings process-local. Ordinary operation retains the existing control role.

The primary table always covers the complete frozen family. Pointwise intervals and Holm decisions answer
different questions. A missing or mismatched private analysis disables that table. No dashboard filter
recomputes inference. Simulation results cannot establish neural mechanisms or physical performance.
