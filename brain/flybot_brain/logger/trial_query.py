"""Dashboard trial summaries and detail pages over timestamped and imported records."""
import json

from . import db

FILTERS = ("experiment", "scenario", "controller", "circuit", "condition", "phase",
           "source_type", "validity", "outcome", "unit", "agent")
OLD = """SELECT id,start_ts,end_ts,scenario,start_position,controller,outcome,notes,
    NULL AS experiment,NULL AS circuit,NULL AS condition,NULL AS phase,'recorded' AS source_type,
    'unverified' AS validity,NULL AS agent,NULL AS unit,NULL AS attempt,NULL AS trial,
    NULL AS brain_seed,NULL AS imported_at,NULL AS source_commit,NULL AS manifest_sha256,NULL AS metrics
    FROM trials"""
NEW = """SELECT t.id,NULL,NULL,a.scenario,NULL,a.controller,t.outcome,NULL,a.experiment,a.circuit,
    a.condition,t.phase,r.source_type,a.validity,a.agent,a.unit,a.attempt,t.trial,a.brain_seed,
    r.imported_at,r.source_commit,r.manifest_sha256,t.metrics
    FROM imported_trials t JOIN trial_attempts a ON a.id=t.attempt_id
    JOIN trial_runs r ON r.experiment=a.experiment"""
BEHAVIOR = "validity IN ('valid','unverified')"
SUCCESS = "outcome IN ('reached','success','yes')"
GROUP = "experiment,scenario,controller,circuit,condition,phase,source_type"


def where(filters):
    names = [k for k in FILTERS if filters.get(k) is not None]
    return (" WHERE " + " AND ".join(k + "=?" for k in names) if names else ""), [filters[k] for k in names]


def read_trials(con, limit, offset, filters):
    has_imports = "trial_runs" in db.existing_tables(con)
    cte = "WITH records AS (" + OLD + (" UNION ALL " + NEW if has_imports else "") + ") "
    clause, args = where(filters)
    selected = " FROM records" + clause
    total = con.execute(cte + "SELECT COUNT(*)" + selected, args).fetchone()[0]
    rows = [dict(r) for r in con.execute(cte + "SELECT *" + selected +
            " ORDER BY COALESCE(start_ts, imported_at) DESC,source_type,id DESC LIMIT ? OFFSET ?",
            [*args, limit, offset])]
    for r in rows:
        if r["metrics"]:
            r["metrics"] = json.loads(r["metrics"])
    tallies = f"""COUNT(CASE WHEN {BEHAVIOR} THEN 1 END) AS n,
        COUNT(CASE WHEN {BEHAVIOR} AND {SUCCESS} THEN 1 END) AS success"""
    summary = [dict(r) for r in con.execute(cte + "SELECT scenario,controller," + tallies +
               selected + " GROUP BY scenario,controller ORDER BY scenario,controller", args)]
    groups = [dict(r) for r in con.execute(cte + f"""SELECT {GROUP},{tallies},
        COUNT(*) AS rows,COUNT(DISTINCT CASE WHEN validity='valid' THEN agent END) AS agents
        """ + selected + f" GROUP BY {GROUP} ORDER BY {GROUP}", args)]
    for result in (groups, summary):
        for r in result:
            r["rate"] = round(r["success"]/r["n"], 3) if r["n"] else None
    attempt_summary = {}
    attempts = []
    if has_imports:
        attempts_cte = """WITH records AS (
            SELECT a.id,a.experiment,a.unit,a.attempt,a.validity,a.scenario,a.controller,a.circuit,a.agent,
                   a.condition,a.brain_seed,a.reason,r.source_type
            FROM trial_attempts a JOIN trial_runs r ON r.experiment=a.experiment) """
        a_clause, a_args = where({k: v for k, v in filters.items() if k not in ("phase", "outcome")})
        trial_fields = [k for k in ("phase", "outcome") if filters.get(k) is not None]
        if trial_fields:
            tests = " AND ".join("t." + k + "=?" for k in trial_fields)
            a_clause += (" AND " if a_clause else " WHERE ") + (
                "EXISTS (SELECT 1 FROM imported_trials t WHERE t.attempt_id=records.id AND " + tests + ")")
            a_args.extend(filters[k] for k in trial_fields)
        attempt_summary = dict(con.execute(attempts_cte + "SELECT validity, COUNT(*) FROM records" +
                                           a_clause + " GROUP BY validity", a_args))
        attempts = [dict(r) for r in con.execute(attempts_cte + "SELECT * FROM records" + a_clause +
                    " ORDER BY id DESC LIMIT ? OFFSET ?", [*a_args, limit, offset])]
    return dict(trials=rows, summary=summary, groups=groups, total=total, limit=limit, offset=offset,
                attempt_summary=attempt_summary, attempts=attempts)
