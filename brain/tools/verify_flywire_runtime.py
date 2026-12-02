"""Run deterministic, awake open-loop checks and benchmark the actual local FlyWire circuit."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from time import perf_counter

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flybot_brain.config import REPO, load_config  # noqa: E402
from flybot_brain.controllers.base import Inputs  # noqa: E402
from flybot_brain.controllers.neural import NeuralController  # noqa: E402


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def trial(cfg, reward):
    c = NeuralController(cfg)
    net = c.net
    initial = net.plastic_weights()
    mor = []
    spk = Counter()
    for i in range(90):
        if i == 65:
            check(np.array_equal(net.p_raw, initial), "spontaneous depression before the teaching pulse")
            c.on_reward(reward, 50 * i)
        d = c.step(Inputs(0.9, 0.8, 100.0, 0.8, 8.0, 50, 50 * i))
        mor.append((d.dec, d.l, d.r))
        spikes = c.spikes()
        check(max(spikes.values()) < 100000, "spike telemetry reached the contract cap")
        spk.update(spikes)
        check(np.isfinite(net.v).all() and np.isfinite(net.p_raw).all(), "nonfinite model state")
    changed = set(np.flatnonzero(net.p_raw < initial))
    target = "dp" if reward > 0 else "dn"
    alternate = "dn" if reward > 0 else "dp"
    check(bool(changed) and changed <= set(net.gates[net.offset[target]]), "teaching hit an unexpected target")
    check(np.all(net.p_raw <= initial), "a depression pulse increased a weight")
    check(spk[target] and not spk[alternate], "incorrect reinforcement input")
    check(spk["kc"] and spk["apl"] and spk["ma"] and spk["mv"], "silent learning group during strong input")
    check(any(d != "explore" and (l or r) for d, l, r in mor), "missing motor response to odour")
    return {"output": mor, "spikes": dict(spk), "changed": sorted(map(int, changed)), "raw": net.p_raw.tolist()}


def benchmark(cfg, ticks):
    t0 = perf_counter()
    c = NeuralController(cfg)
    init_ms = (perf_counter() - t0) * 1000
    # Four consecutive 750 ms blocks: clean, left-dominant, right-dominant and strong bilateral.
    cues = ((0.0, 0.0, 0.2), (0.7, 0.25, 0.4), (0.25, 0.7, 0.6), (0.9, 0.8, 0.8))
    elapsed = []
    for i in range(ticks + 60):
        ol, other, light = cues[(i // 15) % len(cues)]
        if i % 60 == 55:
            c.on_reward(1 if (i // 60) % 2 == 0 else -1, i * 50)
        inp = Inputs(ol, other, 100.0, light, 8.0, 50, i * 50, hun=0.2, fear=0.1)
        start = perf_counter()
        c.step(inp)
        step_ms = (perf_counter() - start) * 1000
        if i >= 60:
            elapsed.append(step_ms)
        check(np.isfinite(c.net.v).all() and np.isfinite(c.net.p_raw).all(), "nonfinite benchmark state")
        if i % 4 == 3:
            counts = c.net.counts
            check(int(counts.max()) < 100000, "telemetry exceeded its group count limit")
            c.spikes()
    array_bytes = sum(value.nbytes for value in vars(c.net).values() if isinstance(value, np.ndarray))
    array_bytes += sum(getattr(p, k).nbytes for p in c.circuit.projections.values()
                       for k in ("pre_idx", "post_idx", "weight", "kind"))
    p50, p95, p99 = map(float, np.percentile(elapsed, [50, 95, 99]))
    print(json.dumps({"ticks": ticks, "init_ms": init_ms, "median_ms": p50, "p95_ms": p95,
                      "p99_ms": p99, "max_ms": max(elapsed), "over_50ms": sum(t >= 50 for t in elapsed),
                      "runtime_neurons": c.net.n, "runtime_connections": c.circuit.n_connections,
                      "plastic_connections": int(c.net.p_raw.size), "persistent_numpy_bytes_approx": array_bytes},
                     indent=2))
    check(p99 < 50, "99th-percentile neural processing exceeded the 20 Hz budget")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticks", type=int, default=600)
    args = parser.parse_args()
    if args.ticks < 60:
        parser.error("measure at least one 60-tick cycle")
    cfg = load_config(REPO / "brain/config/flywire.yaml")
    for reward in (1, -1):
        result = trial(cfg, reward)
        check(result == trial(cfg, reward), "fixed-seed open-loop replay differed")
        print(f"Pulse {reward:+d}: {len(result['changed'])} depressed edges, exact replay, spikes {result['spikes']}")
    benchmark(cfg, args.ticks)


if __name__ == "__main__":
    main()
