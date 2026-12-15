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

    def handle(self, item):
        before = self.edge.manual_cmd
        super().handle(item)
        if item[:2] == ("msg", "cmd/manual") and self.edge.manual_cmd is not before:
            msg = item[2]
            self.pending = msg if msg["l"] or msg["r"] else None
            record(kind="manual", msg=msg, state=self.edge.state, sensor_seq=self.last_sensors_seq, bid=self.bid)
        if item[:2] == ("msg", "cmd/mode") and item[2]["m"] == "estop":
            record(kind="estop", msg=item[2], state=self.edge.state)

    def step(self):
        result = super().step()
        command = self.edge.manual_cmd
        if self.pending and command and self.t_ms >= command.expires_ms:
            record(kind="ttl", msg=self.pending, robot_ms=self.t_ms, expired_ms=command.expires_ms,
                   target=self.edge._target(self.t_ms))
            self.pending = None
        return result


contract = Contract()
link = open_link(contract)
try:
    run_realtime(ObservedSimulation(load_scenario("default"), link, contract),
                 lambda sim: sim.t_ms >= 240_000)
finally:
    link.stop()
