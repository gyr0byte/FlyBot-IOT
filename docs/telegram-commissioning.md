# Task 011 local Telegram commissioning smoke

This disposable simulation uses the revision 11 ACL, a neural brain, the default
digital twin and the existing BotRunner. It exercises live Telegram controls.
It has no logger, database, model snapshots, research output, dashboard,
external MQTT connection or hardware. Automatic sleep is disabled for this
check. The brain starts fresh and any reward effects stay in memory.

## Restart from a private Windows PowerShell terminal

Use the existing brain environment with its pinned requirements and the native
Mosquitto tools under D:\Tools\mosquitto. Stop any other poller for this token.
The launcher checks getMe and refuses a different bot or active webhook.
Enter the BotFather token only at the hidden prompt. Keep the terminal private.
The script reads no MQTT passwords or Telegram IDs from the working .env.

```powershell
Set-Location D:\Python\FlyBot
$env:TEMP = "$PWD\.tmp"
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
$env:PYTHONPATH = "$PWD\brain;$PWD\sim;$PWD\contract"
.\brain\.venv\Scripts\python.exe -B brain\tools\telegram_smoke.py
$smokeExit = $LASTEXITCODE
$smokeExit
```

Send the one-time marker to @Gyr0byteFlyBot_bot directly from the account you
intend to authorize. Type **sent** locally within five minutes. Only one matching
private message is accepted. Its human sender ID must equal the positive chat ID.
The allowlist lasts for this run. Never share the marker. Pairing skips queued
updates through that marker. A busy backlog may prevent pairing.

The launcher creates three random passwords and hashes a temporary file on D:
using mosquitto_passwd. Mosquitto listens only on a dynamic IPv4 loopback port
with anonymous access and persistence disabled. Use a private Windows account
and restrict access to its scratch directory. The bot reads status, events,
cmd/mode, brain/status and brain/state. Only cmd/mode, reward and brain/sleep
are writable by this role. The ACL controls topics. The bot and edge enforce
payload and freshness rules.

## Operator sequence

Send each Telegram message separately and check local **state** between steps.
Wait for fresh heartbeats after startup and reconnect. The local console prints
the observed MQTT controls, simulator state, traveled distance and neural ticks.
An acknowledgement alone establishes broker receipt.

| Telegram input | Expected observation |
| --- | --- |
| /start or /help | Command list |
| /status | Robot and brain telemetry with availability and freshness checks |
| /learned | Current preferences or an explicit empty or unavailable result |
| /dance or /mode manual | Unknown command, no control publication |
| /good then /bad | Positive then negative reward. No guarantee of a learned preference |
| /sleep then /wake | Brain sleep requests and simulated sleep then cloud control |
| /stop | Retained emergency stop with zero bid and rs. Confirm estop and stationary path |
| /resume | Dashboard guidance only. Confirm estop persists |

Use bare commands. Controls reject extra arguments and malformed suffixes.
There is no Telegram drive or general mode command. Run disruption tests before
the final stop. Type **down** locally to stop this broker, try /status and /bad,
then type **up** and wait for fresh /status. After /stop and /resume, type
**offline** to stop the brain and check /status. Type **quit** to stop the
remaining workers and broker. Ctrl+C also unwinds the launcher. A new run
starts a new simulation without prior retained state. Never use this launcher
to resume or control a physical robot.

## Production handoff

Use the existing [brain unit](../infra/azure/systemd/flybot-brain.service).
Its single process owns the logger and optional bot threads. Systemd prevents a
second instance of this unit. Exclusivity across hosts requires an operator handoff.

1. Keep both Telegram keys absent through release recovery. With the robot
   disconnected, verify retained E-STOP and a healthy revision 11 brain first.
   In a separately authorized live session stop local, standalone, old VM and
   scheduled pollers. Disable their restart paths. Verify ownership of the token,
   no webhook, and the intended private chat through a trusted channel. If
   exclusivity is uncertain, revoke and replace the token before proceeding.
2. Confirm synchronized UTC, working DNS, trusted system CAs and outbound
   HTTPS to `api.telegram.org` on 443. No inbound Telegram port is required.
   Confirm the separate `bot` account in passwd-local and the generated ACL.
   The bot reads events, status, brain/status, brain/state and cmd/mode.
   It can write only reward, brain/sleep and cmd/mode. Only E-STOP is
   available from chat for mode control. Keep release on the dashboard.
3. Stop flybot-brain during the maintenance window. Use a protected root
   editor with backups and swap disabled on `/etc/flybot/brain.env` (root:root,
   0600). Set both keys in the [template](../infra/azure/templates/brain.env.example)
   with bare values and one positive private chat ID. Never put values in unit
   text, arguments, shell history, URLs in logs, dashboard settings or evidence.
   Systemd loads a private copy at startup via `LoadCredential` and
   `FLYBOT_ENV_FILE`. The brain process can read it. Restrict host and backup access.
4. Start flybot-brain. Check sanitized startup logs for one authorized chat,
   no conflict and no broker failures. Test private status, rejection of an
   unauthorized chat, stale controls and outage recovery with a synthetic twin
   only. Controls older than 15 seconds or over five seconds in the future
   must fail closed. Confirm brain ticks and logging continue through bot failure.
   Recheck retained E-STOP after restart. An active unit alone cannot prove polling.
5. On conflict, exposure or unexpected activity, stop the brain with hardware
   isolated, remove both keys, restart and verify brain, logger and stop state.
   Resolve other pollers or webhook ownership before re-enabling. Rotate exposed
   credentials at the issuer and in the protected file. Never run two consumers
   during rollback.

## Evidence from 16 December 2026

The owner confirmed a private challenge. Telegram getMe matched the expected
bot and getWebhookInfo reported no webhook. The temporary Windows credential
was supplied through a protected local prompt and decrypted only for the
test processes. A private driver used the same launcher with instrumented
polling, heartbeat delivery and redacted evidence on D:. No IDs were printed.

The operator received help, status, a learned preference and an escape alert.
Both unsupported inputs returned unknown command. The brain connection observed
one bot reward of each sign. Both sleep requests produced matching cmd/sleep
messages. The twin and live status went from cloud to sleep and back to cloud.
These observations establish message delivery and state transitions. They do
not establish a learning outcome.

With both status streams withheld at the bot, cached heartbeats expired and
/bad produced no publication. Stopping the isolated broker made /status report
unknown state and /good fail closed. The simulator continued in autonomous
fallback, then returned to cloud after broker restart. The bot reported a
45-second fallback. No refused reward appeared on reconnect.

The driver injected a local poll exception while the real Telegram service
remained available. The neural worker advanced from 5,624 to 6,366 ticks
during the failure. The queued /good expired on recovery without publication.
A fresh /good produced exactly one positive MQTT reward. This covers recovery
from a client failure with a real queued message. No upstream outage was induced.

The brain connection observed one cmd/mode request for estop. The edge paused
and traveled distance held at 32.2631 m across /resume, two live status checks
and brain shutdown. The bot directed the operator to the dashboard and sent
the brain-offline alert. With the brain offline, /wake was refused. The
launcher exited successfully with estop still active. No enabling mode was published.

Separate synthetic tests covered unauthorized private IDs, groups, mismatched
senders, missing settings, forwarded messages, duplicate updates, wrong-boot
movement, retained mode protection and dashboard stop ownership. The real
operator was the only authorized participant. No unrelated account was contacted.
The parser now requires an explicit human sender flag, integer sender ID and
argument-free controls. The launcher verifies bot identity before pairing.

The brain and contract run passed 478 checks including the native broker test
with FakeTelegram. One synthetic network timing check exceeded its limit.
The unchanged benchmark passed in a focused rerun (median 4.95 ms, p95 9.44 ms)
alongside 39 bot checks. Seven additional pairing tests passed. Simulator
and contract passed 375 checks and the isolated ACL suite passed 182. The
brain and simulator totals share contract tests. Use a new --basetemp on D:
for each pytest invocation when the default Windows pytest folder denies access.
