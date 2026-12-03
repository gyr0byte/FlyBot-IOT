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

Same-origin command POSTs use a five-topic allowlist and the revision 10 JSON Schemas. The server chooses the robot, topic policy, sender, MQTT sequence and monotonic uptime. Each SSE stream gets its own dashboard sender so multiple tabs can identify their brain acknowledgements. Mode and e-stop, rewards, sleep and wake, lesions, state, parameters, snapshots and resets keep their existing MQTT fields and policies.

The drive pad samples at 10 Hz. The server accepts movement only with a live tab, recent sensors, current manual mode and a short-lived grant. It attaches the most recent sensor sequence and a 300 ms TTL. Stop or mode changes invalidate earlier grants, and movement requests are dropped under backpressure. A broker reconnect creates a new MQTT connection with no outgoing replay. HTTP 202 means the server submitted the command to MQTT. The edge still controls expiry, the watchdog, fallback and e-stop.

The history page shows imported trial counts and descriptive arrival rates across all matching
records. Use the filters to isolate an experiment, controller, condition, phase or validity state.
The detail list shows a limited page of matching rows. Imported rows are ordered by ingestion time.
Phase filters count attempts only when they contain a recorded row in that phase. Learning trials
repeat within agents. See
[offline trial import](../brain/README.md#import-simulator-trials-offline).

## Deployment

For the planned systemd and Caddy setup, run a single Node process on a private or loopback port behind Caddy HTTPS. Set `DASHBOARD_ORIGIN` to the exact external HTTPS origin and use a protected server-side environment file. Proxy `/api/live` without response buffering or transformation and permit a long-lived response. Caddy recognizes `text/event-stream` and flushes it immediately. Keep the logger API private. The dashboard uses broker TCP, with `MQTT_USE_TLS=true` and `MQTT_TLS_PORT` available for a TLS broker hostname trusted by Node. It has no dependency on a public MQTT WebSocket listener. The existing listeners may serve other clients or diagnostics. Review dependencies before changing them. Rotate the dashboard MQTT password at rollout if the earlier browser-connected build was in use. [Next.js self-hosting](https://nextjs.org/docs/app/guides/self-hosting#streaming-and-suspense) · [Caddy streaming](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy#streaming)

## Verification

From `dashboard/`, run `node --test scripts/commands.test.ts`, `npm.cmd run typecheck`, and `npm.cmd run build`. With the local broker running and Chromium already installed on D:, run from the repository root:

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = 'D:\DevCache\ms-playwright'
$env:TEMP = $env:TMP = (Resolve-Path .tmp).Path
brain\.venv\Scripts\python.exe -B dashboard\scripts\smoke_all.py --browser
```

The orchestrator starts the existing brain, logger, real-time simulator and dashboard. It validates MQTT independently and tests the rendered panels, controls and history with headless Chromium. Focused tests cover rejected requests, stream and session lifecycle, credential exposure, manual timing at the simulator and expiry after browser loss. The standalone MQTT smoke client still uses the loopback WebSocket diagnostic listener.

Run `brain\.venv\Scripts\python.exe -B dashboard\scripts\mqtt_reconnect_smoke.py` from the root to verify startup and recovery on an isolated loopback broker. This test uses ports 3107 and 31883.
