from collections import Counter
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from flybot_contract import Contract
from flybot_sim.comparison import analyze
from flybot_sim.config import load_scenario
from flybot_sim.learning import animal_scenario


def load_tool(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parents[1] / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


compare = load_tool("compare_flywire")


def test_trial_identities_and_balancing():
    units = compare.schedule()
    nav = [u for u in units if u["kind"] == "nav"]
    agents = units[len(nav):]
    assert units == compare.schedule()
    assert len(nav) == 1350 and len(agents) == 180
    assert len({u["id"] for u in units}) == len(units)
    assert Counter(Counter(u["seeds"][0] for u in nav).values()) == {3: 450}
    assert Counter(Counter(seed for u in agents for seed in u["seeds"]).values()) == {6: 930}
    assert len({u["brain_seed"] for u in nav}) == 450
    for i in range(6):
        assert set(Counter((u["controller"], u["condition"]) for u in agents[i::6]).values()) == {5}
        for mirrored in (False, True):
            assert set(Counter((u["controller"], u["condition"])
                               for u in agents[i::6] if u["mirrored"] == mirrored).values()) == {2, 3}
    for cond in compare.CONDITIONS:
        base = load_scenario("learning")
        base.seed = 200000
        mirrored, side = animal_scenario(base, cond, 29)
        assert side and mirrored.seed + 31 == 229031
        assert mirrored.sources[0].x > mirrored.sources[1].x


def test_effective_controller_and_fresh_agent():
    baseline_cfg = compare.effective("baseline", "nav", 999)
    assert compare.Brain(baseline_cfg, Contract(), None).ctrl.name == "baseline"
    cfg = compare.effective("designed", "learn", 600000)
    first, second = (compare.Brain(cfg, Contract(), None) for _ in range(2))
    assert first.ctrl.circuit.name == first.ctrl.circuit.manifest["name"] == "designed"
    assert first.ctrl.seed == 600000
    assert not (cfg.sleep.auto or cfg.experiment.reset_on_reboot or cfg.persistence.load_on_start)
    array = first.ctrl.net.p_raw
    np.testing.assert_array_equal(array, second.ctrl.net.p_raw)
    array[0] = -1
    assert second.ctrl.net.p_raw[0] >= 0
    assert compare.effective("hybrid", "learn", 600000).neural.circuit == "data/flywire/runtime-783"


def test_legacy_config_gets_into_child_command(tmp_path, monkeypatch):
    monkeypatch.chdir(compare.REPO)
    legacy = load_tool("learning_experiment")
    cfg = legacy.experiment_brain_config(tmp_path, "data/flywire/runtime-783")
    custom = compare.REPO / "brain/config/flywire.yaml"
    monitor = SimpleNamespace(online_at=float("inf"))
    child = SimpleNamespace()
    commands = []
    monkeypatch.setattr(legacy.subprocess, "Popen", lambda cmd, **kw: commands.append(cmd) or child)
    for path in (cfg, custom):
        proc = legacy.start_brain(9, tmp_path / "brain.log", monitor, str(path))
        proc._flybot_log.close()
        assert commands[-1][-2:] == ["--config", str(path.resolve())]
        assert commands[-1][commands[-1].index("--seed")+1] == "9"
    assert compare.load_config(cfg).neural.circuit_path() == compare.load_config(custom).neural.circuit_path()


def test_infrastructure_detection():
    data = dict.fromkeys(("timeouts", "free_run_entries", "unmatched", "stale_motor", "messages_lost",
                          "brain_gaps", "brain_dropped", "disconnects", "invalid_packets",
                          "reinforcement_mismatch", "unexpected_edge_states"), 0)
    data.update(waits=17, matched=17, correlated=True, worker_alive=True, awake=True)
    assert compare.invalid_reasons(data) == []
    data.update(timeouts=1, unmatched=2, matched=16, worker_alive=False, reinforcement_mismatch=True)
    assert compare.invalid_reasons(data) == ["timeouts", "unmatched", "reinforcement_mismatch",
                                             "incomplete correlation", "brain worker stopped"]


def test_audit_catches_old_and_duplicate_motor_sequences():
    sim = compare.AuditedSimulation(load_scenario("default"), SimpleNamespace(bid=42), Contract(), lockstep=True)
    sim.edge.connected = True
    sim.t_ms = 100
    sim.recent_sensors.update({10: 50, 11: 75})
    sim.last_sensors_seq = 10
    sim.sent_sensors[10] = (0, 0.0)
    motor = dict(bid=sim.bid, rs=10, seq=1, up=100, l=0.0, r=0.0, ttl=300)
    sim.handle(("msg", "cmd/motor", motor, False))
    assert sim.stale_motor == sim.unmatched == 0
    sim.last_sensors_seq = 11
    sim.sent_sensors[11] = (0, 0.0)
    sim.handle(("msg", "cmd/motor", dict(motor, rs=11), False))
    assert sim.stale_motor == 1 and sim.unmatched == 0
    sim.handle(("msg", "cmd/motor", motor, False))
    assert sim.stale_motor == 2 and sim.unmatched == 1


def test_resume_retains_invalid_and_skips_only_complete(tmp_path, monkeypatch):
    unit = compare.schedule(True)[0]
    plan = dict(mode="commissioning", units_in_execution_order=[unit])
    folder = tmp_path / "units" / unit["id"]
    partial = folder / "attempt-01"
    partial.mkdir(parents=True)
    (partial / "trials.csv").write_text("partial")
    calls = []

    def execute(u, destination, *args):
        calls.append(u["seeds"])
        csv = destination / "trials.csv"
        csv.write_text("full")
        return dict(status="complete", files_sha256={csv.name: compare.digest(csv)})

    monkeypatch.setattr(compare, "execute", execute)
    settings = SimpleNamespace(host="127.0.0.1", robot_id="01", port=1883)
    for cls in (compare.BrainSettings, compare.MqttSettings):
        monkeypatch.setattr(cls, "from_env", lambda: settings)
    assert compare.run(tmp_path, plan) == compare.run(tmp_path, plan) == 0
    assert calls == [unit["seeds"]]
    assert (partial / "trials.csv").read_text() == "partial"
    (folder / "attempt-02" / "trials.csv").write_text("corrupted")
    assert compare.run(tmp_path, plan) == 1
    assert compare.attempts(tmp_path, unit)[1][-1]["reason"] == "missing or modified trials.csv"


def test_stats_use_one_matched_contrast_per_agent_and_retain_non_arrivals():
    records = []
    for unit in (u for u in compare.schedule() if u["kind"] == "learn" and u["index"] < 2):
        punitive = unit["controller"] == "hybrid" and unit["condition"] == "punish_lit"
        pre = dict(n=8, pi=1, lit=8, dark=0, timeout=0, rewards=0)
        post = dict(n=8, pi=-1, lit=0, dark=8, timeout=0, rewards=0) if punitive else pre
        if punitive and unit["index"] == 1:
            post = dict(n=8, pi=None, lit=0, dark=0, timeout=8, rewards=0)
        records.append((unit, [dict(status="complete", phases=dict(pre=pre, train=pre, post=post))]))
    result = analyze(records)
    primary = result["primary"]["punish_lit/hybrid-designed/pi"]
    assert (primary["planned"], primary["n"], primary["estimate"]) == (30, 1, -2)
    approach = result["secondary_exploratory"]["punish_lit/hybrid-designed/approach"]
    assert (approach["n"], approach["estimate"]) == (2, -0.5)
