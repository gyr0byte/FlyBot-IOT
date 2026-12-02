"""Convert the local FlyWire 783 evidence export to an opt-in format-v1 circuit."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import yaml

from make_designed_circuit import LIF_KC, LIF_PN, LIGHT_KC_FRACTION, LIGHT_PER_KC, PLASTICITY
from flybot_brain.config import FLYWIRE_RUNTIME, REPO
from flybot_brain.network import write_circuit


SOURCE = REPO / "data/flywire/derived-783"
DESIGNED = REPO / "brain/circuits/designed"
SEED = 1
POLICY = "flywire-783-hybrid-v1"
COUNTS = {"PN": 139, "KC": 2597, "APL": 1, "MBON": 48, "DAN": 165}
FIXED_GROUPS = {"rl", "rr", "pl", "pr", "ln_l", "ln_r", "lgt", "rwd", "pun"}
# Output group, modulator group, exact MBON type, DAN type, compartment, engineered input.
TEACHING = (
    ("ma", "dn", "MBON11", "PPL101", "gamma1_pedc", "pun"),
    ("mv", "dp", "MBON03", "PAM05", "beta_prime_2p", "rwd"),
)
BUDGET = {("PN", "KC", "exc"): 2.4, ("APL", "KC", "inh"): 2.0,
          ("KC", "APL", "exc"): 18.0, ("KC", "MBON", "exc"): 12.0}
SOURCE_FILES = ("neurons.csv", "connections.csv", "neuropil_rows.csv")
REFERENCES = {
    "Aso anatomy": "https://doi.org/10.7554/eLife.04577",
    "Aso valence": "https://doi.org/10.7554/eLife.04580",
    "Li cell-type mapping": "https://doi.org/10.7554/eLife.62576",
    "Hige punishment": "https://pmc.ncbi.nlm.nih.gov/articles/PMC4674068/",
    "Owald MBON03 plasticity": "https://pmc.ncbi.nlm.nih.gov/articles/PMC4416108/",
    "Barnstedt KC identity": "https://doi.org/10.1016/j.neuron.2016.02.015",
    "Liu and Davis APL identity": "https://doi.org/10.1038/nn.2235",
    "Eckstein transmitter prediction": "https://doi.org/10.1016/j.cell.2024.03.016",
    "Shiu normalized-model precedent": "https://doi.org/10.1038/s41586-024-07763-9",
}


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_evidence(path):
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    if (manifest["format"] != "flywire-structural-v1" or manifest["source"]["materialization"] != 783
            or manifest["source"]["annotation_commit"] != "a83b2776d60d5764cef36b927f5f9679c16c47a2"
            or manifest["selection"]["annotation_side"] != "right"
            or manifest["selection"]["minimum_synapses_per_pair"] != 5):
        raise ValueError("expected the validated right-side Phase 5.13A export of FlyWire 783 at threshold 5")
    for name in SOURCE_FILES:
        file = path / name
        expected = manifest["outputs"][name]
        if file.stat().st_size != expected["bytes"] or sha256(file) != expected["sha256"]:
            raise ValueError(f"{name} differs from the structural manifest")

    neurons = {}
    counts = Counter()
    indexes = defaultdict(set)
    for row in read_csv(path / "neurons.csv"):
        root, population, index = int(row["root_id"]), row["population"], int(row["index"])
        if root <= 0 or root in neurons or row["side"] != "right" or index in indexes[population]:
            raise ValueError("invalid or duplicate neuron ID, side or population index")
        neurons[root] = {**row, "index": index}
        indexes[population].add(index)
        counts[population] += 1
    if counts != COUNTS or any(indexes[g] != set(range(n)) for g, n in COUNTS.items()):
        raise ValueError("unexpected Phase 5.13A population counts or indices")

    pairs = {}
    for row in read_csv(path / "connections.csv"):
        pre, post = int(row["pre_root_id"]), int(row["post_root_id"])
        count = int(row["syn_count"])
        if (pre, post) in pairs or count < 5 or row["functional_sign"] != "unresolved":
            raise ValueError("invalid or duplicate structural connection")
        for end, root in (("pre", pre), ("post", post)):
            if root not in neurons or (row[f"{end}_population"], int(row[f"{end}_index"])) != (
                neurons[root]["population"], neurons[root]["index"]
            ):
                raise ValueError("structural connection endpoint differs from neurons.csv")
        pairs[pre, post] = {**row, "syn_count": count}
    if len(pairs) != 25159 or sum(row["syn_count"] for row in pairs.values()) != 321240:
        raise ValueError("unexpected Phase 5.13A anatomical pair or synapse totals")
    return manifest, neurons, pairs


def transmitters(cell):
    return {label for part in re.split(r"[,;]", cell["known_nt"])
            if (label := part.strip()) and not label.endswith("-negative")}


def identity(cell):
    curated = transmitters(cell)
    if cell["population"] == "KC" and "acetylcholine" in curated:
        return "acetylcholine"  # KC peptide co-expression and the EM dopamine label do not change this role.
    if curated in ({"acetylcholine"}, {"gaba"}):
        return next(iter(curated))
    return None


def matches(edge, label):
    return edge["prediction_status"] == "consistent" and edge["consistent_row_top"] == label


def teaching_cells(neurons, pairs):
    """Rank evidence-supported contacts within each named subtype. The rank selects one representative."""
    result = []
    for target_group, dan_group, mbon_type, dan_type, compartment, cue in TEACHING:
        targets = [root for root, cell in neurons.items()
                   if cell["population"] == "MBON" and cell["cell_type"] == mbon_type]
        if len(targets) != 1:
            raise ValueError(f"expected one {mbon_type} in the right-side anatomy")
        target = targets[0]
        candidates = [(edge["syn_count"], -pre) for (pre, post), edge in pairs.items()
                      if post == target and neurons[pre]["population"] == "DAN"
                      and neurons[pre]["cell_type"] == dan_type and "dopamine" in transmitters(neurons[pre])
                      and matches(edge, "dopamine")]
        if not candidates:
            raise ValueError(f"no concordant {dan_type} → {mbon_type} anatomical contact")
        count, neg_root = max(candidates)
        result.append((target_group, dan_group, target, -neg_root, compartment, cue, count))
    return result


def subgroup(cell):
    return {"PN": "pn", "KC": "kc", "APL": "apl", "MBON": "mbon"}[cell["population"]]


def plastic_pair(cell, target_group):
    if cell["population"] != "KC":
        return False
    if target_group == "ma":
        return cell["cell_sub_class"] == "KCg" and cell["cell_type"].startswith("KCg")
    return target_group == "mv" and cell["cell_type"].startswith("KCapbp-ap")


def connect_anatomy(neurons, pairs, positions):
    pools = defaultdict(list)
    decisions = {}
    for (pre, post), row in sorted(pairs.items()):
        source, target = neurons[pre], neurons[post]
        label = identity(source)
        if source["population"] == "DAN" or target["population"] == "DAN":
            decisions[pre, post] = ("DAN_contacts_evidence_only", "", "", "", "", "")
        elif label is None:
            decisions[pre, post] = ("unresolved_presynaptic_identity", "", "", "", "", "")
        elif not matches(row, label):
            decisions[pre, post] = ("nonconcordant_pair_prediction", "", "", "", "", "")
        else:
            kind = "exc" if label == "acetylcholine" else "inh"
            pools[post, source["population"], kind].append((pre, math.log1p(row["syn_count"])))

    projections = {}
    connections = []
    for (post, population, kind), rows in sorted(pools.items()):
        target_group, j = positions[post]
        budget = BUDGET.get((population, neurons[post]["population"], kind), 0.2)
        mass = math.fsum(log_weight for _, log_weight in rows)
        # Each valence target is a singleton. Fixed and plastic KC rows share its normalization.
        readout = population == "KC" and target_group in ("ma", "mv")
        divisor = max(weight for _, weight in rows) if readout else mass
        scale = budget * divisor / mass if readout else budget
        for pre, log_weight in rows:
            pre_group, i = positions[pre]
            plastic = plastic_pair(neurons[pre], target_group)
            name = f"{pre_group}_{target_group}_{kind}" + ("_plastic" if plastic else "")
            spec = {"name": name, "pre": pre_group, "post": target_group, "scale": scale}
            if plastic:
                spec.update(plastic=True, plasticity=dict(PLASTICITY))
            if projections.setdefault(name, spec) != spec:
                raise ValueError(f"inconsistent scale for projection {name}")
            weight = log_weight / divisor
            connections.append((name, i, j, weight, kind))
            decisions[pre, post] = ("plastic" if plastic else "fixed", name, i, j, f"{weight:.6g}", scale)
    return list(projections.values()), connections, decisions


def build_circuit(neurons, pairs):
    front = yaml.safe_load((DESIGNED / "manifest.yaml").read_text(encoding="utf-8"))
    groups = [row for row in read_csv(DESIGNED / "groups.csv") if row["group"] in FIXED_GROUPS]
    sizes = {g["group"]: int(g["size"]) for g in groups}
    projections = [p for p in front["projections"] if {p["pre"], p["post"]} <= FIXED_GROUPS]
    fixed = {p["name"] for p in projections}
    connections = [(r["projection"], int(r["pre"]), int(r["post"]), float(r["weight"]), r["type"])
                   for r in read_csv(DESIGNED / "connections.csv") if r["projection"] in fixed]

    gates = teaching_cells(neurons, pairs)
    named = {root: (group, compartment) for mg, dg, mbon, dan, compartment, _, _ in gates
             for root, group in ((mbon, mg), (dan, dg))}
    anatomy = []
    positions = {}
    count = Counter()
    for root, cell in sorted(neurons.items(), key=lambda item: (item[1]["population"], item[1]["index"])):
        if root in named:
            group, compartment = named[root]
        elif cell["population"] == "DAN":
            continue
        else:
            group, compartment = subgroup(cell), ""
        index = count[group]
        count[group] += 1
        positions[root] = (group, index)
        anatomy.append({"group": group, "index": index, "external_id": str(root),
                        "cell_type": cell["cell_type"], "compartment": compartment})

    spk = {"kc": "kc", "apl": "apl", "ma": "ma", "mv": "mv", "dn": "dn", "dp": "dp"}
    for group, size in sorted(count.items()):
        params = LIF_PN if group == "pn" else LIF_KC
        groups.append({"group": group, "size": size, **params, "side": "R", "spk_key": spk.get(group),
                       "lesion_target": {"kc": "mb", "apl": "apl"}.get(group)})

    def engineered(pre, post, scale, links):
        name = f"{pre}_{post}"
        projections.append({"name": name, "pre": pre, "post": post, "scale": scale})
        connections.extend((name, i, j, 1.0, "exc") for i, j in links)

    for bank in ("pl", "pr"):
        engineered(bank, "pn", 1.0, (((j + k) % sizes[bank], j) for j in range(count["pn"]) for k in (0, 1)))
    rng = np.random.default_rng(SEED)
    lit = sorted(rng.choice(count["kc"], int(count["kc"] * LIGHT_KC_FRACTION), replace=False))
    engineered("lgt", "kc", 0.8, ((i, j) for j in lit
                                   for i in sorted(rng.choice(sizes["lgt"], LIGHT_PER_KC, replace=False))))
    modulation = []
    for target_group, dan_group, _, _, compartment, cue, _ in gates:
        engineered(cue, dan_group, 0.15, ((i, 0) for i in range(sizes[cue])))
        modulation.append({"modulator_group": dan_group, "modulator_index": 0,
                           "target_group": target_group, "compartment": compartment})
    engineered_names = [p["name"] for p in projections]
    engineered_count = len(connections)
    anatomical_projections, anatomical_connections, audit = connect_anatomy(neurons, pairs, positions)
    if {p["post"] for p in anatomical_projections if p.get("plastic")} != {"ma", "mv"}:
        raise ValueError("both teaching compartments require supported plastic KC connections")
    projections.extend(anatomical_projections)
    connections.extend(anatomical_connections)
    return front, groups, projections, connections, anatomy, modulation, gates, audit, engineered_names, engineered_count


def convert(source: Path, out: Path):
    if out.exists():
        raise FileExistsError(f"output already exists: {out}")
    m, neurons, pairs = load_evidence(source)
    front, groups, projections, connections, anatomy, modulation, gates, audit, engineered, additions = (
        build_circuit(neurons, pairs)
    )
    counts = Counter(row[0] for row in audit.values())
    manifest = {
        "name": POLICY, "description": "Opt-in hybrid with FlyWire 783 learning-circuit anatomy",
        "source": {
            "kind": "dataset", "dataset": "FlyWire 783", "policy": POLICY,
            "anatomical_export_sha256": sha256(source / "manifest.json"),
            "parent_provenance": m["source"], "licensing": m["licensing"],
            "citations": {**m["attribution"], **REFERENCES},
            "active_anatomical_neurons": len(anatomy), "anatomical_pair_dispositions": dict(sorted(counts.items())),
            "engineered_projections": engineered, "engineered_connections": additions,
            "teaching_bindings": [{"target_group": mg, "modulator_group": dg, "target_root": str(mbon),
                                   "modulator_root": str(dan), "compartment": comp, "input_group": cue,
                                   "anatomical_contact_synapses": count}
                                  for mg, dg, mbon, dan, comp, cue, count in gates],
        },
        "generator": {"script": "brain/tools/make_flywire_circuit.py", "seed": SEED},
        "designed_parts": "Steering front end, FlyWire input bindings, LIF dynamics, scales, polarity assumptions, "
                          "reward and punishment drive, compartment approximation, and motor readout. "
                          "See analysis/flywire/RUNTIME.md.",
        "inputs": front["inputs"], "outputs": front["outputs"], "projections": projections,
        "state_modulation": front["state_modulation"],
    }
    # Validate and publish the complete folder atomically, under the same ignored parent.
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".flywire-runtime-", dir=out.parent) as temp:
        work = Path(temp) / "circuit"
        notice = ("FlyWire Consortium, release 783.0 (https://doi.org/10.5281/zenodo.10676866).\n"
                  "Local noncommercial research use. See manifest source licensing and citations.\n")
        circuit = write_circuit(work, manifest, groups, connections, anatomy, modulation, notice)
        with (work / "anatomical_pairs.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(("pre_root_id", "post_root_id", "syn_count", "disposition", "projection",
                             "pre", "post", "runtime_weight", "scale"))
            writer.writerows((pre, post, pairs[pre, post]["syn_count"], *result)
                             for (pre, post), result in audit.items())
        work.rename(out)
    return circuit.n_neurons, circuit.n_connections, sum(len(p.weight) for p in circuit.projections.values() if p.plastic)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--out", type=Path, default=REPO / FLYWIRE_RUNTIME)
    args = parser.parse_args()
    out = args.out.resolve()
    ignored = SOURCE.parent.resolve()
    if not out.is_relative_to(ignored) or out == ignored:
        parser.error("--out must be a new folder under the ignored data/flywire directory")
    try:
        neurons, edges, plastic = convert(args.source, out)
    except (KeyError, TypeError, ValueError, OSError, csv.Error) as exc:
        parser.exit(1, f"FlyWire conversion failed: {exc}. See analysis/flywire/RUNTIME.md.\n")
    print(f"{out}: {neurons} runtime neurons, {edges} connections, {plastic} plastic")


if __name__ == "__main__":
    main()
