"""Offline trial ingestion. Validate the complete input before opening a write transaction."""
from __future__ import annotations

import csv
from dataclasses import dataclass
import hashlib
import io
import json
import math
from pathlib import Path
import re
import sqlite3
import time

from . import db

# Canonical JSON of the approved Task 005 reference, excluding only the host platform.
APPROVED = "c0e4507ac29cbd0ab5f8f22383bda5f313b6486b9fed1228a1f1b70f5c4e43a4"
CIRCUITS = {"baseline": None, "designed": "designed", "hybrid": "flywire-783-hybrid-v1"}
TEXT = {"scenario", "mode", "controller", "phase", "reached", "reached_label"}
INT = {"trial", "seed", "start_index", "reward_sent", "collisions", "escapes", "messages_lost",
       "lockstep_timeouts", "threats"}
REAL = {"start_x", "start_y", "start_heading_deg", "time_to_source_s", "path_length_m", "fallback_time_s",
        "min_source_dist_m", "rtt_median_ms", "crtt_median_ms", "sim_duration_s", "wall_duration_s"}
CSV_REQUIRED = {"trial", "seed", "scenario", "controller", "reached"}
AUDIT_ZERO = {"timeouts", "free_run_entries", "unmatched", "stale_motor", "unexpected_edge_states",
              "messages_lost", "brain_gaps", "brain_dropped", "disconnects", "invalid_packets"}


class ImportError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ImportError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sha(value):
    return digest(canonical(value).encode())


def decode(data):
    def pairs(items):
        result = dict(items)
        require(len(result) == len(items), "duplicate JSON field")
        return result
    def number(value):
        parsed = float(value)
        require(math.isfinite(parsed), "non-finite JSON number")
        return parsed
    return json.loads(data, object_pairs_hook=pairs, parse_float=number, parse_constant=number)


def read_file(path, root):
    require(path.resolve().is_relative_to(root) and path.is_file() and not path.is_symlink(),
            f"missing or unsafe file: {path.name}")
    return path.read_bytes()


def rows_csv(content, *, formal=False):
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    fields = reader.fieldnames or []
    full = TEXT | INT | REAL
    require(CSV_REQUIRED <= set(fields) <= full and len(fields) == len(set(fields)), "invalid trial CSV columns")
    require(not formal or set(fields) == full, "incomplete formal CSV header")
    rows = []
    for i, raw in enumerate(reader, 1):
        require(None not in raw and None not in raw.values(), f"wrong CSV width at trial {i}")
        row = {k: None if v == "" else int(v) if k in INT else float(v) if k in REAL else v
               for k, v in raw.items()}
        require(all(row[k] is not None for k in CSV_REQUIRED) and row["trial"] == i, "invalid trial numbering or identity")
        require(row["reached"] in ("yes", "no") and row.get("mode") in (None, "lockstep", "realtime"), "invalid outcome or mode")
        require(all(v is None or 0 <= v <= 2**63-1 for k, v in row.items() if k in INT - {"reward_sent"}),
                "invalid integer metric")
        require(row.get("reward_sent") in (None, -1, 0, 1), "invalid reinforcement")
        require(all(v is None or math.isfinite(v) and (v >= 0 or k in {"start_x", "start_y", "start_heading_deg"})
                    for k, v in row.items() if k in REAL), "invalid numeric metric")
        require(row["reached"] == "yes" or not (row.get("reached_label") or row.get("time_to_source_s") is not None
                                             or row.get("reward_sent")), "non-arrival has arrival data")
        rows.append(row)
    return rows


@dataclass
class Attempt:
    unit: dict
    number: int
    validity: str
    files: dict
    rows: list
    audits: list
    reason: str | None = None


@dataclass
class Run:
    experiment: str
    source_type: str
    source_name: str
    attempts: list[Attempt]
    manifest: dict | None = None
    manifest_sha: str | None = None
    source_sha: str | None = None
    archive_sha: str | None = None


def legacy(path, experiment):
    require(experiment, "--experiment is required for historical CSVs")
    raw = path.read_bytes()
    fingerprint = digest(raw)
    rows = rows_csv(raw)
    require(rows, "empty trial CSV")
    attempts = []
    for r in rows:
        invalid = bool(r.get("lockstep_timeouts") or r.get("messages_lost"))
        attempts.append(Attempt(dict(id=f"trial-{r['trial']}", scenario=r["scenario"], controller=r["controller"]),
                                1, "invalid" if invalid else "unverified", {"trials.csv": fingerprint}, [r], [],
                                "reported timeout or message loss" if invalid else None))
    return Run(experiment, "historical", path.name, attempts, source_sha=fingerprint)


def unit_checks(unit, smoke):
    ctl, kind = unit["controller"], unit["kind"]
    require(ctl in CIRCUITS and kind in ("nav", "learn"), "invalid controller or unit kind")
    index = unit["index"]
    require(type(index) is int and index >= 0 and type(unit["brain_seed"]) is int and unit["brain_seed"] >= 0,
            "invalid agent/trial index or brain seed")
    if kind == "nav":
        require(unit["scenario"] in ("default", "obstacles", "two_sources") and unit.get("condition") is None
                and unit["id"] == f"nav-{unit['scenario']}-{unit['block']}-{index:02}-{ctl}", "invalid navigation identity")
        expected = 1
    else:
        cond = unit["condition"]
        require(ctl != "baseline" and cond in ("punish_lit", "reward_lit", "control")
                and unit["scenario"] == "learning" and unit["id"] == f"learn-{index:02}-{ctl}-{cond}"
                and unit["mirrored"] is bool(index % 2), "invalid learning identity")
        expected = 3 if smoke else 31
    seeds = unit["seeds"]
    require(len(seeds) == expected and all(type(seed) is int and 0 <= seed <= 2**63-1 for seed in seeds)
            and len(set(seeds)) == expected and re.fullmatch(r"[a-z0-9_-]{1,100}", unit["id"]), "invalid seed schedule")


def validate_rows(unit, rows, audits, validity, smoke):
    phases = ([None] if unit["kind"] == "nav" else ["pre", "train", "post"] if smoke else
              ["pre"] * 8 + ["train"] * 15 + ["post"] * 8)
    name = (unit["scenario"] if unit["kind"] == "nav" else
            f"learning-{unit['condition']}-a{unit['index']:02}")
    require(len(rows) <= len(audits) <= min(len(phases), len(rows) + 1), "invalid trial/audit counts")
    for i, row in enumerate(rows):
        require(row["seed"] == unit["seeds"][i] and row["phase"] == phases[i] and row["scenario"] == name
                and row["controller"] == unit["controller"] and row["mode"] == "lockstep",
                "trial identity differs from manifest")
        audit = audits[i]
        require(all(row[field] == audit["partial_metrics"][field] for field in
                    ("reached_label", "reward_sent", "time_to_source_s", "messages_lost", "path_length_m", "collisions", "escapes"))
                and (row["reached"] == "yes") is audit["partial_metrics"]["reached"]
                and row["lockstep_timeouts"] == audit["timeouts"], "trial metrics differ from audit")
        if unit["kind"] == "learn":
            reward = {"punish_lit": -1, "reward_lit": 1}.get(unit["condition"])
            expected_reward = reward if row["phase"] == "train" and row["reached_label"] == "lit" else None
            require(row["reward_sent"] == expected_reward and
                    (row["reached_label"] in ("lit", "dark") if row["reached"] == "yes" else row["reached_label"] is None),
                    "learning outcome or reinforcement differs from protocol")
    if validity == "valid":
        require(len(rows) == len(audits) == len(phases), "completed attempt has missing trials")
        for audit in audits:
            require(all(type(audit[key]) is int and audit[key] == 0 for key in AUDIT_ZERO)
                    and type(audit["waits"]) is int and audit["waits"] == audit["matched"] > 0
                    and all(audit[key] is True for key in ("correlated", "awake", "worker_alive"))
                    and audit["reinforcement_mismatch"] is False and audit["reasons"] == [],
                    "completed attempt contains an infrastructure failure")


def read_attempt(folder, root, unit, number, smoke):
    expected = {"trials.csv", "reliability.jsonl"}
    if unit["kind"] == "learn":
        expected.add("weights.json")
    paths = {p.name: p for p in folder.iterdir()}
    require(all(n in expected | {"result.json"} or re.fullmatch(r"(?:result|weights)\.\d+\.tmp", n)
                for n in paths), "unexpected attempt file")
    raw = {n: read_file(p, root) for n, p in paths.items()}
    hashes = {n: digest(data) for n, data in raw.items()}
    result = decode(raw["result.json"]) if "result.json" in raw else {}
    status = result.get("status") if "result.json" in raw else "interrupted"
    require(status in ("complete", "invalid", "interrupted") and
            (status != "interrupted" or "result.json" not in raw), "unknown attempt status")
    validity = {"complete": "valid", "invalid": "invalid", "interrupted": "interrupted"}[status]
    if validity == "valid":
        require(set(paths) == expected | {"result.json"} and result["files_sha256"] == {n: hashes[n] for n in expected},
                "completed attempt file hashes or inventory differ")
        ctl = unit["controller"]
        require(result["circuit"] == CIRCUITS[ctl] and
                result["effective_controller"] == ("baseline" if ctl == "baseline" else "neural"),
                "completed attempt circuit or controller differs")
    reason = result.get("reason") if validity == "invalid" else "missing result.json" if validity == "interrupted" else None
    require(validity != "invalid" or isinstance(reason, str) and reason.strip(), "invalid attempt has no reason")
    csv_bytes, audit_bytes = (raw.get(name, b"") for name in ("trials.csv", "reliability.jsonl"))
    if validity == "interrupted":
        # The runner writes and flushes one newline-terminated record at a time.
        # Preserve the full artifact hash even when its last write was interrupted.
        csv_bytes, audit_bytes = (data if data.endswith(b"\n") else data[:data.rfind(b"\n")+1]
                                   for data in (csv_bytes, audit_bytes))
    rows = rows_csv(csv_bytes, formal=True) if csv_bytes else []
    audits = [decode(line) for line in audit_bytes.splitlines()]
    validate_rows(unit, rows, audits, validity, smoke)
    if validity == "valid":
        if unit["kind"] == "nav":
            require(result["navigation"] == dict(rows[0], phase=""), "navigation summary differs from trial CSV")
        else:
            for phase in ("pre", "train", "post"):
                selected = [r for r in rows if r["phase"] == phase]
                summary = result["phases"][phase]
                lit = sum(r["reached_label"] == "lit" for r in selected)
                dark = sum(r["reached_label"] == "dark" for r in selected)
                require((summary["n"], summary["lit"], summary["dark"], summary["timeout"], summary["rewards"], summary["pi"])
                        == (len(selected), lit, dark, len(selected)-lit-dark, sum(bool(r["reward_sent"]) for r in selected),
                            (lit-dark)/(lit+dark) if lit+dark else None), "learning summary differs from trial CSV")
    return Attempt(unit, number, validity, hashes, rows, audits, reason)


def comparison(path, experiment=None, *, archive_sha=None, archive_name=None):
    root = path.resolve()
    raw = read_file(root / "manifest.json", root)
    plan = decode(raw)
    require(plan["schema"] == 1 and plan["mode"] in ("formal", "commissioning")
            and isinstance(plan["platform"], str) and plan["platform"]
            and re.fullmatch(r"[a-f0-9]{40}", plan["source_commit"]), "invalid comparison manifest")
    smoke = plan["mode"] == "commissioning"
    if not smoke:
        require(sha({k: v for k, v in plan.items() if k != "platform"}) == APPROVED, "unapproved formal manifest")
    require(not smoke or experiment, "--experiment is required for commissioning")
    experiment = experiment or "flywire-513c-v1"
    units = plan["units_in_execution_order"]
    known = {}
    for unit in units:
        unit_checks(unit, smoke)
        require(unit["id"] not in known, "duplicate manifest unit")
        known[unit["id"]] = unit
    require(plan["attempts_per_unit"] == 2 and plan["counts"] ==
            {"units": len(units), "trials": sum(len(u["seeds"]) for u in units)}, "manifest counts differ")
    container = root / "units"
    attempts = []
    if container.exists():
        require(container.is_dir() and container.resolve() == container, "unsafe units directory")
        for folder in sorted(container.iterdir()):
            require(folder.name in known and folder.is_dir() and folder.resolve() == folder, "unknown or unsafe unit")
            completed = False
            for n, part in enumerate(sorted(folder.iterdir()), 1):
                require(n <= 2 and part.name == f"attempt-{n:02}" and part.is_dir()
                        and part.resolve() == part and not completed, "invalid attempt sequence")
                attempt = read_attempt(part, root, known[folder.name], n, smoke)
                attempts.append(attempt)
                completed = attempt.validity == "valid"
    # Returned formal ZIPs represent the final export. Local snapshots can be partial.
    if not smoke and archive_sha is not None:
        require({a.unit["id"] for a in attempts} == set(known), "formal archive missing scheduled attempts")
    return Run(experiment, plan["mode"], archive_name or path.name, attempts, plan, digest(raw), archive_sha=archive_sha)


def collect(con, run, dry_run):
    manifest = canonical(run.manifest) if run.manifest else None
    key = run.experiment
    compare = (run.source_type, run.manifest_sha, run.source_sha, run.archive_sha)
    tables = db.existing_tables(con)
    counts = dict(insert_attempts=0, insert_trials=0, duplicate_attempts=0, duplicate_trials=0,
                  valid=0, invalid=0, interrupted=0, unverified=0)
    existing = con.execute("SELECT source_type, manifest_sha256, source_sha256, archive_sha256 "
                           "FROM trial_runs WHERE experiment=?",
                           (key,)).fetchone() if "trial_runs" in tables else None
    now = time.time()
    if existing:
        require(tuple(existing) == compare, f"experiment identity conflict: {key}")
    elif not dry_run:
        con.execute("INSERT INTO trial_runs VALUES (?,?,?,?,?,?,?,?,?)",
                    (key, run.source_type, run.source_name, (run.manifest or {}).get("source_commit"),
                     run.manifest_sha, manifest, run.source_sha, run.archive_sha, now))
    for a in run.attempts:
        u = a.unit
        counts[a.validity] += 1
        label = f"{u['id']}/attempt-{a.number:02}"
        fingerprint = sha([a.validity, a.files, a.rows, a.audits])
        existing = con.execute("SELECT fingerprint FROM trial_attempts WHERE experiment=? AND unit=? AND attempt=?",
                               (key, u["id"], a.number)).fetchone() if "trial_attempts" in tables else None
        if existing:
            require(existing[0] == fingerprint, f"attempt integrity conflict: {label}")
            counts["duplicate_attempts"] += 1
            counts["duplicate_trials"] += len(a.rows)
            continue
        counts["insert_attempts"] += 1
        counts["insert_trials"] += len(a.rows)
        if not dry_run:
            cur = con.execute("""INSERT INTO trial_attempts
                (experiment,unit,attempt,validity,scenario,controller,circuit,agent,condition,brain_seed,
                 fingerprint,files,reason,diagnostics) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (key, u["id"], a.number, a.validity, u["scenario"], u["controller"],
                 CIRCUITS[u["controller"]] if "kind" in u else None,
                 u["index"] if u.get("kind") == "learn" else None, u.get("condition"), u.get("brain_seed"),
                 fingerprint, canonical(a.files), a.reason, canonical(a.audits)))
            con.executemany("INSERT INTO imported_trials (attempt_id,trial,phase,outcome,metrics) VALUES (?,?,?,?,?)",
                            [(cur.lastrowid, r["trial"], r.get("phase"), "reached" if r["reached"] == "yes" else "timeout",
                              canonical(dict(r, reliability=a.audits[i] if i < len(a.audits) else None)))
                             for i, r in enumerate(a.rows)])
    return counts


def ingest(path, run, dry_run=False):
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", run.experiment), "invalid experiment identifier")
    path = Path(path)
    if dry_run:
        con = db.connect_readonly(path) if path.exists() else sqlite3.connect(":memory:")
    else:
        con = db.connect(path)
    try:
        with con:
            con.execute("BEGIN" if dry_run else "BEGIN IMMEDIATE")
            return collect(con, run, dry_run)
    finally:
        con.close()
