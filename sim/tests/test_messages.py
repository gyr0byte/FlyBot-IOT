"""Contract messages: building, validation, and every message the simulator actually publishes."""
import json

import pytest

from flybot_sim.config import load_scenario
from flybot_contract import Contract, ContractError, Outbox, offline_status
from flybot_sim.link import FakeLink
from flybot_sim.sim import Simulation

C = Contract("01")


def run_sim(seconds, scenario="default", brain=None, link=None, **kw):
    """Run the simulator offline. brain(sim, sensors_seq) may inject commands each sensors tick."""
    link = link or FakeLink(C)
    sim = Simulation(load_scenario(scenario), link, **kw)
    for _ in range(int(seconds * 1000) // 5):
        seq = sim.step()
        if brain and seq is not None:
            brain(sim, seq)
    return sim, link


def published(link, name):
    return [m for n, m in link.published if n == name]


# ----------------------------------------------------------------------------- contract basics

def test_topics_and_versions_come_from_the_schemas():
    assert C.topic("cmd/motor") == "flybot/01/cmd/motor"
    assert C.name_of("flybot/01/cmd/sleep") == "cmd/sleep"
    assert C.name_of("flybot/02/cmd/sleep") is None
    assert C.versions["brain/control"] == 4 and C.versions["sensors"] == 2


def test_outbox_counts_seq_per_topic_and_validates():
    ob = Outbox(C)
    a = ob.build("ping", 100, bid=2847193551)
    b = ob.build("ping", 200, bid=2847193551)
    c = ob.build("reward", 300, bid=2847193551, r=1, src="btn")
    assert (a["seq"], b["seq"], c["seq"]) == (0, 1, 0)
    assert list(a) == ["v", "seq", "up", "bid"]


def test_invalid_outgoing_message_raises_and_does_not_consume_seq():
    ob = Outbox(C)
    with pytest.raises(ContractError):
        ob.build("sensors", 0, ol=1.5, **{"or": 0.1}, d=10.0, lt=None, bat=7.5)   # ol > 1
    with pytest.raises(ContractError):
        ob.build("reward", 0, r=1, src="dash")                                  # bare "dash"
    assert ob.build("reward", 0, bid=2847193551, r=1, src="btn")["seq"] == 0


def test_decode_rejects_invalid_and_unknown_version():
    with pytest.raises(ContractError):
        C.decode("cmd/motor", b'{"v":2,"bid":7,"seq":1,"up":1,"l":2,"r":0,"ttl":300,"rs":0}')
    with pytest.raises(ContractError):
        C.decode("cmd/motor", b'{"v":2,"seq":1,"up":1,"l":0,"r":0,"ttl":300,"rs":0}')
    with pytest.raises(ContractError):
        C.decode("cmd/motor", b"not json")


def test_last_will_is_the_contract_offline_message():
    lwt = offline_status(C, 2310, bid=2847193551)
    assert lwt == {"v": 3, "seq": 0, "up": 2310, "bid": 2847193551, "st": "offline"}


# ----------------------------------------------------------------------------- what the simulator publishes

def test_every_published_message_is_valid_and_has_increasing_seq():
    sim, link = run_sim(30)
    names = {n for n, _ in link.published}
    assert {"sensors", "status", "events", "ping"} <= names
    by_topic = {}
    for name, msg in link.published:
        C.validate(name, msg)                               # FakeLink already did; be explicit
        by_topic.setdefault(name, []).append(msg["seq"])
    for name, seqs in by_topic.items():
        assert seqs == list(range(len(seqs))), name
    assert all(len(json.dumps(m, separators=(",", ":"))) < 128 for m in published(link, "sensors"))


def test_sensor_rate_is_20_hz_and_keys_in_contract_order():
    sim, link = run_sim(10)
    s = published(link, "sensors")
    assert len(s) == 200
    assert [m["up"] for m in s[:3]] == [0, 50, 100]
    assert list(s[0]) == ["v", "seq", "up", "bid", "ol", "or", "d", "lt", "bat"]
    assert {m["bid"] for m in s} == {sim.bid} and 1 <= sim.bid <= 4294967295


def test_odour_is_null_during_warmup_then_numbers():
    sim, link = run_sim(8)
    s = published(link, "sensors")
    assert s[10]["ol"] is None and s[10]["or"] is None
    assert isinstance(s[-1]["ol"], float) and 0.0 <= s[-1]["ol"] <= 1.0


def test_boot_event_then_status_retained_shape():
    sim, link = run_sim(8)   # odour warm-up is 5 s
    ev = published(link, "events")
    assert ev[0]["e"] == "boot" and ev[0]["rst"] == "power_on"
    st = published(link, "status")
    assert st[0]["st"] == "boot" and st[-1]["st"] in ("cloud", "fallback")


def test_without_a_brain_the_robot_falls_back_and_wanders():
    sim, link = run_sim(12)
    kinds = [m["e"] for m in published(link, "events")]
    assert "fallback_on" in kinds
    assert sim.edge.state == "fallback"
    assert sim.robot.path_length > 0.2


def test_answering_each_sensors_message_keeps_cloud_control():
    def brain(sim, seq):
        sim.link.send("cmd/motor", {"v": 2, "bid": sim.bid, "seq": seq, "up": sim.t_ms, "l": 0.3, "r": 0.3, "ttl": 300, "rs": seq})

    sim, link = run_sim(12, brain=brain)
    assert sim.edge.state in ("cloud", "escape")
    assert "fallback_on" not in [m["e"] for m in published(link, "events")]
    assert sim.results()["crtt_median_ms"] is not None


def test_estop_retained_keeps_robot_still():
    link = FakeLink(C)
    link.send("cmd/mode", {"v": 3, "bid": 7, "rs": 0, "seq": 4, "up": 1, "m": "estop", "src": "dash-3fa2c1"}, retained=True)
    sim, _ = run_sim(10, link=link)
    assert sim.edge.state == "estop"
    assert sim.robot.path_length == pytest.approx(0.0, abs=1e-9)
    assert published(link, "status")[-1]["m"] == "estop"


def test_invalid_inbound_command_is_rejected_not_obeyed():
    link = FakeLink(C)
    sim, _ = run_sim(8, link=link)
    link.send("cmd/motor", {"v": 2, "bid": sim.bid, "seq": 0, "up": 1, "l": 5.0, "r": 0.0, "ttl": 300, "rs": 0})
    assert link.invalid_in == 1
    sim.step()
    assert sim.edge.motor_cmd is None


def test_buttons_publish_reward_from_btn():
    sim, link = run_sim(1)
    sim.press_reward(1)
    sim.press_reward(-1)
    assert [(m["r"], m["src"]) for m in published(link, "reward")] == [(1, "btn"), (-1, "btn")]


def test_sleep_from_brain_stops_robot():
    state = {"slept": False}

    def brain(sim, seq):
        if sim.t_ms > 9000 and not state["slept"]:
            state["slept"] = True
            sim.link.send("cmd/sleep", {"v": 1, "seq": 0, "up": sim.t_ms, "s": True, "why": "dark"})
        elif not state["slept"]:
            sim.link.send("cmd/motor", {"v": 2, "bid": sim.bid, "seq": seq, "up": sim.t_ms, "l": 0.3, "r": 0.3, "ttl": 300, "rs": seq})

    sim, link = run_sim(12, brain=brain)
    assert sim.edge.state == "sleep"
    assert published(link, "status")[-1]["st"] == "sleep"


def test_lockstep_results_leave_latency_empty():
    def brain(sim, seq):
        sim.link.send("cmd/motor", {"v": 2, "bid": sim.bid, "seq": seq, "up": sim.t_ms, "l": 0.3, "r": 0.3, "ttl": 300, "rs": seq})

    sim, _ = run_sim(8, brain=brain, lockstep=True)
    r = sim.results()
    assert r["rtt_median_ms"] is None and r["crtt_median_ms"] is None


def test_thrown_object_triggers_escape_through_the_whole_chain():
    """World -> ultrasonic -> distance filter -> edge looming detector -> escape event."""
    def brain(sim, seq):   # a brain that keeps the robot standing still, facing open space
        sim.link.send("cmd/motor", {"v": 2, "bid": sim.bid, "seq": seq, "up": sim.t_ms, "l": 0.0, "r": 0.0, "ttl": 300, "rs": seq})
        if 9000 <= sim.t_ms < 9050:     # brain() runs on sensors ticks only (every 50 ms)
            sim.launch_looming()

    sim, link = run_sim(11, scenario="night", brain=brain)   # night: no obstacles, open arena
    ev = [m for m in published(link, "events") if m["e"] == "escape"]
    assert len(ev) == 1
    assert 0 < ev[0]["ttc"] < 700 and ev[0]["d"] < 80
    assert sim.robot.path_length > 0.03          # it actually backed off and turned


def test_robot_holds_still_during_odour_warmup_whatever_the_brain_says():
    """Contract section 5: in boot the motors are off and commands are ignored; no watchdog."""
    link = FakeLink(C)
    sim = Simulation(load_scenario("default"), link)
    path_in_boot, boot_end = 0.0, None
    for _ in range(7000 // 5):
        in_boot = sim.edge.state == "boot"
        seq = sim.step()
        if seq is not None:  # a brain demanding full speed from the very first sensors message
            link.send("cmd/motor", {"v": 2, "bid": sim.bid, "seq": seq, "up": sim.t_ms, "l": 1.0, "r": 1.0, "ttl": 300, "rs": seq})
        if in_boot and sim.edge.state == "boot":
            path_in_boot = sim.robot.path_length              # distance covered while still booting
        elif in_boot and boot_end is None:
            boot_end = sim.t_ms
    assert path_in_boot == 0.0                              # not a millimetre during warm-up
    assert 5000 <= boot_end <= 5100                         # boot ends when calibration finishes
    sts = [m["st"] for m in published(link, "status")]
    assert sts[:2] == ["boot", "cloud"]
    assert "fallback_on" not in [m["e"] for m in published(link, "events")]
    assert sim.robot.path_length > 0.2                      # and it drives once out of boot


def test_manual_requires_a_sensor_after_range_recovery_and_expires_at_output():
    sim = Simulation(load_scenario("default"), FakeLink(C))
    edge = sim.edge
    edge.on_link(True, 0)
    edge.set_odour_ready(True)
    edge.on_mode(dict(src="dash-123abc", m="manual", seq=0, up=1), 1)
    edge.on_distance(100, 100, 2)
    edge.update(2)
    assert edge.state == "manual"
    sim.recent_sensors[1519] = 75950
    edge.on_distance(None, 100, 75955)
    edge.update(75955)
    edge.on_distance(100, 100, 75960)
    assert edge.command_context_since == 75960
    sim.t_ms = 75985

    def drive(seq, bid, rs):
        msg = dict(v=3, src="dash-123abc", l=.5, r=.5, ttl=300, seq=seq,
                   up=1000 + seq, bid=bid, rs=rs)
        sim.handle(("msg", "cmd/manual", msg, False))

    sim.recent_sensors.update({1518: 75960, 1520: 75970})
    drive(6, sim.bid, 1519)
    drive(7, sim.bid, 1518)
    drive(8, sim.bid % 0xffffffff + 1, 1520)
    assert sim.rejected_movement == 3 and edge.manual_cmd is None
    assert edge.update(75985) == (0, 0)
    drive(9, sim.bid, 1520)
    assert edge.update(76000)[0] > 0
    for t in range(76040, 76300, 40):
        edge.on_distance(100, 100, t)
        assert edge.update(t)[0] > 0
    assert edge.update(76285) == (0, 0)
    assert not edge._motion_allowed(76285)
    sim.t_ms = 76500
    drive(10, sim.bid, 1520)
    assert sim.rejected_movement == 4
