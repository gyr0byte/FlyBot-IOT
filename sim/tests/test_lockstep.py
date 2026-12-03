"""Deterministic lockstep checks with contract-valid replies and no broker."""
import queue
import heapq
import itertools
from types import SimpleNamespace

import pytest

from flybot_contract import Contract, Outbox
from flybot_sim import runner
from flybot_sim.config import load_scenario
from flybot_sim.edge import CLOUD, ESTOP, FALLBACK, MANUAL, SLEEP
from flybot_sim.link import FakeLink
from flybot_sim.sim import Simulation
from flybot_sim.sleep_sync import SensorProgress


class ImmediateInbox(queue.Queue):
    def get(self, block=True, timeout=None):
        # The scripted link enqueues all replies before the runner reads them.
        return super().get(block=False)


class ReplyLink(FakeLink):
    def __init__(self, reply):
        super().__init__(Contract())
        self.inbox = ImmediateInbox()
        self.inbox.put(("link", True))
        self.outbox = Outbox(self.contract)
        self.reply = reply

    def publish(self, name, msg):
        super().publish(name, msg)
        if name == "sensors":
            self.reply(self, msg)

    def emit(self, name, up, **fields):
        msg = self.outbox.build(name, up, **fields)
        self.send(name, msg)
        return msg


@pytest.fixture
def run(monkeypatch):
    monkeypatch.setattr(runner, "time", SimpleNamespace(perf_counter=lambda: 0.0))

    def run_trial(reply, until_ms, **edge_overrides):
        scenario = load_scenario("default")
        scenario.edge.update(odour_warmup_ms=0, boot_mode_wait_ms=0, **edge_overrides)
        sim = Simulation(scenario, ReplyLink(reply), lockstep=True)
        stats = runner.run_lockstep(sim, lambda s: s.up >= until_ms)
        return sim, stats

    return run_trial


@pytest.mark.parametrize("state", [SLEEP, MANUAL, ESTOP])
def test_transition_during_wait_cancels_motor_expectation(run, state):
    def reply(link, sensor):
        if state == SLEEP:
            link.emit("cmd/sleep", sensor["up"], s=True, why="dark")
        else:
            link.emit("cmd/mode", sensor["up"], m=state, src="dash-abcdef")

    sim, stats = run(reply, 5)
    assert sim.edge.state == state
    assert stats.waits == 1
    assert stats.matched == stats.timeouts == stats.free_run_entries == 0


def test_late_sleep_refresh_cancels_the_wait_after_watchdog_wake(run):
    def reply(link, sensor):
        if sensor["seq"] in (0, 2):
            link.emit("cmd/sleep", sensor["up"], s=True, why="dark")
        elif sensor["seq"] == 3:
            link.emit("cmd/sleep", sensor["up"], s=False, why="light")
            link.emit("cmd/motor", sensor["up"], l=0.5, r=0.5, ttl=300, rs=sensor["seq"])
        elif sensor["seq"] == 4:
            link.emit("cmd/motor", sensor["up"], l=0.5, r=0.5, ttl=300, rs=sensor["seq"])

    sim, stats = run(reply, 205, sleep_timeout_ms=50)
    assert sim.edge.state == CLOUD
    assert stats.waits == 3 and stats.matched == 1
    assert stats.timeouts == stats.free_run_entries == 0


def test_delayed_replies_to_earlier_sensor_frames_do_not_release_wait(run):
    def reply(link, sensor):
        up, seq = sensor["up"], sensor["seq"]
        if seq == 0:
            earlier.extend(link.emit("cmd/motor", up, l=value, r=value, ttl=300, rs=seq)
                           for value in (0.1, 0.2))
        else:
            for command in earlier:  # late seq 0 and duplicate seq 1
                link.send("cmd/motor", command)
            link.emit("cmd/motor", up, l=0.3, r=0.3, ttl=300, rs=0)
            link.emit("cmd/motor", up, l=0.5, r=0.5, ttl=300, rs=seq)

    earlier = []
    sim, stats = run(reply, 55)
    assert stats.waits == stats.matched == 2
    assert stats.timeouts == 0
    assert sim.edge.streams.dropped == 2
    assert sim.edge.motor_cmd.l == sim.edge.motor_cmd.r == 0.5


def test_missing_motor_replies_still_trigger_free_run_and_edge_fallback(run):
    sim, stats = run(lambda *_: None, 600)
    assert stats.matched == 0
    assert stats.timeouts == runner.MAX_TIMEOUTS and stats.free_run_entries == 1
    assert sim.edge.state == FALLBACK


def test_only_live_current_context_sensor_replies_drive_after_estop_and_reconnect(run):
    sim, _ = run(lambda *_: None, 105)
    old_rs = sim.last_sensors_seq
    assert sim.edge.state == CLOUD
    link = sim.link
    link.emit("cmd/mode", sim.t_ms, m="estop", src="bot")
    sim.step()
    link.emit("cmd/mode", sim.t_ms, m="auto", src="bot")
    sim.step()
    link.emit("cmd/motor", sim.t_ms, l=0.7, r=0.7, ttl=300, rs=old_rs)
    sim.step()
    assert sim.edge.motor_cmd is None and sim.edge.out == (0.0, 0.0)
    for _ in range(10):
        sim.step()
    current_rs = sim.last_sensors_seq
    msg = link.outbox.build("cmd/motor", sim.t_ms, l=0.5, r=0.5, ttl=300, rs=current_rs)
    link.send("cmd/motor", msg, retained=True)
    sim.step()
    assert sim.edge.motor_cmd is None
    link.send("cmd/motor", msg)
    sim.step()
    assert sim.edge.motor_cmd.l == 0.5
    link.inbox.put(("link", False))
    link.inbox.put(("link", True))
    link.emit("cmd/motor", sim.t_ms, l=0.7, r=0.7, ttl=300, rs=current_rs)
    sim.step()
    assert sim.edge.motor_cmd is None


class TimedInbox(queue.Queue):
    """Virtual wall time. Delayed worker and MQTT responses run only while the runner waits."""

    def __init__(self):
        super().__init__()
        self.now = 0.0
        self.events = []
        self.order = itertools.count()

    def later(self, seconds, call):
        heapq.heappush(self.events, (self.now + seconds, next(self.order), call))

    def get(self, block=True, timeout=None):
        if not block:
            return super().get(block=False)
        end = self.now + timeout
        while self.empty() and self.events and self.events[0][0] <= end:
            self.now, _, call = heapq.heappop(self.events)
            call()
        if self.empty():
            self.now = end
        return super().get(block=False)


def sleeping_sim(monkeypatch, reply):
    link = ReplyLink(reply)
    link.inbox = TimedInbox()
    link.inbox.put(("link", True))
    monkeypatch.setattr(runner, "time", SimpleNamespace(perf_counter=lambda: link.inbox.now))
    sc = load_scenario("default")
    sc.edge.update(odour_warmup_ms=0, boot_mode_wait_ms=0)
    return Simulation(sc, link, lockstep=True)


def test_sleep_waits_for_delayed_ticks_refresh_and_wake_motor(monkeypatch):
    progress = SensorProgress()
    consumed = []
    refreshed = []

    def reply(link, sensor):
        seq = sensor["seq"]
        # The next frame must not arrive while its predecessor is still queued.
        assert len(consumed) == seq
        names = []
        if seq in (0, 100, 200, 300):
            names.append(("cmd/sleep", link.outbox.build("cmd/sleep", seq, s=True, why="dark")))
            refreshed.append(sensor["up"])
        if seq == 330:
            names.append(("cmd/sleep", link.outbox.build("cmd/sleep", seq, s=False, why="light")))
        if seq >= 330:
            names.append(("cmd/motor", link.outbox.build("cmd/motor", seq, l=.1, r=.1, ttl=300, rs=seq)))

        def complete():
            consumed.append(seq)
            progress.processed(sensor, names, seq < 330)

        link.inbox.later(.008, complete)
        for j, (name, msg) in enumerate(names):
            link.inbox.later(.012 + .003 * j, lambda n=name, m=msg: link.send(n, m))

    sim = sleeping_sim(monkeypatch, reply)
    states = []
    step = sim.step

    def observe_step():
        states.append(sim.edge.state)
        return step()

    sim.step = observe_step
    st = runner.run_lockstep(sim, lambda s: s.up >= 16600, sleep_progress=progress)
    assert all(state == SLEEP for state in states[1:3301])
    assert sim.edge.state == CLOUD and sim.last_motor_reply == 331
    assert refreshed == [0, 5000, 10000, 15000]
    assert st.sleep_waits == 331 and st.sleep_sync_failures == st.sleep_paced_ms == st.timeouts == 0
    assert st.matched == 1 and st.waits == 2
    assert consumed == list(range(332))


@pytest.mark.parametrize("mode", [MANUAL, ESTOP])
def test_manual_or_estop_interrupts_a_stalled_sleep_barrier(monkeypatch, mode):
    progress = SensorProgress()

    def reply(link, sensor):
        if sensor["seq"] == 0:
            cmd = link.emit("cmd/sleep", 0, s=True, why="user")
            progress.processed(sensor, [("cmd/sleep", cmd)], True)
        elif sensor["seq"] == 1:
            link.inbox.later(.01, lambda: link.emit("cmd/mode", 1, m=mode, src="dash-abcdef"))

    sim = sleeping_sim(monkeypatch, reply)
    st = runner.run_lockstep(sim, lambda s: s.up >= 100, sleep_progress=progress)
    assert sim.edge.state == mode and st.sleep_waits == 2
    assert st.sleep_sync_failures == st.timeouts == st.sleep_paced_ms == 0
    assert sim.link.inbox.now == .01


@pytest.mark.parametrize("robot_link_drops", [True, False])
def test_sleep_watchdog_still_runs_with_no_brain_progress(monkeypatch, robot_link_drops):
    progress = SensorProgress()

    def reply(link, sensor):
        if sensor["seq"] == 0:
            cmd = link.emit("cmd/sleep", 0, s=True, why="user")
            progress.processed(sensor, [("cmd/sleep", cmd)], True)
        elif sensor["seq"] == 1 and robot_link_drops:
            def disconnect():
                link.connected = False
                link.inbox.put(("link", False))
            link.inbox.later(.01, disconnect)

    sim = sleeping_sim(monkeypatch, reply)
    sleeping = []
    step = sim.step

    def observe_step():
        if sim.edge.state == SLEEP:
            sleeping.append(sim.up)
        return step()

    sim.step = observe_step
    st = runner.run_lockstep(sim, lambda s: s.up >= 15100, sleep_progress=progress)
    assert sleeping[0] == 5 and sleeping[-1] == 15010   # strict > 15 s, in 5 ms physics steps
    assert st.sleep_sync_failures == 1 and st.sleep_paced_ms >= 14900
    assert sim.link.inbox.now >= 14.9 and sim.edge.state != SLEEP


def test_user_wake_and_wrong_boot_progress(monkeypatch):
    progress = SensorProgress()

    def reply(link, sensor):
        seq = sensor["seq"]
        outputs = []
        if seq == 0:
            outputs.append(("cmd/sleep", link.emit("cmd/sleep", 0, s=True, why="user")))
        if seq >= 3:
            outputs.append(("cmd/motor", link.emit("cmd/motor", seq, l=0, r=0, ttl=300, rs=seq)))
        progress.processed(sensor, outputs, seq <= 2)

    sim = sleeping_sim(monkeypatch, reply)
    # A delayed user wake lands while the brain acknowledgement is also delayed.
    original = sim.link.reply

    def with_delay(link, sensor):
        if sensor["seq"] == 2:
            assert progress.frame(sensor["bid"] + 1, 1) is None
            link.inbox.later(.005, lambda: link.emit("cmd/sleep", 1, s=False, why="user"))
            link.inbox.later(.01, lambda: original(link, sensor))
        else:
            original(link, sensor)

    sim.link.reply = with_delay
    st = runner.run_lockstep(sim, lambda s: s.up >= 155, sleep_progress=progress)
    assert st.sleep_sync_failures == 0 and st.sleep_waits >= 3
    assert sim.edge.state == CLOUD and sim.last_motor_reply == 3


def test_progress_counts_skipped_frames_per_boot():
    progress = SensorProgress()
    for seq in (0, 1, 3):
        progress.processed({"bid": 5, "seq": seq}, [], True)
    assert progress.frame(4, 3) is None
    assert progress.frame(5, 3).missing == 1
    progress.processed({"bid": 6, "seq": 0}, [], True)
    assert progress.frame(6, 0).missing == 0
