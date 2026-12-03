"""Verify broker startup, disconnection and recovery against a built dashboard."""
import asyncio
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import time
import httpx

repo = Path(__file__).resolve().parents[2]
scratch = repo / ".tmp/dashboard-reconnect"
scratch.mkdir(parents=True, exist_ok=True)
port = 31883
web = "http://127.0.0.1:3107"
password = secrets.token_urlsafe(32)
mosquitto = Path(os.environ.get("FLYBOT_MOSQUITTO_DIR", r"D:\Tools\mosquitto")) / "mosquitto.exe"
env = {**os.environ, "MQTT_HOST": "127.0.0.1", "MQTT_PORT": str(port), "MQTT_USE_TLS": "false",
       "DASHBOARD_PASSWORD": password, "DASHBOARD_SESSION_SECRET": secrets.token_hex(32), "DASHBOARD_ORIGIN": web}
conf = scratch / "reconnect.conf"
conf.write_text(f"listener {port} 127.0.0.1\nallow_anonymous false\npassword_file .local/mosquitto/passwd\n"
                "acl_file infra/mosquitto/acl\npersistence false\nlog_type error\n", encoding="ascii")

async def next_event(lines, kind, online=None):
    async with asyncio.timeout(12):
        async for line in lines:
            if not line.startswith("data: "): continue
            value = json.loads(line[6:])
            if value["kind"] == kind and (online is None or online == value["online"]): return value
    raise AssertionError("stream ended")

def stop(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        proc.wait(10)

async def main():
    for reserved in (3107, port):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(("127.0.0.1", reserved))
    broker = None
    with (scratch / "reconnect-broker.log").open("wb") as broker_log, (scratch / "reconnect-web.log").open("wb") as log:
        server = subprocess.Popen(["node", "node_modules/next/dist/bin/next", "start", "-H", "127.0.0.1", "-p", "3107"],
                                  cwd=repo / "dashboard", env=env, stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
        def start():
            return subprocess.Popen([str(mosquitto), "-c", str(conf)],
                                    cwd=repo, stdout=broker_log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            async with httpx.AsyncClient(base_url=web, timeout=8) as client:
                start_time = time.monotonic()
                while True:
                    try:
                        login = await client.post("/api/login", data={"password": password}, headers={"Origin": web})
                        break
                    except httpx.ConnectError:
                        if server.poll() is not None or time.monotonic() - start_time > 25: raise
                        await asyncio.sleep(.2)
                assert login.status_code == 303
                async with client.stream("GET", "/api/live") as feed:
                    assert feed.status_code == 200
                    lines = feed.aiter_lines()
                    tab = (await next_event(lines, "tab"))["id"]
                    await next_event(lines, "broker", False)
                    async def send(mode, order):
                        return (await client.post("/api/commands", headers={"Origin": web},
                            json=dict(tab=tab, order=order, topic="cmd/mode", grant="", fields={"m":mode}))).status_code
                    assert await send("estop", 1) == 503
                    broker = start()
                    await next_event(lines, "broker", True)
                    assert await send("estop", 2) == 202
                    mqtt = await next_event(lines, "mqtt")
                    assert mqtt["name"] == "cmd/mode" and mqtt["msg"]["seq"] == 0
                    stop(broker)
                    await next_event(lines, "broker", False)
                    assert await send("estop", 3) == 503
                    broker = start()
                    await next_event(lines, "broker", True)
                    try:
                        await asyncio.wait_for(next_event(lines, "mqtt"), .45)
                        raise AssertionError("replayed MQTT message after a nonpersistent broker restarted")
                    except TimeoutError:
                        pass
            print("Offline HTTP 503 before broker startup and after disconnect; recovery observed on the live stream; no command replay")
        finally:
            stop(broker)
            stop(server)

asyncio.run(main())
