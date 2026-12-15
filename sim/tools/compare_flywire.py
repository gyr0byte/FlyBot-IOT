"""Gated, resumable Phase 5.13C evaluation over the existing awake MQTT runners."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
from importlib.metadata import version
import json
import logging
import os
from pathlib import Path
import platform
import subprocess
import sys
from threading import Event
import time

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / part) for part in ("sim", "brain", "contract")]

import yaml

from flybot_brain.config import MqttSettings as BrainSettings, load_config
from flybot_brain.core import Brain
from flybot_brain.link import BrainLink
from flybot_contract import Contract
from flybot_sim.batch import run_experiment, run_trials
from flybot_sim.comparison import analyze, ANALYSIS
from flybot_sim.config import MqttSettings, load_scenario
from flybot_sim.edge import MODE_AUTO, SLEEP
from flybot_sim.learning import animal_scenario, summarize_phase
from flybot_sim.link import Link, SUBSCRIPTIONS
from flybot_sim.runner import BATCH_WAIT_MS
from flybot_sim.sim import Simulation

SCENARIOS = ("default", "obstacles", "two_sources")
CONTROLLERS = ("baseline", "designed", "hybrid")
CONDITIONS = ("punish_lit", "reward_lit", "control")
ARMS = tuple((ctl, cond) for cond in CONDITIONS for ctl in CONTROLLERS[1:])
CONFIGS = {"baseline": "brain.yaml", "designed": "brain.yaml", "hybrid": "flywire.yaml"}
NAMES = {"designed": "designed", "hybrid": "flywire-783-hybrid-v1"}
MAX_ATTEMPTS = 2


def schedule(smoke=False):
    units = []
    for s, scenario in enumerate(SCENARIOS):
        for block in range(1 if smoke else 3):
            for i in range(1 if smoke else 50):
                offset = (s + block + i) % len(CONTROLLERS)
                for ctl in (CONTROLLERS[offset:] + CONTROLLERS[:offset]):
                    units.append(dict(id=f"nav-{scenario}-{block}-{i:02}-{ctl}", kind="nav",
                                      scenario=scenario, block=block, index=i, controller=ctl,
                                      brain_seed=500000 + 1000*s + 50*block + i,
                                      seeds=[10000 + 1000*s + 100*block + i]))
                    if smoke:
                        break
    for k in range(1 if smoke else 30):
        offset = (k // 2 + 3*(k % 2)) % len(ARMS)
        arms = ARMS[:2] + (ARMS[3], ARMS[4]) if smoke else ARMS[offset:] + ARMS[:offset]
        for ctl, cond in arms:
            units.append(dict(id=f"learn-{k:02}-{ctl}-{cond}", kind="learn", scenario="learning",
                              index=k, controller=ctl, condition=cond, mirrored=bool(k % 2),
                              brain_seed=600000+k,
                              seeds=[200000+1000*k+j for j in range(1, 4 if smoke else 32)]))
    return units


def effective(controller, kind, seed):
    cfg = load_config(REPO / "brain/config" / CONFIGS[controller])
    cfg.controller = "baseline" if controller == "baseline" else "neural"
    cfg.seed = seed
    cfg.sleep.auto = cfg.experiment.reset_on_reboot = cfg.logger.enabled = False
    cfg.persistence.load_on_start = cfg.persistence.save_on_exit = False
    if kind == "learn":
        cfg.states.hunger_start = cfg.states.hunger_rise_s = 0
    return cfg


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest(smoke):
    units = schedule(smoke)
    configs = {f"{kind}/{ctl}": asdict(effective(ctl, kind, 0))
               for kind, ctl in sorted({(u["kind"], u["controller"]) for u in units})}
    circuits = {}
    for ctl in CONTROLLERS[1:]:
        folder = effective(ctl, "nav", 0).neural.circuit_path()
        info = yaml.safe_load((folder / "manifest.yaml").read_text(encoding="utf-8"))
        if info["name"] != NAMES[ctl]:
            raise ValueError(f"unexpected {ctl} circuit identity")
        files = {p.name: digest(p) for p in sorted(folder.iterdir()) if p.is_file()}
        circuits[ctl] = dict(name=info["name"], source=info.get("source"), files_sha256=files)
    anatomical = digest(REPO / "data/flywire/derived-783/manifest.json")
    if circuits["hybrid"]["source"]["anatomical_export_sha256"] != anatomical:
        raise ValueError("FlyWire runtime and anatomical export fingerprints differ")
    analysis_path = REPO / "sim/flybot_sim/comparison.py"
    return dict(schema=1, runner_sha256=digest(Path(__file__)), analysis_sha256=digest(analysis_path),
                source_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip(),
                mode="commissioning" if smoke else "formal",
                python=platform.python_version(), platform=platform.platform(),
                packages={p: version(p) for p in ("numpy", "paho-mqtt", "PyYAML", "jsonschema")},
                controller_configs_seed_overridden_per_unit=configs, circuits=circuits,
                scenario_sha256={s: digest(REPO / "sim/scenarios" / f"{s}.yaml")
                                 for s in (*SCENARIOS, "learning")},
                flywire_export_sha256=anatomical, units_in_execution_order=units, wait_ms=BATCH_WAIT_MS,
                attempts_per_unit=MAX_ATTEMPTS, counts=dict(units=len(units), trials=sum(len(u["seeds"]) for u in units)),
                commissioning_duration_s=6 if smoke else None, analysis=ANALYSIS)


def save(path, data):
    temp = path.with_suffix(f".{os.getpid()}.tmp")
    temp.write_text(json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(temp, path)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def attempts(root, unit):
    folder = root / "units" / unit["id"]
    records = []
    for i in range(1, MAX_ATTEMPTS + 1):
        path = folder / f"attempt-{i:02}"
        if not path.exists():
            break
        done = path / "result.json"
        result = read(done) if done.exists() else {"status": "invalid", "reason": "incomplete attempt"}
        if result["status"] == "complete":
            for name, expected in result["files_sha256"].items():
                if not (path / name).is_file() or digest(path / name) != expected:
                    result = {"status": "invalid", "reason": f"missing or modified {name}"}
                    break
        records.append(result)
        if result["status"] == "complete":
            break
    return folder, records


class InvalidTrial(RuntimeError):
    pass


class AuditedSimulation(Simulation):
    unmatched = stale_motor = unexpected_edge_states = 0

    def handle(self, item):
        motor = item[:2] == ("msg", "cmd/motor")
        if motor:
            reply = item[2]["rs"]
            self.unmatched += reply != self.last_sensors_seq
            unsent = item[2]["bid"] != self.bid or reply not in self.sent_sensors
            dropped_before = self.edge.streams.dropped
        super().handle(item)
        if motor:
            self.stale_motor += unsent or self.edge.streams.dropped > dropped_before
        self.unexpected_edge_states += self.edge.mode != MODE_AUTO or self.edge.state == SLEEP


def invalid_reasons(diagnostics):
    counts = ("timeouts", "free_run_entries", "unmatched", "stale_motor", "messages_lost",
              "brain_gaps", "brain_dropped", "disconnects", "invalid_packets", "reinforcement_mismatch",
              "unexpected_edge_states")
    reasons = [key for key in counts if diagnostics[key]]
    if not diagnostics["waits"] or diagnostics["waits"] != diagnostics["matched"] or not diagnostics["correlated"]:
        reasons.append("incomplete correlation")
    if not diagnostics["worker_alive"]:
        reasons.append("brain worker stopped")
    if not diagnostics["awake"]:
        reasons.append("unexpected sleep")
    return reasons


def boot_link(link, expected_acks):
    ready = Event()
    original = link.client.on_disconnect
    disconnects = []
    acknowledgements = []

    def disconnected(*args):
        disconnects.append(1)
        original(*args)

    def subscribed(client, userdata, mid, reasons, properties):
        if reasons and all(not reason.is_failure for reason in reasons):
            acknowledgements.append(mid)
            if len(acknowledgements) == expected_acks:
                ready.set()

    link.client.on_subscribe = subscribed
    link.client.on_disconnect = disconnected
    if not link.start() or not ready.wait(5):
        raise InvalidTrial("MQTT connection or subscription startup failed")
    return disconnects


def plastic_edges(ctrl):
    net = ctrl.net
    gates = {}
    labels = {net.offset[row.modulator_group]+row.modulator_index:
              row.compartment or row.modulator_group for row in ctrl.circuit.modulation}
    for mod, edges in sorted(net.gates.items()):
        for edge in edges:
            gates.setdefault(int(edge), []).append(int(mod))
    return [dict(pre=int(pre), post=int(post), projection=net.projection_names[proj],
                 modulators=gates.get(i, []),
                 compartments=sorted({labels[m] for m in gates.get(i, [])}))
            for i, (pre, post, proj) in enumerate(zip(net.p_pre, net.p_post, net.p_proj))]


def execute(unit, folder, smoke, brain_settings, sim_settings):
    start = time.perf_counter()
    sc = load_scenario(unit["scenario"])
    if smoke:
        sc.duration_s = 6
    cfg = effective(unit["controller"], unit["kind"], unit["brain_seed"])
    brain = Brain(cfg, Contract(), None)
    circuit = getattr(getattr(brain.ctrl, "circuit", None), "name", None)
    if brain.ctrl.name != cfg.controller or circuit != NAMES.get(unit["controller"]):
        raise InvalidTrial("unexpected effective controller or circuit")
    worker = BrainLink(brain_settings, brain.contract, brain)
    last_disconnects = []
    before = dict(brain.counters)
    summaries, weights = {}, {}

    def robot(contract):
        nonlocal last_disconnects
        link = Link(sim_settings, contract, strict=True)
        try:
            last_disconnects = boot_link(link, len(SUBSCRIPTIONS))
        except BaseException:
            link.stop()
            raise
        return link

    def audit(sim, stats):
        received = brain.counters["rewards"]-before["rewards"]
        data = dict(vars(stats), unmatched=sim.unmatched, stale_motor=sim.stale_motor,
                    unexpected_edge_states=sim.unexpected_edge_states,
                    messages_lost=sim.lost_messages(), brain_gaps=brain.counters["gaps"]-before["gaps"],
                    brain_dropped=brain.counters["dropped"]-before["dropped"],
                    disconnects=len(disconnects)+len(last_disconnects),
                    invalid_packets=worker.invalid_in+sim.link.invalid_in+sim.link.invalid_out,
                    correlated=brain.last_rs == sim.last_sensors_seq and brain.clock.last_bid == sim.bid,
                    worker_alive=worker.worker.is_alive(), awake=not brain.asleep,
                    brain_reinforcement_count=received, reinforcement_mismatch=received != int(bool(sim.m.reward_sent)),
                    robot_uptime_s=sim.t_ms/1000, boot_id=sim.bid)
        reasons = invalid_reasons(data)
        with (folder / "reliability.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(dict(data, reasons=reasons, partial_metrics=sim.results())) + "\n")
        if reasons:
            raise InvalidTrial(", ".join(reasons))
        before.update(brain.counters)

    def phase_end(phase, rows):
        summary = summarize_phase(rows)
        summaries[phase] = dict(asdict(summary), pi=summary.pi)
        weights[phase] = brain.ctrl.net.p_raw.tolist()
        save(folder / "weights.json", weights)

    out = folder / "trials.csv"
    try:
        disconnects = boot_link(worker, 1)
        options = dict(simulation_factory=AuditedSimulation, audit=audit)
        if unit["kind"] == "nav":
            sc.seed = unit["seeds"][0]
            rows = run_trials(sc, 1, unit["controller"], False, out, robot, start_offset=unit["index"], **options)
        else:
            sc.seed = 200000
            sc, _ = animal_scenario(sc, unit["condition"], unit["index"])
            if smoke:
                for phase in sc.experiment.phases:
                    phase.trials = 1
            weights.update(edges=plastic_edges(brain.ctrl), initial=brain.ctrl.net.p_raw.tolist())
            save(folder / "weights.json", weights)
            rows = run_experiment(sc, unit["controller"], out, robot, phase_end, **options)
        if [r["seed"] for r in rows] != unit["seeds"]:
            raise InvalidTrial("trial seeds or output count differ from manifest")
    finally:
        worker.stop()
    if len(disconnects) > 1:
        raise InvalidTrial("brain MQTT disconnected")
    files = {p.name: digest(p) for p in folder.iterdir() if p.suffix in (".csv", ".jsonl", ".json")}
    changes = {}
    for i, edge in enumerate(weights.get("edges", [])):
        for compartment in edge["compartments"]:
            item = changes.setdefault(compartment, dict(edges=0, trained_changed=0, train_delta_sum=0.0,
                                                       retained_changed=0, post_delta_sum=0.0))
            item["edges"] += 1
            for phase, count in (("train", "trained_changed"), ("post", "retained_changed")):
                delta = weights[phase][i]-weights["pre"][i]
                item[count] += abs(delta) > 1e-12
                item[f"{phase}_delta_sum"] += delta
    return dict(status="complete", circuit=circuit, effective_controller=brain.ctrl.name,
                files_sha256=files, wall_s=time.perf_counter()-start, compartment_weights=changes,
                navigation=rows[0] if unit["kind"] == "nav" else None, phases=summaries)


def run(root, plan):
    brain_settings, sim_settings = BrainSettings.from_env(), MqttSettings.from_env()
    if any(s.host != "127.0.0.1" or s.robot_id != "01" for s in (brain_settings, sim_settings)):
        raise ValueError("use MQTT_HOST=127.0.0.1 and the isolated local robot ID 01")
    if brain_settings.port != sim_settings.port:
        raise ValueError("brain and simulator need the same broker port")
    exhausted = 0
    for unit in plan["units_in_execution_order"]:
        folder, records = attempts(root, unit)
        while len(records) < MAX_ATTEMPTS and not any(r["status"] == "complete" for r in records):
            target = folder / f"attempt-{len(records)+1:02}"
            target.mkdir(parents=True)
            try:
                result = execute(unit, target, plan["mode"] == "commissioning", brain_settings, sim_settings)
            except InvalidTrial as error:
                result = dict(status="invalid", reason=str(error))
            except Exception as error:
                result = dict(status="invalid", reason=f"execution error: {type(error).__name__}")
                save(target / "result.json", result)
                raise
            save(target / "result.json", result)
            records.append(result)
            print(unit["id"], target.name, result["status"], result.get("reason", ""), flush=True)
        exhausted += records[-1]["status"] != "complete"
    return int(bool(exhausted))


def lock_broker(lock):
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "smoke", "run", "analyze"))
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--approved", action="store_true", help="use only after protocol approval")
    args = parser.parse_args()
    root = args.out.resolve()
    if not root.is_relative_to((REPO / ".local/experiments").resolve()):
        parser.error("--out must be inside the ignored .local/experiments directory")
    if args.action == "run" and not args.approved:
        parser.error("formal execution requires approval and --approved")
    logging.basicConfig(level=logging.WARNING)
    record = root / "manifest.json"
    if args.action == "analyze":
        plan = read(record)
        if (plan["mode"] != "formal" or plan["analysis"] != ANALYSIS
                or plan["analysis_sha256"] != digest(REPO / "sim/flybot_sim/comparison.py")):
            parser.error("formal analysis requires a matching formal manifest")
        results = [(u, attempts(root, u)[1]) for u in plan["units_in_execution_order"]]
        if any(len(rs) < MAX_ATTEMPTS and not any(r["status"] == "complete" for r in rs) for _, rs in results):
            parser.error("finish the planned schedule before analysis")
        save(root / "analysis.json", analyze(results))
        return 0
    if args.action in ("plan", "run"):
        if subprocess.check_output(["git", "status", "--porcelain"], cwd=REPO, text=True).strip():
            parser.error("formal manifests and runs require a clean checkout")
    plan = manifest(args.action == "smoke")
    root.mkdir(parents=True, exist_ok=True)
    if record.exists() and read(record) != plan:
        parser.error("manifest differs; select a fresh output directory")
    if not record.exists():
        save(record, plan)
    if args.action == "plan":
        return 0
    with (REPO / ".local/experiments/.flywire-broker.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            lock_broker(lock)
        except OSError:
            parser.error("another FlyWire comparison is using the local broker")
        return run(root, plan)


if __name__ == "__main__":
    raise SystemExit(main())
