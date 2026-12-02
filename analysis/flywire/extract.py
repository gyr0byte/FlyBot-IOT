"""Export structural evidence for the right-side FlyWire 783 mushroom-body subgraph."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import shutil
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.ipc as ipc


REPO = Path(__file__).resolve().parents[2]
DATA_DIR = REPO / "data" / "flywire"
CONNECTIVITY = "proofread_connections_783.feather"
ANNOTATIONS = "Supplemental_file1_neuron_annotations.tsv"
REVISION_FILE = "annotations_commit.txt"
ANNOTATION_REVISION = "a83b2776d60d5764cef36b927f5f9679c16c47a2"
ANNOTATION_BLOB = "02e72f6c8161d3465f77fec0edf96c5d98027a9e"
CONNECTIVITY_MD5 = "f48f972d262323a102aed49af1396b8a"
ZENODO = "https://zenodo.org/records/10676866"
GUIDELINES = "https://join.flywire.ai/guidelines"
ANNOTATION_REPOSITORY = "https://github.com/flyconnectome/flywire_annotations"

POPULATIONS = {
    "PN": {"cell_class": "ALPN", "cell_sub_class": "uniglomerular"},
    "KC": {"cell_class": "Kenyon_Cell"},
    "APL": {"cell_type": "APL"},
    "MBON": {"cell_class": "MBON"},
    "DAN": {"cell_class": "DAN"},
}
ANNOTATION_FIELDS = ("side", "cell_class", "cell_sub_class", "cell_type", "supertype", "hemibrain_type",
                     "top_nt", "top_nt_conf", "known_nt", "known_nt_source")
NEURON_FIELDS = ("root_id", "population", "index", *ANNOTATION_FIELDS)
TRANSMITTERS = {
    "gaba_avg": "gaba", "ach_avg": "acetylcholine", "glut_avg": "glutamate",
    "oct_avg": "octopamine", "ser_avg": "serotonin", "da_avg": "dopamine",
}
SOURCE_SCHEMA = {
    "pre_pt_root_id": pa.int64(), "post_pt_root_id": pa.int64(),
    "neuropil": pa.string(), "syn_count": pa.int64(),
    **dict.fromkeys(TRANSMITTERS, pa.float64()),
}
EDGE_FIELDS = (
    "pre_root_id", "pre_population", "pre_index", "post_root_id", "post_population", "post_index",
    "syn_count", "source_rows", "neuropil_count", "prediction_status", "consistent_row_top",
    "complete_score_row_synapses", "functional_sign",
    *TRANSMITTERS, *(f"{field}_row_synapses" for field in TRANSMITTERS),
)


def fingerprints(path: Path, *, git_blob: bool = False, md5: bool = False) -> dict:
    size = path.stat().st_size
    hashes = {"sha256": hashlib.sha256()}
    if git_blob:
        hashes["git_blob_sha1"] = hashlib.sha1(f"blob {size}\0".encode(), usedforsecurity=False)
    if md5:
        hashes["md5"] = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as stream:
        while chunk := stream.read(1 << 20):
            for digest in hashes.values():
                digest.update(chunk)
    return {"bytes": size, **{name: digest.hexdigest() for name, digest in hashes.items()}}


def identify_sources(directory: Path) -> dict:
    revision_path = directory / REVISION_FILE
    revision = revision_path.read_text(encoding="ascii").strip()
    if revision != ANNOTATION_REVISION:
        raise ValueError(f"{REVISION_FILE}: expected pinned annotation commit {ANNOTATION_REVISION}")
    annotations = fingerprints(directory / ANNOTATIONS, git_blob=True)
    if annotations["git_blob_sha1"] != ANNOTATION_BLOB:
        raise ValueError(f"{ANNOTATIONS}: Git blob hash differs from the pinned revision")
    connections = fingerprints(directory / CONNECTIVITY, md5=True)
    if connections["md5"] != CONNECTIVITY_MD5:
        raise ValueError(f"{CONNECTIVITY}: MD5 differs from the Zenodo 783.0 file")
    return {
        "dataset": "FlyWire Whole-brain Connectome Connectivity Data", "materialization": 783,
        "zenodo_version": "783.0", "zenodo": ZENODO,
        "annotation_commit": revision,
        "annotations": f"{ANNOTATION_REPOSITORY}/blob/{revision}/supplemental_files/{ANNOTATIONS}",
        "files": {CONNECTIVITY: connections, ANNOTATIONS: annotations, REVISION_FILE: fingerprints(revision_path)},
    }


def read_annotations(path: Path) -> tuple[set[int], dict[int, dict]]:
    roots: set[int] = set()
    candidates: dict[int, dict] = {}
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t", strict=True)
        fields = reader.fieldnames or []
        if len(fields) != len(set(fields)) or not {"root_id", *ANNOTATION_FIELDS}.issubset(fields):
            raise ValueError(f"{path.name}: missing or repeated annotation columns")
        for row in reader:
            at = f"{path.name}:{reader.line_num}"
            if None in row or None in row.values():
                raise ValueError(f"{at}: wrong number of fields")
            label = row["root_id"]
            if not (label.isascii() and label.isdecimal() and 0 < int(label) < 2**63):
                raise ValueError(f"{at}: expected a positive signed 64-bit root ID")
            root = int(label)
            if root in roots:
                raise ValueError(f"{at}: duplicate annotation root ID {root}")
            if row["side"] not in ("left", "right", "center", "na"):
                raise ValueError(f"{at}: unsupported annotation side {row['side']!r}")
            roots.add(root)
            groups = [group for group, rule in POPULATIONS.items()
                      if all(row[field] == value for field, value in rule.items())]
            if len(groups) > 1:
                raise ValueError(f"{at}: overlapping population rules {groups}")
            if groups:
                candidates[root] = {"root_id": root, "population": groups[0],
                                    **{field: row[field] for field in ANNOTATION_FIELDS}}
    return roots, candidates


def index_right(candidates: dict[int, dict]) -> dict[int, dict]:
    indices: Counter = Counter()
    neurons = {}
    for root, row in sorted(candidates.items()):
        if row["side"] == "right":
            group = row["population"]
            neurons[root] = {**row, "index": indices[group]}
            indices[group] += 1
    if set(indices) != POPULATIONS.keys():
        raise ValueError(f"missing right-side populations: {sorted(POPULATIONS.keys() - indices.keys())}")
    return neurons


def scan_connectivity(path: Path, neurons: dict[int, dict], candidates: dict[int, dict]):
    """Keep exact neuropil rows for selected pairs and only counts for cross-side candidate pairs."""
    within = defaultdict(list)
    cross = {"right_to_other": Counter(), "other_to_right": Counter()}
    endpoint_roots: set[int] = set()
    source_rows = source_synapses = 0
    right = pc.SetLookupOptions(pa.array(list(neurons), type=pa.int64()))
    other = pc.SetLookupOptions(pa.array(sorted(candidates.keys() - neurons.keys()), type=pa.int64()))

    with pa.OSFile(str(path), "rb") as stream:
        reader = ipc.open_file(stream)
        if reader.schema.names != list(SOURCE_SCHEMA) or any(
            reader.schema.field(name).type != kind for name, kind in SOURCE_SCHEMA.items()
        ):
            raise ValueError(f"{path.name}: unexpected FlyWire 783 connectivity schema")
        for index in range(reader.num_record_batches):
            batch = reader.get_batch(index)
            pre, post, neuropil, counts = batch.columns[:4]
            if batch.num_rows == 0:
                continue
            if any(values.null_count or pc.min(values).as_py() <= 0 for values in (pre, post, counts)):
                raise ValueError(f"{path.name}: null or nonpositive ID or synapse count in batch {index}")
            if neuropil.null_count or pc.any(pc.equal(pc.utf8_trim_whitespace(neuropil), "")).as_py():
                raise ValueError(f"{path.name}: missing neuropil in batch {index}")
            for field, scores in zip(TRANSMITTERS, batch.columns[4:]):
                invalid = pc.or_(pc.invert(pc.is_finite(scores)), pc.or_(pc.less(scores, 0), pc.greater(scores, 1)))
                if pc.any(invalid).as_py():
                    raise ValueError(f"{path.name}: invalid {field} prediction in batch {index}")

            source_rows += batch.num_rows
            source_synapses += pc.sum(counts).as_py()
            endpoint_roots.update(pc.unique(pre).to_pylist())
            endpoint_roots.update(pc.unique(post).to_pylist())
            pre_right, post_right = pc.is_in(pre, options=right), pc.is_in(post, options=right)
            rows = batch.filter(pc.and_(pre_right, post_right))
            for source, target, *evidence in zip(*(column.to_pylist() for column in rows.columns)):
                within[source, target].append(tuple(evidence))
            directions = {
                "right_to_other": pc.and_(pre_right, pc.is_in(post, options=other)),
                "other_to_right": pc.and_(pc.is_in(pre, options=other), post_right),
            }
            for direction, mask in directions.items():
                for source, target, count in zip(*(pc.filter(column, mask).to_pylist() for column in (pre, post, counts))):
                    cross[direction][source, target] += count
    if not within:
        raise ValueError(f"{path.name}: no connections between selected root IDs")
    return within, cross, endpoint_roots, {"rows": source_rows, "synapses": source_synapses}


def prediction_summary(rows: list[tuple]) -> dict:
    # Weights here summarize published evidence. Missing scores never contribute as zero.
    columns = [[(row[1], row[index]) for row in rows if row[index] is not None]
               for index in range(2, 2 + len(TRANSMITTERS))]
    coverage = [sum(count for count, _ in scores) for scores in columns]
    means = [math.fsum(count * value for count, value in scores) / n if n else None
             for scores, n in zip(columns, coverage)]

    labels = tuple(TRANSMITTERS.values())
    winners = set()
    complete = 0
    for _, count, *values in rows:
        if None not in values:
            complete += count
            top = max(values)
            winners.update(label for label, value in zip(labels, values) if value == top)
    if len(winners) > 1:
        status = "conflicting"
    elif complete == sum(row[1] for row in rows):
        status = "consistent"
    else:
        status = "partial" if any(coverage) else "missing"
    return {
        "prediction_status": status,
        "consistent_row_top": next(iter(winners)) if status == "consistent" else None,
        "complete_score_row_synapses": complete,
        **dict(zip(TRANSMITTERS, means)),
        **{f"{name}_row_synapses": count for name, count in zip(TRANSMITTERS, coverage)},
    }


def counts_at_threshold(counts, minimum: int) -> dict:
    eligible = [count for count in counts if count >= minimum]
    return {"pairs": len(eligible), "synapses": sum(eligible)}


def aggregate(within: dict, neurons: dict[int, dict], minimum: int) -> tuple[list[dict], dict]:
    pair_totals = []
    edges = []
    connected: set[int] = set()
    matrix: dict[str, Counter] = {f"{pre}->{post}": Counter(pairs=0, synapses=0)
                                 for pre in POPULATIONS for post in POPULATIONS}
    evidence: Counter = Counter()
    prediction: dict[str, Counter] = {group: Counter() for group in POPULATIONS}
    self_pairs = []
    repeated_neuropil_rows = 0
    for (source, target), rows in sorted(within.items()):
        rows.sort(key=lambda row: (row[0], row[1], *(-1.0 if value is None else value for value in row[2:])))
        total = sum(row[1] for row in rows)
        regions = len({row[0] for row in rows})
        repeated_neuropil_rows += len(rows) - regions
        pair_totals.append(total)
        if total < minimum:
            continue
        pre, post = neurons[source], neurons[target]
        connected.update((source, target))
        if source == target:
            self_pairs.append(total)
        flow = matrix[f"{pre['population']}->{post['population']}"]
        flow.update(pairs=1, synapses=total)
        summary = prediction_summary(rows)
        evidence[summary["prediction_status"]] += 1
        prediction[pre["population"]][summary["consistent_row_top"] or "unresolved"] += 1
        edges.append({
            "pre_root_id": source, "pre_population": pre["population"], "pre_index": pre["index"],
            "post_root_id": target, "post_population": post["population"], "post_index": post["index"],
            "syn_count": total, "source_rows": len(rows), "neuropil_count": regions,
            "functional_sign": "unresolved", **summary,
        })
    return edges, {
        "thresholds": {str(t): counts_at_threshold(pair_totals, t) for t in sorted({1, minimum, 10})},
        "population_matrix": matrix,
        "self_connections": counts_at_threshold(self_pairs, 1),
        "isolated_neurons_by_population": Counter(neurons[root]["population"] for root in neurons.keys() - connected),
        "prediction_status": evidence, "consistent_predictions_by_presynaptic_population": prediction,
        "unresolved_signs": len(edges), "repeated_pair_neuropil_rows": repeated_neuropil_rows,
    }


def write_csv(path: Path, fields: tuple, rows) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


def publish(output: Path, manifest: dict, neurons: dict, within: dict, edges: list[dict]) -> None:
    if output.exists():
        raise FileExistsError(f"output already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".flywire-", dir=output.parent))
    try:
        write_csv(temporary / "neurons.csv", NEURON_FIELDS,
                  ([row[key] for key in NEURON_FIELDS] for row in neurons.values()))
        write_csv(temporary / "connections.csv", EDGE_FIELDS, ([row[key] for key in EDGE_FIELDS] for row in edges))
        write_csv(temporary / "neuropil_rows.csv", tuple(SOURCE_SCHEMA),
                  ((pre, post, *row) for (pre, post), rows in sorted(within.items()) for row in rows))
        manifest["outputs"] = {name: fingerprints(temporary / name)
                               for name in ("neurons.csv", "connections.csv", "neuropil_rows.csv")}
        (temporary / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                                encoding="utf-8", newline="\n")
        temporary.rename(output)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)


def export(directory: Path, output: Path, minimum: int = 5) -> dict:
    if minimum < 1:
        raise ValueError("minimum synapse count must be at least one")
    source = identify_sources(directory)
    roots, candidates = read_annotations(directory / ANNOTATIONS)
    neurons = index_right(candidates)
    within, cross, endpoints, full = scan_connectivity(directory / CONNECTIVITY, neurons, candidates)
    edges, stats = aggregate(within, neurons, minimum)
    manifest = {
        "format": "flywire-structural-v1", "generator": "analysis/flywire/extract.py", "source": source,
        "selection": {"rules": POPULATIONS, "annotation_side": "right", "minimum_synapses_per_pair": minimum,
                      "neuropil_scope": "all source neuropils for selected endpoints",
                      "local_index": "zero based within population, ascending numeric root ID"},
        "statistics": {
            **stats, "connectivity_source": {**full, "unique_endpoint_roots": len(endpoints)},
            "annotated_roots": len(roots), "annotated_endpoint_roots": len(roots & endpoints),
            "selected_roots_without_source_edges": len(neurons.keys() - endpoints),
            "population_counts": Counter(row["population"] for row in neurons.values()),
            "candidate_counts_by_side": {side: Counter(row["population"] for row in candidates.values()
                                                       if row["side"] == side)
                                         for side in ("right", "left", "center", "na")},
            "cross_side_candidate_edges": {
                direction: {str(t): counts_at_threshold(pairs.values(), t) for t in sorted({1, minimum})}
                for direction, pairs in cross.items()},
        },
        "evidence": {"predictions": list(TRANSMITTERS.values()), "aggregation": "syn_count-weighted per present score",
                     "annotation_labels": "predicted and curated fields copied verbatim",
                     "functional_signs": "unresolved", "scope": "anatomy and transmitter evidence only"},
        "licensing": {"zenodo": "CC BY 4.0", "flywire_guidelines": "CC BY-NC 4.0",
                      "guidelines_url": GUIDELINES, "handling": "local noncommercial research; redistribution deferred"},
        "attribution": {
            "FlyWire Consortium dataset": "https://doi.org/10.5281/zenodo.10676866",
            "Dorkenwald et al. (2024)": "https://doi.org/10.1038/s41586-024-07558-y",
            "Schlegel et al. (2024)": "https://doi.org/10.1038/s41586-024-07686-5",
            "Matsliah et al. (2024)": "https://doi.org/10.1038/s41586-024-07981-1",
            "Berg et al. (2026)": "https://doi.org/10.1016/j.cell.2026.08.015",
            "Tastekin et al. (2026)": "https://doi.org/10.1016/j.cell.2026.08.016",
            "Eckstein et al. (2024)": "https://doi.org/10.1016/j.cell.2024.03.016",
        },
    }
    publish(output, manifest, neurons, within, edges)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--out", type=Path, default=DATA_DIR / "derived-783")
    parser.add_argument("--min-synapses", type=int, default=5)
    args = parser.parse_args()
    output = args.out.resolve()
    if not output.is_relative_to(DATA_DIR.resolve()) or output == DATA_DIR.resolve():
        parser.error("--out must be a new folder under the ignored data/flywire directory")
    if output.exists():
        parser.error(f"output already exists: {output}")
    try:
        manifest = export(args.source_dir, output, args.min_synapses)
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(1, f"FlyWire extraction failed: {exc}\n")
    stats = manifest["statistics"]
    print(f"Exported {sum(stats['population_counts'].values())} neurons and "
          f"{stats['thresholds'][str(args.min_synapses)]['pairs']} directed pairs to {output}")


if __name__ == "__main__":
    main()
