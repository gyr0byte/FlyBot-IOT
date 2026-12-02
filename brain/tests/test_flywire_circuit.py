"""Small synthetic structural input with FlyWire taxonomy and no redistributed anatomy."""

import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml

from flybot_brain.config import FLYWIRE_RUNTIME, load_config
from flybot_brain.controllers import neural
from flybot_brain.core import Brain
from flybot_brain.network import CircuitError, load_circuit
from flybot_contract import Contract, Outbox

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "brain" / "tools"))
import make_flywire_circuit as tool  # noqa: E402


@pytest.fixture
def evidence():
    signature = [
        ("PN", 0, "PN-a", "acetylcholine", ""), ("PN", 1, "PN-b", "acetylcholine", ""),
        ("KC", 0, "KCg-a", "acetylcholine; sNPF", "KCg"),
        ("KC", 1, "KCapbp-ap2", "acetylcholine", ""), ("KC", 2, "KCab", "acetylcholine", "KCab"),
        ("APL", 0, "APL", "gaba", ""), ("MBON", 0, "MBON11", "gaba", ""),
        ("MBON", 1, "MBON03", "glutamate", ""), ("MBON", 2, "MBON-other", "", ""),
        ("DAN", 0, "PPL101", "dopamine", ""), ("DAN", 1, "PAM05", "dopamine; nitric oxide", ""),
        ("DAN", 2, "PAM05", "dopamine", ""), ("DAN", 3, "PAM-other", "dopamine", ""),
        ("KC", 3, "KCab-second", "acetylcholine", "KCab"),
    ]
    # IDs above the exact integer range of a JSON double must remain strings in the runtime.
    roots = list(range(2**53 + 10, 2**53 + 10 + len(signature)))
    neurons = {root: {"population": pop, "index": i, "cell_type": name, "known_nt": nt,
                     "cell_sub_class": sub, "top_nt": "dopamine" if pop == "KC" else nt}
               for root, (pop, i, name, nt, sub) in zip(roots, signature)}
    rows = [(0, 2, 10, "acetylcholine"), (1, 2, 5, "acetylcholine"), (2, 6, 8, "acetylcholine"),
            (3, 7, 8, "acetylcholine"), (4, 6, 12, "acetylcholine"), (2, 7, 5, "acetylcholine"),
            (5, 2, 8, "gaba"), (5, 3, 5, ""), (7, 6, 9, "glutamate"), (0, 10, 8, "acetylcholine"),
            (9, 6, 22, "dopamine"), (10, 7, 13, "dopamine"), (11, 7, 12, "dopamine"), (12, 7, 95, "dopamine")]
    edges = {(roots[a], roots[b]): {"syn_count": n, "consistent_row_top": nt,
                                    "prediction_status": "consistent" if nt else "partial"}
             for a, b, n, nt in rows}
    return roots, neurons, edges


@pytest.fixture
def generated(tmp_path, monkeypatch, evidence):
    roots, neurons, edges = evidence
    source = tmp_path / "structural"
    source.mkdir()
    (source / "manifest.json").write_text("{}", encoding="utf-8")
    m = {"source": {"materialization": 783}, "licensing": {"handling": "local only"}, "attribution": {}}
    monkeypatch.setattr(tool, "load_evidence", lambda _: (m, neurons, edges))
    out = tmp_path / "runtime"
    tool.convert(source, out)
    return source, out, roots, m


def test_conversion_preserves_provenance_ratios_and_exact_bindings(generated, evidence, monkeypatch):
    source, out, roots, m = generated
    _, neurons, edges = evidence
    c = load_circuit(out)
    assert c.outputs == {"steer_left": ["pl"], "steer_right": ["pr"], "approach": ["ma"], "avoid": ["mv"]}
    assert all(c.groups[o].side == "R" for o in ("pn", "kc"))
    assert c.groups["pn"].spk_key is None
    assert {n["external_id"] for n in c.neurons} == {str(r) for r in (*roots[:11], roots[13])}
    assert {p.name for p in c.projections.values() if p.plastic} == {"kc_ma_exc_plastic", "kc_mv_exc_plastic"}
    for g, i in (("ma", 0), ("mv", 1)):
        assert c.projections[f"kc_{g}_exc_plastic"].pre_idx.tolist() == [i]
        assert c.projections[f"kc_{g}_exc"].pre_idx.tolist() == [2 if g == "ma" else 0]
        assert c.projections[f"kc_{g}_exc_plastic"].plasticity.eligibility == "saturate"
    pn = c.projections["pn_kc_exc"]
    np.testing.assert_allclose(pn.weight[0] / pn.weight[1], math.log1p(10) / math.log1p(5), rtol=1e-5)
    assert np.isclose(pn.weight.sum() * pn.scale, 2.4)
    assert c.projections["apl_kc_inh"].kind.tolist() == [-1]
    assert all(p.pre not in ("dp", "dn", "mv") for p in c.projections.values())
    bindings = c.manifest["source"]["teaching_bindings"]
    assert [(b["input_group"], b["modulator_root"], b["target_group"]) for b in bindings] == [
        ("pun", str(roots[9]), "ma"), ("rwd", str(roots[10]), "mv")]
    audit = {(int(r["pre_root_id"]), int(r["post_root_id"])): r for r in tool.read_csv(out / "anatomical_pairs.csv")}
    assert set(audit) == set(edges)
    assert audit[roots[5], roots[3]]["disposition"] == "nonconcordant_pair_prediction"
    assert audit[roots[7], roots[6]]["disposition"] == "unresolved_presynaptic_identity"
    assert audit[roots[9], roots[6]]["disposition"] == "DAN_contacts_evidence_only"
    assert audit[roots[3], roots[7]]["syn_count"] == "8"
    monkeypatch.setattr(tool, "load_evidence", lambda _: (m, dict(reversed(list(neurons.items()))),
                                                         dict(reversed(list(edges.items())))))
    again = out.with_name("again")
    tool.convert(source, again)
    assert all(f.read_bytes() == (again / f.name).read_bytes() for f in out.iterdir())


def config_for(out):
    cfg = load_config(REPO / "brain/config/flywire.yaml")
    cfg.neural.circuit = str(out)
    return cfg


def test_runtime_bindings_lesions_state_mqtt_and_snapshot_policy(generated):
    _, out, _, _ = generated
    cfg = config_for(out)
    contract = Contract()
    brain = Brain(cfg, contract)
    ctrl = brain.ctrl
    weights = ctrl.weights_summary()
    assert weights["n"] == len(weights["ap"]) == len(weights["av"]) == 4
    assert ctrl.net.lesion_targets() == {"mb", "rcpt", "apl", "ln"}
    assert ctrl.lesion("learn", True) and not ctrl.net.learning
    assert ctrl.lesion("learn", False) and ctrl.net.learning
    ctrl.net.set_states(hunger=1, fear=1)
    assert ctrl.net.bias[ctrl.net.offset["ma"]] == ctrl.net.bias[ctrl.net.offset["mv"]] == 0.6
    box = Outbox(contract)
    messages = {}
    for up in (0, 50, 100, 150, 200):
        sensor = box.build("sensors", up, bid=1, ol=0.7, **{"or": 0.2}, d=100, lt=0.6, bat=8)
        for name, payload in brain.handle("sensors", sensor):
            contract.validate(name, payload)
            if name == "cmd/motor":
                assert payload["rs"] == sensor["seq"]
            messages[name] = payload
    assert {"brain/state", "brain/weights", "cmd/motor"} <= messages.keys()
    ctrl.net.set_plastic_weights(ctrl.net.p_raw * 0.8)
    original = brain.snapshot()
    fresh = Brain(cfg, contract)
    fresh.restore(original)
    np.testing.assert_allclose(fresh.ctrl.net.p_raw, ctrl.net.p_raw, atol=1e-6)
    manifest = out / "manifest.yaml"
    policy = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    policy["source"]["policy"] = "different-policy-same-name-and-size"
    manifest.write_text(yaml.safe_dump(policy), encoding="utf-8")
    other = Brain(cfg, contract)
    with pytest.raises(ValueError, match="fingerprint"):
        other.restore(original)
    np.testing.assert_array_equal(other.ctrl.net.p_raw, other.ctrl.net.p_raw0)


@pytest.mark.parametrize("invalid", [False, True])
def test_explicit_opt_in_requires_valid_local_files(tmp_path, monkeypatch, invalid):
    monkeypatch.setattr(neural, "REPO", tmp_path)
    path = tmp_path / FLYWIRE_RUNTIME
    if invalid:
        path.mkdir(parents=True)
        (path / "manifest.yaml").write_text("broken: [", encoding="utf-8")
    with pytest.raises(CircuitError, match="make_flywire_circuit.py"):
        neural.NeuralController(config_for(path))
    default = load_config()
    assert default.controller == "baseline" and default.neural.circuit == "brain/circuits/designed"


def test_rejects_corrupt_structural_export(tmp_path):
    m = {"format": "flywire-structural-v1", "selection": {"annotation_side": "right", "minimum_synapses_per_pair": 5},
         "source": {"materialization": 783, "annotation_commit": "a83b2776d60d5764cef36b927f5f9679c16c47a2"},
         "outputs": {"neurons.csv": {"bytes": 0, "sha256": "0" * 64}}}
    (tmp_path / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    (tmp_path / "neurons.csv").touch()
    with pytest.raises(ValueError, match="differs from the structural manifest"):
        tool.load_evidence(tmp_path)
