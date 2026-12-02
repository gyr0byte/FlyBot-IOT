"""Predeclared Phase 5.13C analysis on matched trials and matched agents."""
from __future__ import annotations

from collections import Counter
from statistics import fmean

import numpy as np

from .learning import sign_test

ANALYSIS = dict(bootstrap_seed=51303, bootstrap_resamples=10000, confidence=0.95,
                alpha=0.05, multiplicity="Holm across six arrival contrasts and one punishment contrast")


def mean(values):
    values = [v for v in values if v is not None]
    return fmean(values) if values else None


def paired_effect(strata, planned):
    """Percentile CI for the mean paired contrast, resampling within blocks/sides."""
    groups = [np.asarray(s, dtype=float) for s in strata if s]
    values = np.concatenate(groups) if groups else np.empty(0)
    n = len(values)
    pos, neg = int(sum(values > 1e-12)), int(sum(values < -1e-12))
    result = dict(planned=planned, n=n, positive=pos, negative=neg, ties=n-pos-neg,
                  estimate=None, ci95=None, p=None)
    if n:
        rng = np.random.default_rng(ANALYSIS["bootstrap_seed"])
        boot = sum(rng.choice(g, size=(ANALYSIS["bootstrap_resamples"], len(g))).sum(axis=1)
                   for g in groups) / n
        interval = np.quantile(boot, [0.025, 0.975]).tolist() if n >= 2 else None
        result.update(estimate=float(values.mean()), ci95=interval, p=sign_test(pos, neg))
    return result


def holm(primary):
    """Keep unestimable contrasts in the planned family size."""
    ordered = sorted((r for r in primary.values() if r["p"] is not None), key=lambda r: r["p"])
    adjusted = 0.0
    for rank, result in enumerate(ordered):
        adjusted = max(adjusted, min(1.0, (len(primary)-rank)*result["p"]))
        result["p_holm"] = adjusted


def learning_change(result, endpoint):
    pre, post = (result["phases"][phase] for phase in ("pre", "post"))
    if endpoint == "pi":
        return None if pre["pi"] is None or post["pi"] is None else post["pi"]-pre["pi"]
    if endpoint == "approach":
        return pre["timeout"]/pre["n"] - post["timeout"]/post["n"]
    return post[endpoint]/post["n"] - pre[endpoint]/pre["n"]


def capped_time(row, cap):
    return row["time_to_source_s"] if row["reached"] == "yes" else cap


def analyze(records):
    units = {}
    failures = Counter()
    exhausted = []
    for unit, attempts in records:
        group = (unit["kind"], unit["scenario"], unit["controller"], unit.get("condition", ""))
        for attempt in attempts:
            if attempt["status"] != "complete":
                failures[attempt["reason"]] += 1
        if attempts and attempts[-1]["status"] == "complete":
            units.setdefault(group, {})[(unit.get("block", 0), unit["index"])] = attempts[-1]
        else:
            exhausted.append(unit["id"])

    primary, secondary = {}, {}
    for scenario, cap in (("default", 60), ("obstacles", 90), ("two_sources", 90)):
        groups = {ctl: {i: r["navigation"] for i, r in units.get(("nav", scenario, ctl, ""), {}).items()}
                  for ctl in ("baseline", "designed", "hybrid")}
        hybrid = groups["hybrid"]
        for ctl in ("baseline", "designed"):
            other = groups[ctl]
            matched = sorted(hybrid.keys() & other.keys())
            strata = [[int(hybrid[k]["reached"] == "yes") - int(other[k]["reached"] == "yes")
                       for k in matched if k[0] == block] for block in range(3)]
            primary[f"{scenario}/hybrid-{ctl}"] = paired_effect(strata, 150)
            secondary[f"{scenario}/hybrid-{ctl}"] = {
                f"paired_{field}_difference": mean(hybrid[k][field]-other[k][field] for k in matched)
                for field in ("path_length_m", "collisions", "escapes")}
            secondary[f"{scenario}/hybrid-{ctl}"]["paired_capped_time_difference_s"] = mean(
                capped_time(hybrid[k], cap)-capped_time(other[k], cap) for k in matched)
        for ctl, rows in groups.items():
            times = [r["time_to_source_s"] for r in rows.values() if r["reached"] == "yes"]
            secondary[f"{scenario}/{ctl}"] = dict(n=len(rows), arrived=len(times), arrival_time_s=mean(times),
                                                  capped_time_s=mean(capped_time(r, cap) for r in rows.values()))

    for condition in ("punish_lit", "reward_lit"):
        circuits = ("hybrid", "designed")
        arms = [units.get(("learn", "learning", ctl, cond), {})
                for ctl in circuits for cond in (condition, "control")]
        matched = sorted(set.intersection(*(set(arm) for arm in arms)))
        for endpoint in ("pi", "lit", "dark", "approach"):
            strata = [[], []]
            for k in matched:
                changes = [learning_change(arm[k], endpoint) for arm in arms]
                if None not in changes:
                    a, b, c, d = changes
                    strata[k[1] % 2].append((a-b)-(c-d))
            target = primary if condition == "punish_lit" and endpoint == "pi" else secondary
            target[f"{condition}/hybrid-designed/{endpoint}"] = paired_effect(strata, 30)
    for (_, _, ctl, condition), agents in units.items():
        if not condition:
            continue
        group = {}
        for phase in ("pre", "train", "post"):
            phases = [agent["phases"][phase] for agent in agents.values()]
            group[phase] = dict(n=len(phases), pi_defined=sum(p["pi"] is not None for p in phases),
                                pi=mean(p["pi"] for p in phases),
                                approach=mean(1-p["timeout"]/p["n"] for p in phases),
                                **{metric: mean(p[metric]/p["n"] for p in phases)
                                   for metric in ("lit", "dark", "timeout", "rewards")})
        group["changes"] = {endpoint: mean(learning_change(agent, endpoint) for agent in agents.values())
                            for endpoint in ("pi", "lit", "dark", "approach")}
        group["pi_change_defined"] = sum(learning_change(agent, "pi") is not None for agent in agents.values())
        weights = {}
        for agent in agents.values():
            for compartment, data in agent.get("compartment_weights", {}).items():
                weights.setdefault(compartment, []).append(data)
        group["compartment_weights"] = {
            compartment: {"agents": len(rows), **{metric: mean(r[metric] for r in rows) for metric in rows[0]}}
            for compartment, rows in weights.items()}
        secondary[f"{ctl}/{condition}"] = group
    holm(primary)
    return dict(primary=primary, secondary_exploratory=secondary,
                infrastructure_attempts_by_reason=failures, infrastructure_invalid_units=exhausted)
