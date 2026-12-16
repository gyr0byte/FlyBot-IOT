"""Run the real-time simulator continuously and journal edge timing for the dashboard smoke test."""
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sim"))
from flybot_contract import Contract
from flybot_sim.__main__ import open_link
from flybot_sim.config import load_scenario
from flybot_sim.runner import run_realtime
from flybot_sim.sim import Simulation

observe = Path(os.environ["FLYBOT_SIM_PROBE"])
nominal = "--nominal" in sys.argv
control = observe.with_suffix(".fixture")
journal = observe.open("a", encoding="utf-8")


def record(**fields):
    journal.write(json.dumps(dict(wall_ms=time.time_ns() // 1_000_000, **fields)) + "\n")


class ObservedSimulation(Simulation):
    pending = None
    fixture = "stable"

    def fixture_step(self):
        # Only the isolated nominal probe accepts local fixture instructions.
        if control.exists():
            action = control.read_text(encoding="ascii")
            control.unlink()
            record(kind="fixture", action=action, robot_ms=self.t_ms)
            if action == "disconnect":
                self.link.stop()
            elif action == "reconnect":
                if not self.link.start():
                    raise RuntimeError("probe failed to reconnect")
            elif action in ("stable", "missing"):
                self.fixture = action
            else:
                raise ValueError(action)


    def handle(self, item):
        edge, now = self.edge, self.t_ms
        before = edge.manual_cmd
        if item[0] == "msg" and item[1] in ("cmd/manual", "cmd/mode"):
            _, name, msg, retained = item
            record(kind="arrival", topic=name, msg=msg, retained=retained, robot_ms=now,
                   context=edge.command_context_since, sensor_ms=self.recent_sensors.get(msg["rs"]),
                   bid=self.bid, sensor_seq=self.last_sensors_seq, connected=edge.connected,
                   state=edge.state, range_at=edge.range_at, ready=edge.odour_ready,
                   range_valid=edge._valid_range(now), mode=edge.mode)
        super().handle(item)
        if item[0] == "link":
            record(kind="link", robot_ms=now, connected=item[1], context=edge.command_context_since,
                   output=edge.out)
        if item[:2] == ("msg", "cmd/manual"):
            msg = item[2]
            if not msg["l"] and not msg["r"]:
                self.pending = None
                record(kind="stop", msg=msg, robot_ms=now)
            elif edge.manual_cmd is not None and edge.manual_cmd is not before:
                self.pending = msg
                record(kind="manual", msg=msg, robot_ms=now, expires=edge.manual_cmd.expires_ms,
                       state=edge.state, sensor_seq=self.last_sensors_seq, bid=self.bid)
            else:
                record(kind="denied", msg=msg, robot_ms=now, output=edge.out,
                       allowed=edge._motion_allowed(now))
        if item[:2] == ("msg", "cmd/mode"):
            msg = item[2]
            record(kind="estop" if msg["m"] == "estop" else "mode", msg=msg,
                   robot_ms=now, state=edge.state, mode=edge.mode)

    def step(self):
        # Simulation.step advances the clock *after* applying this step's output.
        edge, now = self.edge, self.t_ms
        # Keep filesystem polling off the 5 ms physics path during the timed drive.
        if nominal and (now % 50 == 0 or self.fixture != "stable"):
            self.fixture_step()
        sampled = now >= self.next_us
        context = edge.command_context_since
        result = super().step()
        if sampled:
            record(kind="echo", robot_ms=now, raw=self.raw_d_cm, distance=self.values["d"])
        if context != edge.command_context_since:
            record(kind="context", robot_ms=now, context=edge.command_context_since,
                   range_valid=edge._valid_range(now), mode=edge.mode, output=edge.out)
        if edge.mode in ("manual", "estop") or self.pending:
            command = edge.manual_cmd
            active = self.pending if command is not None else None
            record(kind="tick", robot_ms=now, mode=edge.mode, state=edge.state, connected=edge.connected,
                   context=edge.command_context_since, allowed=edge._motion_allowed(now), output=edge.out,
                   active=[active["src"], active["seq"]] if active else None)
            if self.pending and command is None:
                record(kind="revoked", msg=self.pending, robot_ms=now, output=edge.out)
                self.pending = None
            elif self.pending and now >= command.expires_ms:
                record(kind="ttl", msg=self.pending, robot_ms=now, expired_ms=command.expires_ms,
                       target=edge._target(now), allowed=edge._motion_allowed(now), output=edge.out)
                self.pending = None
        if now % 50 == 0 or self.fixture != "stable":
            journal.flush()
        return result


contract = Contract()
link = open_link(contract)
try:
    sim = ObservedSimulation(load_scenario("default"), link, contract)
    if nominal:
        # Metres upstream of the real filter, range interlock and motor mixer.
        sim.ultrasonic.read = lambda world, robot: 1.0 if sim.fixture == "stable" else None
    run_realtime(sim, lambda sim: sim.t_ms >= 240_000)
finally:
    journal.close()
    link.stop()
