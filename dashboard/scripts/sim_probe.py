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


def record(**fields):
    with observe.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(dict(wall_ms=time.time_ns() // 1_000_000, **fields)) + "\n")


class ObservedSimulation(Simulation):
    pending = None
    last_output = None

    def handle(self, item):
        edge, now = self.edge, self.t_ms
        before = edge.manual_cmd
        if item[0] == "msg" and item[1] in ("cmd/manual", "cmd/mode"):
            _, name, msg, retained = item
            record(kind="arrival", topic=name, msg=msg, retained=retained, robot_ms=now,
                   context=edge.command_context_since, sensor_ms=self.recent_sensors.get(msg["rs"]),
                   current=msg["bid"] == self.bid and self._current_sensor(msg["rs"], now),
                   range_valid=edge._valid_range(now), mode=edge.mode)
        super().handle(item)
        if item[:2] == ("msg", "cmd/manual"):
            msg = item[2]
            if edge.manual_cmd is not None and edge.manual_cmd is not before:
                self.pending = msg
                record(kind="manual", msg=msg, robot_ms=now, expires=edge.manual_cmd.expires_ms,
                       state=edge.state, sensor_seq=self.last_sensors_seq, bid=self.bid)
            else:
                record(kind="denied" if msg["l"] or msg["r"] else "stop", msg=msg, robot_ms=now)
        if item[:2] == ("msg", "cmd/mode"):
            msg = item[2]
            record(kind="estop" if msg["m"] == "estop" else "mode", msg=msg,
                   robot_ms=now, state=edge.state, mode=edge.mode)

    def step(self):
        # Simulation.step advances the clock *after* applying this step's output.
        edge, now = self.edge, self.t_ms
        context = edge.command_context_since
        result = super().step()
        if context != edge.command_context_since:
            record(kind="context", robot_ms=now, context=edge.command_context_since,
                   range_valid=edge._valid_range(now), mode=edge.mode, output=edge.out)
        if self.pending:
            command = edge.manual_cmd
            allowed = edge._motion_allowed(now)
            output = (self.pending["src"], self.pending["seq"], allowed, edge.out)
            if output != self.last_output:
                record(kind="output", msg=self.pending, robot_ms=now, allowed=allowed, output=edge.out)
                self.last_output = output
            if command is None:
                record(kind="revoked", msg=self.pending, robot_ms=now, output=edge.out, allowed=allowed)
                self.pending = None
            elif now >= command.expires_ms:
                record(kind="ttl", msg=self.pending, robot_ms=now, expired_ms=command.expires_ms,
                       target=edge._target(now), allowed=allowed, output=edge.out)
                self.pending = None
        return result


contract = Contract()
link = open_link(contract)
try:
    run_realtime(ObservedSimulation(load_scenario("default"), link, contract),
                 lambda sim: sim.t_ms >= 240_000)
finally:
    link.stop()
