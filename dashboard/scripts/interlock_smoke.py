"""Controlled faults after the nominal browser test on its disposable loopback stack."""
import json
import secrets
import threading
import time

import httpx
import paho.mqtt.client as mqtt

from manual_acceptance import identity, require, stopped, unique


def wait(read, label, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = read()
        if result:
            return result
        time.sleep(.005)
    raise TimeoutError(label)


def exercise(work, web, password, contract, captured, env):
    """Regular actions go through HTTP. Only the test MQTT peer can forge references."""
    require(env["MQTT_HOST"] in ("localhost", "127.0.0.1"), "loopback only")
    peer = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    peer.username_pw_set(env["MQTT_DASHBOARD_USER"], env["MQTT_DASHBOARD_PASS"])
    peer.connect("127.0.0.1", int(env.get("MQTT_PORT", 1883)))
    peer.loop_start()
    begin = len(captured)
    events, actions = [], []
    try:
        with httpx.Client(base_url=web, headers={"Origin": web}) as app:
            require(app.post("/api/login", data={"password": password}).status_code == 303, "login")
            with app.stream("GET", "/api/live") as feed, (work / "sim-probe.jsonl").open(encoding="utf-8") as f:
                require(feed.status_code == 200, "SSE")
                f.seek(0, 2)
                session = {}
                done = threading.Event()

                def listen():
                    for line in feed.iter_lines():
                        if done.is_set():
                            break
                        if line.startswith("data: "):
                            event = json.loads(line[6:])
                            if event.get("name") == "status":
                                session["status"] = event["msg"]
                            if event["kind"] in ("tab", "grant"):
                                session[event["kind"]] = event

                reader = threading.Thread(target=listen, daemon=True)
                reader.start()
                try:
                    run_cases(app, session, peer, contract, work, captured, f, events, actions)
                finally:
                    done.set()
                    reader.join(2)
        sent = unique(m for n, m, _ in captured[begin:] if n == "cmd/manual")
        got = unique((e["msg"] for e in events if e["kind"] == "arrival" and e["topic"] == "cmd/manual"))
        require(sent == got and set(sent) == {tuple(a["key"]) for a in actions}, "fault transport or replay")
        return ", ".join(a["case"] for a in actions)
    finally:
        peer.disconnect()
        peer.loop_stop()
        (work / "faults.json").write_text(json.dumps(dict(actions=actions, events=events,
            broker=[m for n, m, _ in captured[begin:] if n in ("cmd/manual", "cmd/mode", "sensors")])),
            encoding="utf-8")


def run_cases(app, session, peer, contract, work, captured, stream, events, actions):
    order = 0
    src = "dash-" + secrets.token_hex(3)

    def until(kind, predicate=lambda e: True):
        def read():
            while True:
                pos = stream.tell()
                line = stream.readline()
                if not line.endswith("\n"):
                    stream.seek(pos)
                    return
                e = json.loads(line)
                events.append(e)
                if e["kind"] == kind and predicate(e):
                    return e
        return wait(read, kind)

    def fixture(action):
        temp = work / "fixture.tmp"
        temp.write_text(action, encoding="ascii")
        temp.replace(work / "sim-probe.fixture")
        until("fixture", lambda e: e["action"] == action)

    def api(mode=None):
        nonlocal order
        order += 1
        old = session.get("grant")
        grant = "" if mode == "estop" else wait(lambda: session.get("grant") is not old and
                                                session.get("grant", {}).get("grant"), "new grant")
        tab = session["tab"]
        r = app.post("/api/commands", json=dict(tab=tab["id"], order=order, grant=grant,
                     topic="cmd/mode" if mode else "cmd/manual", fields={"m": mode} if mode else {"l": .4, "r": .4}))
        require(r.status_code == 202 and r.headers["x-flybot-src"] == tab["src"], f"order {order} {mode or 'drive'} HTTP {r.status_code}")
        key = tab["src"], int(r.headers["x-flybot-seq"])
        arrival = until("arrival", lambda e: identity(e["msg"]) == key)
        require(arrival["topic"] == ("cmd/mode" if mode else "cmd/manual"), "wrong topic")
        if mode:
            change = until("estop" if mode == "estop" else "mode")
            require(change["mode"] == mode and change["msg"] == arrival["msg"], "mode not applied")
            return change["robot_ms"]
        accepted = until("manual", lambda e: identity(e["msg"]) == key)
        require(arrival["sensor_ms"] > arrival["context"] and arrival["bid"] == arrival["msg"]["bid"]
                and accepted["expires"] == accepted["robot_ms"] + 300, "invalid fresh movement")
        actions.append(dict(case="fresh drive", key=key))
        tick = until("tick", lambda e: e["active"] == list(key) and e["output"] != [0, 0])
        require(tick["allowed"], "drive not authorized")
        return tick["robot_ms"]

    def sensor(after):
        return wait(lambda: next((m for n, m, _ in reversed(captured)
                                  if n == "sensors" and m["up"] > after and m["d"] == 100), None), "frame")

    def deny(case, frame, **override):
        msg = dict(v=3, src=src, seq=len(actions), up=len(actions)*100, l=.7, r=.7, ttl=300,
                   bid=frame["bid"], rs=frame["seq"])
        msg.update(override)
        actions.append(dict(case=case, key=identity(msg)))
        peer.publish(contract.topic("cmd/manual"), contract.encode("cmd/manual", msg), qos=0).wait_for_publish(2)
        e = until("arrival", lambda e: e["msg"] == msg)
        now = e["robot_ms"]
        age = now - frame["up"]
        require(e["mode"] == "manual" and e["connected"] and not e["retained"], case)
        require((e["bid"] != msg["bid"]) == (case == "wrong boot"), case)
        if case in ("wrong boot", "unissued", "stale"):
            require(e["range_valid"] and frame["up"] > e["context"], case)
        if case == "wrong boot":
            require(e["bid"] != msg["bid"] and e["sensor_ms"] == frame["up"] and 0 <= age <= 500, case)
        elif case == "unissued":
            require(e["sensor_ms"] is None and msg["rs"] > e["sensor_seq"], case)
        elif case == "stale":
            require(e["sensor_ms"] == frame["up"] > e["context"] and age > 500, case)
        else:
            change = lost if case == "range loss" else restored
            require(e["sensor_ms"] == frame["up"] < change == e["context"] <= now and 0 <= age <= 500
                    and e["range_valid"] == (case == "pre-recovery"), case)
        result = until("denied", lambda e: e["msg"] == msg)
        require(stopped(result) and result["robot_ms"] == now, case)

    def quiet(start, duration):
        until("tick", lambda e: e["robot_ms"] >= start + duration)
        samples = {e["robot_ms"]: e for e in events if e["kind"] == "tick"}
        require(all(stopped(samples[t]) for t in range(start, start + duration + 1, 5)), "motion without rearm")

    mode = api("manual")
    frame = sensor(mode)
    deny("wrong boot", frame, bid=frame["bid"] % 0xffffffff + 1)
    deny("unissued", frame, rs=0xffffffff)
    quiet(mode, 550)
    # Wait in robot time so this frame is stale even on a busy host.
    until("tick", lambda e: e["robot_ms"] > frame["up"] + 500)
    deny("stale", frame)
    quiet(mode, events[-1]["robot_ms"] - mode + 10)
    moving_at = api()
    frame = sensor(moving_at)
    fixture("missing")
    lost = until("echo", lambda e: e["raw"] is None)["robot_ms"]
    require(moving_at < lost < moving_at + 300, "loss outside movement")
    deny("range loss", frame)
    fixture("stable")
    restored = until("echo", lambda e: e["distance"] == 100)["robot_ms"]
    require(restored > lost, "no range recovery")
    deny("pre-recovery", frame)
    quiet(lost, restored - lost + 350)
    moving_at = api()
    fixture("disconnect")
    down = until("link", lambda e: not e["connected"])["robot_ms"]
    require(moving_at <= down < moving_at + 300, "disconnect outside movement")
    quiet(down, 100)
    fixture("reconnect")
    up = until("link", lambda e: e["connected"])["robot_ms"]
    quiet(down, up - down + 400)
    # Offline status fences the hub. Explicitly request the mode again.
    wait(lambda: session.get("status", {}).get("up", -1) >= up and
         session["status"].get("st") == "manual", "post-reconnect robot status", timeout=12)
    api("manual")
    moving_at = api()
    estop = api("estop")
    require(moving_at <= estop < moving_at + 300, "stop outside movement")
    quiet(estop, 550)
