"""Independent revision 11 manual-drive checks. No imports from the edge under test."""
import statistics


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def identity(msg):
    return msg["src"], msg["seq"]


def unique(items, key=identity):
    indexed = {}
    for item in items:
        k = key(item)
        require(k not in indexed, f"duplicate {k}")
        indexed[k] = item
    return indexed


def moving(msg):
    return msg["l"] != 0 or msg["r"] != 0


def stopped(event):
    return event["output"] == [0, 0] and not event["allowed"]


def audit(events, publications, sensors, nominal):
    """Join every sender, including the websocket driver and the stop-ordering tab."""
    frames = unique(sensors, lambda m: (m["bid"], m["seq"]))
    sent = unique(m for m in publications if moving(m))
    arrivals, decisions, ticks = {}, {}, {}
    valid, transition, active = False, None, None
    last_echo = None
    for e in events:
        kind, now = e["kind"], e["robot_ms"]
        if kind == "echo":
            raw, distance = e["raw"], e["distance"]
            present = raw is not None and 2 <= raw <= 400 and distance is not None and 2 <= distance <= 400
            if nominal and active:
                require(raw == distance == 100, "unstable echo during nominal movement")
            if valid != present:
                transition = now
            valid, last_echo = present, now
        elif kind == "arrival" and e["topic"] == "cmd/manual" and moving(e["msg"]):
            msg = e["msg"]
            k = identity(msg)
            require(k in sent and msg == sent[k] and k not in arrivals, f"unexpected arrival {k}")
            frame = frames.get((msg["bid"], msg["rs"]))
            require(frame and msg["bid"] == e["bid"] and msg["ttl"] == 300 and not e["retained"],
                    f"invalid publication {k}")
            issued = frame["up"]
            require(e["sensor_ms"] == issued and 0 <= now - issued <= 500
                    and 0 <= e["sensor_seq"] - msg["rs"] <= 5, f"invalid reference {k}")
            require(e["connected"] and e["ready"] and e["mode"] == e["state"] == "manual",
                    f"unexpected control state {k}")
            require(last_echo is not None and 0 <= now - last_echo <= 200 and valid == e["range_valid"],
                    f"missing or contradictory echo {k}")
            # The inbox drains before this step's sonar sample. Only an observed
            # transition can explain a rejected frame, including a same-ms recovery.
            if transition is not None:
                require(e["context"] >= transition, f"missed range transition {k}")
            blocked = not valid or issued <= e["context"]
            if blocked:
                require(not nominal and transition == e["context"] and
                        (not valid or issued <= transition) and transition <= now,
                        f"unproven interlock {k}")
            if nominal:
                require(frame["d"] == 100 and raw == 100 and distance == 100, f"unstable range {k}")
            arrivals[k] = (e, blocked)
        elif kind in ("manual", "denied"):
            k = identity(e["msg"])
            arrival, blocked = arrivals[k]
            require(k not in decisions and e["msg"] == sent[k] and now == arrival["robot_ms"],
                    f"unmatched decision {k}")
            require((kind == "denied") == blocked, f"wrong decision {k}")
            if blocked:
                require(stopped(e), f"output on denial {k}")
            else:
                require(e["expires"] == now + 300, f"expiry {k}")
                active = k
            decisions[k] = e
        elif kind in ("stop", "context", "link"):
            active = None
        elif kind == "tick":
            require(now not in ticks, f"duplicate tick {now}")
            ticks[now] = e
            if active and now >= decisions[active]["expires"]:
                active = None
            if active:
                require(e["active"] == list(active) and valid and e["connected"] and
                        e["context"] == arrivals[active][0]["context"] and e["mode"] == "manual",
                        f"unauthorized active demand at {now}")
            else:
                require(stopped(e), f"unauthorized output at {now}")
            require(e["allowed"] or stopped(e), f"inhibited output at {now}")
    require(unique(publications) == unique(e["msg"] for e in events
            if e["kind"] == "arrival" and e["topic"] == "cmd/manual"), "transport mismatch")
    require(sent.keys() == arrivals.keys() == decisions.keys(), "missing manual arrival or decision")
    require(all(e["robot_ms"] in ticks for e in decisions.values()), "missing decision output")
    return arrivals, decisions, ticks


def drive(events, publications, sensors, report, nominal):
    arrivals, decisions, ticks = audit(events, publications, sensors, nominal)
    mover = report["driveSender"]
    motion = [m for m in report["motion"] if m["status"] == 202]
    requests = unique(motion)
    keys = {k for k in arrivals if k[0] == mover}
    require(keys == requests.keys() and len(keys) >= 18, "unmatched or insufficient drive samples")
    require(not nominal or len(motion) == len(report["motion"]), "nominal HTTP refusal")
    require(all(moving(m) for m in publications if m["src"] == mover), "unexpected browser stop")
    interval = statistics.median(b["at"] - a["at"] for a, b in zip(motion, motion[1:]))
    latency = [arrivals[k][0]["wall_ms"] - requests[k]["at"] for k in keys]
    require(85 <= interval <= 115 and all(0 <= ms < 225 for ms in latency), "cadence or latency")
    accepted = [e for k, e in decisions.items() if k in keys and e["kind"] == "manual"]
    require(accepted, "no accepted movement")
    start, end = min(arrivals[k][0]["robot_ms"] for k in keys), accepted[-1]["expires"]
    window = [ticks[t] for t in range(start, end + 5, 5)]
    require(any(e["allowed"] and e["output"] != [0, 0] for e in window), "no executed movement")
    require(all(not e["active"] or e["active"][0] == mover for e in window), "owner changed")
    if nominal:
        require(len({e["context"] for e in window}) == 1 and all(e["allowed"] for e in window[:-1]),
                "nominal context or authorization changed")
    last = accepted[-1]
    expiry = [e for e in events if e["kind"] == "ttl" and e["msg"] == last["msg"]]
    require(stopped(ticks[end]) and ticks[end]["wall_ms"] >= report["lossAt"], "unsafe loss deadline")
    if expiry:
        require(len(expiry) == 1 and stopped(expiry[0]) and expiry[0]["target"] == [0, 0]
                and expiry[0]["expired_ms"] == end and 0 <= expiry[0]["robot_ms"] - end <= 20,
                "invalid TTL stop")
        loss = "TTL"
    else:
        # A prior loss of echo clears the command itself. Demand must stay
        # disarmed through its original deadline even if range recovers.
        revoked = next(e for e in events if e["kind"] == "revoked" and e["msg"] == last["msg"])
        at = revoked["robot_ms"]
        require(not nominal and last["robot_ms"] <= at < end and
                any(e["kind"] == "echo" and e["robot_ms"] == at and e["distance"] is None for e in events)
                and all(stopped(ticks[t]) for t in range(at, end + 5, 5)), "unverified early stop")
        loss = "range revocation before TTL"
    denied = [k for k, e in decisions.items() if e["kind"] == "denied"]
    return (f"all senders {len(arrivals)} arrived, {len(decisions)-len(denied)} accepted, interlocks {denied}; "
            f"drive {len(accepted)}/{len(keys)} accepted, interval {interval:.0f} ms, "
            f"latency median/max {statistics.median(latency):.1f}/{max(latency)} ms", loss)
