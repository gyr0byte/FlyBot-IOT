import csv
import json
import sqlite3

from fastapi.testclient import TestClient
import pytest

from flybot_brain.logger import db, tools, trial_import as imp
from flybot_brain.logger.api import create_app


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, sorted(imp.TEXT | imp.INT | imp.REAL))
        writer.writeheader()
        writer.writerows(rows)


def row_for(unit, i):
    learning = unit["kind"] == "learn"
    label = "dark" if learning else None
    return dict.fromkeys(imp.TEXT | imp.INT | imp.REAL) | dict(
        trial=i+1, seed=unit["seeds"][i], scenario=f"learning-control-a{unit['index']:02}" if learning else "default",
        mode="lockstep", controller=unit["controller"], phase=(["pre"]*8+["train"]*15+["post"]*8)[i] if learning else None,
        reached="yes", reached_label=label, time_to_source_s=3, path_length_m=1.5, collisions=0, escapes=0,
        messages_lost=0, lockstep_timeouts=0, start_x=.25, start_y=.4, start_heading_deg=45,
        sim_duration_s=3, wall_duration_s=1)


def audit_for(row):
    return dict.fromkeys(imp.AUDIT_ZERO, 0) | dict(
        waits=50, matched=50, correlated=True, awake=True, worker_alive=True,
        reinforcement_mismatch=False, reasons=[],
        partial_metrics={k: row[k] for k in
                         ("reached_label","reward_sent","time_to_source_s","messages_lost","path_length_m","collisions","escapes")}
                        | {"reached": row["reached"] == "yes"})


def write_attempt(root, unit, number, status):
    path = root / "units" / unit["id"] / f"attempt-{number:02}"
    path.mkdir(parents=True)
    if status == "interrupted":
        return path
    rows = [row_for(unit, i) for i in range(len(unit["seeds"]) if status == "complete" else 1)]
    write_csv(path / "trials.csv", rows)
    (path / "reliability.jsonl").write_text("".join(json.dumps(audit_for(r))+"\n" for r in rows), encoding="utf-8")
    if status == "invalid":
        meta = dict(status=status, reason="worker stopped")
    else:
        learning = unit["kind"] == "learn"
        if learning:
            (path / "weights.json").write_text("{}", encoding="utf-8")
        meta = dict(status=status, effective_controller="baseline" if unit["controller"] == "baseline" else "neural",
                    circuit=imp.CIRCUITS[unit["controller"]],
                    files_sha256={p.name: imp.digest(p.read_bytes()) for p in path.iterdir()},
                    navigation=None if learning else dict(rows[0], phase=""))
        if learning:
            meta["phases"] = {phase: dict(n=n, lit=0, dark=n, timeout=0, rewards=0, pi=-1)
                              for phase, n in (("pre",8),("train",15),("post",8))}
    (path / "result.json").write_text(json.dumps(meta), encoding="utf-8")
    return path


@pytest.fixture
def formal(tmp_path, monkeypatch):
    root = tmp_path / "formal"
    nav = dict(id="nav-default-0-00-baseline", scenario="default", controller="baseline", kind="nav",
               index=0, block=0, brain_seed=500000, seeds=[10000])
    learn = dict(id="learn-01-hybrid-control", scenario="learning", controller="hybrid", kind="learn",
                 index=1, condition="control", mirrored=True, brain_seed=600001,
                 seeds=list(range(201001, 201032)))
    absent = dict(nav, id="nav-default-0-01-baseline", index=1, seeds=[10001])
    valid = write_attempt(root, nav, 1, "complete")
    write_attempt(root, learn, 1, "invalid")
    learning = write_attempt(root, learn, 2, "complete")
    (root / "units" / absent["id"] / "attempt-01").mkdir(parents=True)
    plan = dict(schema=1, mode="formal", platform="target platform", source_commit="a"*40,
                units_in_execution_order=[nav,learn,absent], counts=dict(units=3,trials=33), attempts_per_unit=2)
    monkeypatch.setattr(imp, "APPROVED", imp.sha({k:v for k,v in plan.items() if k!="platform"}))
    (root / "manifest.json").write_text(json.dumps(plan), encoding="utf-8")
    return root, valid, learning


def test_formal_retry_agents_filters_and_full_denominator(tmp_path, formal):
    path = tmp_path / "history.db"
    run = imp.comparison(formal[0])
    assert imp.ingest(path, run, True)["insert_trials"] == 33
    assert not path.exists()
    assert imp.ingest(path, run)["interrupted"] == 1
    assert imp.ingest(path, run)["duplicate_trials"] == 33
    api = TestClient(create_app(path))
    response = api.get("/api/trials", params={"limit":1}).json()
    assert len(response["trials"]) == 1 and response["total"] == 33
    assert response["attempt_summary"] == {"valid":2,"invalid":1,"interrupted":1}
    assert sum(r["n"] for r in response["summary"]) == 32
    response = api.get("/api/trials", params={"circuit":imp.CIRCUITS["hybrid"],"condition":"control",
                                            "phase":"pre","validity":"valid","limit":1,"offset":1}).json()
    record = response["trials"][0]
    assert record["start_ts"] is None and record["end_ts"] is None and record["imported_at"] > 0
    assert record["agent"] == 1 and record["brain_seed"] == 600001 and record["attempt"] == 2
    assert record["metrics"]["start_x"] == .25 and response["groups"][0]["agents"] == 1
    assert response["groups"][0]["n"] == 8
    invalid = api.get("/api/trials", params={"validity":"invalid"}).json()
    assert invalid["total"] == 1 and invalid["summary"][0]["rate"] is None
    assert api.get("/api/trials",params={"validity":"interrupted"}).json()["attempt_summary"] == {"interrupted":1}


def test_modified_attempt_and_manifest_rejected(formal):
    root, nav, learn = formal
    p = nav / "trials.csv"
    original = p.read_bytes()
    p.write_bytes(original + b"\n")
    with pytest.raises(imp.ImportError, match="hashes"):
        imp.comparison(root)
    p.write_bytes(original)
    (learn / "weights.json").unlink()
    with pytest.raises(imp.ImportError, match="hashes"):
        imp.comparison(root)
    p = root / "manifest.json"
    p.write_text(p.read_text().replace("10000", "10005"))
    with pytest.raises(imp.ImportError, match="unapproved"):
        imp.comparison(root)


def test_formal_archive_requires_attempt_for_every_scheduled_unit(formal):
    root, _, _ = formal
    stopped = root / "units/nav-default-0-01-baseline/attempt-01"
    # An interrupted attempt is evidence. A missing directory is not.
    assert len(imp.comparison(root, archive_sha="a"*64).attempts) == 4
    stopped.rmdir()
    assert len(imp.comparison(root).attempts) == 3  # local snapshots may be partial
    with pytest.raises(imp.ImportError, match="missing scheduled"):
        imp.comparison(root, archive_sha="a"*64)


@pytest.mark.parametrize("preview", [True, False])
def test_archive_provenance_conflict(tmp_path, formal, preview):
    root, _, _ = formal
    path = tmp_path / "history.db"
    original = imp.comparison(root, archive_sha="a"*64)
    imp.ingest(path, original)
    assert imp.ingest(path, original, preview)["duplicate_attempts"] == 4
    for different in ("b"*64, None):
        with pytest.raises(imp.ImportError, match="experiment identity conflict"):
            imp.ingest(path, imp.comparison(root, archive_sha=different), preview)
    with sqlite3.connect(path) as con:
        assert con.execute("SELECT archive_sha256 FROM trial_runs").fetchall() == [("a"*64,)]


def test_existing_db_migration_csv_export_and_retention(tmp_path):
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as con:
        con.executescript(db.SCHEMA.split("CREATE TABLE IF NOT EXISTS trial_runs")[0] +
                          db.SCHEMA[db.SCHEMA.index("CREATE TABLE IF NOT EXISTS reliability"):])
        con.execute("INSERT INTO trials (start_ts,scenario,controller,outcome) VALUES (?,?,?,?)",
                    (10, "obstacles", "neural", "reached"))
    assert TestClient(create_app(path)).get("/api/trials").json()["total"] == 1
    csv_path = tmp_path / "results.csv"
    text = "trial,seed,scenario,controller,reached,lockstep_timeouts\n1,42,default,baseline,no,0\n2,43,default,baseline,yes,1\n"
    csv_path.write_text(text)
    run = imp.legacy(csv_path, "old-batch")
    assert imp.ingest(path, run, True)["insert_trials"] == 2
    assert tools.stats(path)["rows"].get("trial_runs") is None
    assert imp.ingest(path, run)["insert_trials"] == 2
    assert imp.ingest(path, run)["duplicate_trials"] == 2
    assert TestClient(create_app(path)).get("/api/trials").json()["total"] == 3
    with db.connect(path) as con:
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    csv_path.write_text(text.replace("43", "44"))
    with pytest.raises(imp.ImportError, match="experiment identity conflict"):
        imp.ingest(path, imp.legacy(csv_path, "old-batch"))
    csv_path.write_text(text.replace("43", "NaN"))
    with pytest.raises(ValueError):
        imp.legacy(csv_path, "new")
    tools.prune(path, 0)
    out = tools.export_csv(path, tmp_path / "export", since_s=0)
    assert out["trials"] == 0 and out["imported_trials"] == 2
    assert out["trial_attempts"] == 2 and out["trial_runs"] == 1


def test_conflict_rolls_back_other_attempts(tmp_path, formal):
    path = tmp_path / "roll.db"
    run = imp.comparison(formal[0])
    attempt = next(a for a in run.attempts if a.unit["id"] == "nav-default-0-00-baseline")
    run.attempts.remove(attempt)
    imp.ingest(path, run)
    conflicting = run.attempts[-1]
    conflicting.files = {"trials.csv": "modified"}
    run.attempts = [attempt, conflicting]
    with pytest.raises(imp.ImportError, match="attempt integrity conflict"):
        imp.ingest(path, run)
    assert tools.stats(path)["rows"]["trial_attempts"] == 3
    assert tools.stats(path)["rows"]["imported_trials"] == 32


def test_interrupted_fragments_stay_in_fingerprint_without_fabricating_rows(formal):
    root, _, _ = formal
    stopped = root / "units/nav-default-0-01-baseline/attempt-01"
    (stopped / "trials.csv").write_bytes(b"unterminated")
    (stopped / "reliability.jsonl").write_bytes(b'{"waits":')
    attempt = next(a for a in imp.comparison(root).attempts if a.validity == "interrupted")
    assert attempt.rows == [] and attempt.audits == []
    assert attempt.files["trials.csv"] == imp.digest(b"unterminated")
