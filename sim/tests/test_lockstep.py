"""Deterministic lockstep checks with contract-valid replies and no broker."""
import queue
from types import SimpleNamespace

import pytest

from flybot_contract import Contract, Outbox
from flybot_sim import runner
from flybot_sim.config import load_scenario
from flybot_sim.edge import CLOUD, ESTOP, FALLBACK, MANUAL, SLEEP
from flybot_sim.link import FakeLink
from flybot_sim.sim import Simulation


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
