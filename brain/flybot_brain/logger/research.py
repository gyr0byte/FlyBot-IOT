"""Descriptive summaries for approved formal imports only."""
import hashlib
import json
import math
import os
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from . import db


CONTRASTS = [f"{scene}/hybrid-{other}" for scene in ("default", "obstacles", "two_sources")
             for other in ("baseline", "designed")] + ["punish_lit/hybrid-designed/pi"]


def checked_tests(tests):
    if set(tests) != set(CONTRASTS):
        return None
    rows = []
    for name in CONTRASTS:
        test = tests[name]
        low, high = test["ci95"]
        if not all(type(v) in (int, float) and math.isfinite(v)
                   for v in (low, high, test["estimate"], test["p"], test["p_holm"])):
            return None
        if low > high or not 0 <= test["p"] <= test["p_holm"] <= 1:
            return None
        counts = {k: test[k] for k in ("n", "planned", "positive", "negative", "ties")}
        if not all(type(v) is int and v >= 0 for v in counts.values()):
            return None
        if test["n"] > test["planned"] or test["n"] != test["positive"] + test["negative"] + test["ties"]:
            return None
        rows.append(dict(contrast=name, ci95=[low, high], estimate=test["estimate"],
                         p=test["p"], p_holm=test["p_holm"], **counts))
    return rows


def primary(path, run):
    """Operator pins the private, single-experiment snapshot and its reproduced analysis."""
    if not os.getenv("RESEARCH_ANALYSIS") or run["experiment"] != os.getenv("RESEARCH_EXPERIMENT"):
        return None
    try:
        wal = Path(str(path) + "-wal")
        if wal.exists() and wal.stat().st_size:
            return None
        with Path(path).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != os.getenv("RESEARCH_DB_SHA256"):
                return None
        data = Path(os.environ["RESEARCH_ANALYSIS"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != os.getenv("RESEARCH_ANALYSIS_SHA256"):
            return None
        tests = json.loads(data)["primary"]
        return checked_tests(tests)
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        pass
    return None


def navigation(scenario, controller, rows):
    times = [m["time_to_source_s"] for m in rows if m["reached"] == "yes"]
    capped = [m["time_to_source_s"] if m["reached"] == "yes" else
              (60 if m["scenario"] == "default" else 90) for m in rows]
    return dict(scenario=scenario, controller=controller, n=len(rows), arrived=len(times),
                success_time_s=mean(times) if times else None, capped_s=mean(capped),
                **{key: mean(m[key] for m in rows) for key in ("collisions", "path_length_m", "escapes")})


def preference(counts):
    lit, dark = counts["lit"], counts["dark"]
    return (lit-dark)/(lit+dark) if lit+dark else None


def learning(controller, condition, agents):
    pairs = []
    totals = {}
    for phase in ("pre", "train", "post"):
        counts = sum((a[phase] for a in agents.values()), Counter())
        totals[phase] = {k: counts[k] for k in ("lit", "dark", "timeout")}
    for index, phases in sorted(agents.items()):
        pre, post = preference(phases["pre"]), preference(phases["post"])
        change = None if pre is None or post is None else post-pre
        pairs.append(dict(index=index, pre=pre, post=post, change=change))
    means = {}
    for key in ("pre", "post", "change"):
        values = [a[key] for a in pairs if a[key] is not None]
        means[key] = dict(n=len(values), value=mean(values) if values else None)
    return dict(controller=controller, condition=condition, agents=pairs, totals=totals, means=means)


def research(con, path, experiment):
    if "trial_runs" not in db.existing_tables(con):
        return {"experiments": []}
    names = [r[0] for r in con.execute(
        "SELECT experiment FROM trial_runs WHERE source_type='formal' ORDER BY experiment LIMIT 100")]
    if not names or experiment is not None and experiment not in names:
        return {"experiments": names}
    run = con.execute("SELECT experiment,source_type,source_commit,manifest FROM trial_runs WHERE experiment=?",
                      (experiment or names[0],)).fetchone()
    plan = json.loads(run["manifest"])
    args = (run["experiment"],)
    attempts = list(con.execute("SELECT unit,attempt,validity,reason FROM trial_attempts WHERE experiment=?", args))
    statuses = Counter(a["validity"] for a in attempts)
    reasons = Counter(a["reason"] or "unspecified" for a in attempts if a["validity"] != "valid")
    nav = defaultdict(list)
    arms = defaultdict(lambda: defaultdict(lambda: defaultdict(Counter)))
    reliability = defaultdict(Counter)
    for row in con.execute("""
        SELECT a.scenario,a.controller,a.condition,a.agent,t.metrics,t.phase
        FROM trial_attempts a JOIN imported_trials t ON a.id=t.attempt_id
        WHERE a.experiment=? AND a.validity='valid' ORDER BY a.id,t.trial""", args):
        m = json.loads(row["metrics"])
        ctrl = row["controller"]
        if row["agent"] is None:
            nav[row["scenario"], ctrl].append(m)
            nav["Overall", ctrl].append(m)
            group = "Navigation"
        else:
            phases = arms[ctrl, row["condition"]][row["agent"]]
            phases[row["phase"]][m["reached_label"] or "timeout"] += 1
            group = "Learning"
        reliability[group]["trials"] += 1
        for key in ("matched", "waits", "timeouts", "messages_lost", "disconnects", "free_run_entries"):
            reliability[group][key] += m["reliability"][key]
    retries = [a for a in attempts if a["attempt"] > 1]
    return dict(experiments=names, experiment=run["experiment"], source=run["source_type"],
                revision=run["source_commit"], scheduled=plan["counts"], attempts=len(attempts),
                attempted=len({a["unit"] for a in attempts}), statuses=statuses, reasons=reasons,
                retries=len(retries), recovered=sum(a["validity"] == "valid" for a in retries),
                reliability=reliability, controllers=sorted({u["controller"] for u in plan["units_in_execution_order"]}),
                navigation=[navigation(*k, v) for k, v in sorted(nav.items())],
                learning=[learning(*k, v) for k, v in sorted(arms.items())],
                primary=primary(path, run))
