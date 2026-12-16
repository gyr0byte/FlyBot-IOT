"use client";

import Link from "next/link";
import { useState } from "react";
import { Explorer } from "./Explorer";
import { Table, useHistory } from "./shared";
import "./research.css";

type RecordData = Record<string, any>;
const views = ["Overview", "Navigation", "Learning", "Primary tests", "Explorer"];
const controllers: Record<string, string> = {
  baseline: "Conventional baseline",
  designed: "Designed SNN",
  hybrid: "FlyWire hybrid",
};
const fmt = (x: number | null) => (x == null ? "—" : x.toFixed(3));
const colors: Record<string, string> = { baseline: "#87cfff", designed: "#6edbc2", hybrid: "#d0afff" };

function Overview({ d }: { d: RecordData }) {
  const counts = d.statuses;
  const stats = {
    "Scheduled units": d.scheduled.units,
    "Accepted units": counts.valid ?? 0,
    "Navigation trials": d.reliability.Navigation?.trials ?? 0,
    "Learning agents": d.learning.reduce((n: number, a: RecordData) => n + a.agents.length, 0),
    "Learning trials": d.reliability.Learning?.trials ?? 0,
    "Accepted trials": Object.values<RecordData>(d.reliability).reduce((n, a) => n + a.trials, 0),
  };
  return (
    <>
      <div className="grid overview">
        {Object.entries(stats).map(([label, value]) => (
          <div className="stat" key={label}>
            <div className="stat-label">{label}</div>
            <div className="stat-value">{value}</div>
          </div>
        ))}
      </div>
      <section className="card">
        <h2>Execution reliability</h2>
        <p>
          {d.attempted} of {d.scheduled.units} units attempted · {d.attempts} attempts · {counts.valid ?? 0} valid
          · {counts.invalid ?? 0} invalid · {counts.interrupted ?? 0} interrupted
        </p>
        <p>
          {(counts.valid ?? 0) - d.recovered} accepted on first attempt · {d.recovered} recovered from {d.retries}{" "}
          retries · {d.scheduled.trials} trials planned
        </p>
        <ul>
          {Object.entries<number>(d.reasons).map(([k, n]) => (
            <li key={k}>
              {k} × {n}
            </li>
          ))}
        </ul>
        <Table
          heads={[
            "Accepted lockstep trials",
            "Matched / waits",
            "Timeouts",
            "Messages lost",
            "Disconnects",
            "Free runs",
          ]}
          rows={Object.entries<RecordData>(d.reliability).map(([k, r]) => [
            k + " · " + r.trials,
            r.matched + " / " + r.waits,
            r.timeouts,
            r.messages_lost,
            r.disconnects,
            r.free_run_entries,
          ])}
        />
        <p>
          The matched count measures responses to lockstep waits. Timeouts here are communication failures,
          separate from behavioral non-arrivals. Each unit is one navigation trial or one learning agent with
          repeated trials. Only valid attempts contribute to behavior and lockstep totals. Live MQTT health is
          separate.
        </p>
      </section>
      <section className="card">
        <h2>Source and limits</h2>
        <p>{d.controllers.map((c: string) => controllers[c]).join(" · ")}</p>
        <p>
          Recorded revision <code>{d.revision}</code>
        </p>
        <p>
          {d.primary
            ? "Database and reproduced analysis match the configured private verification hashes."
            : "Private analysis verification unavailable."}{" "}
          Manifest checks establish internal consistency. The hybrid files actually loaded at runtime remain
          unverified.
        </p>
        <p>
          Absolute recording times unavailable. Frozen MQTT revision 10 predates application revision 11. These
          simulations do not validate physical firmware. Numerical publication and FlyWire redistribution remain
          uncleared.
        </p>
      </section>
    </>
  );
}

function Navigation({ rows }: { rows: RecordData[] }) {
  const [scenario, s] = useState(""),
    [controller, c] = useState("");
  const shown = rows.filter(
    (r) => (!scenario || scenario === r.scenario) && (!controller || controller === r.controller),
  );
  return (
    <section className="card">
      <h2>Arrival by scenario</h2>
      <div className="filters">
        <label>
          Scenario
          <select value={scenario} onChange={(e) => s(e.target.value)}>
            <option value="">All scenarios</option>
            {Array.from(new Set(rows.map((r) => r.scenario))).map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        </label>
        <label>
          Controller
          <select value={controller} onChange={(e) => c(e.target.value)}>
            <option value="">All controllers</option>
            {Object.entries(controllers).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p>Arrivals / accepted trials · 0–100% · Overall pools trials across scenarios.</p>
      {shown.map((r) => {
        const pct = ((100 * r.arrived) / r.n).toFixed(1) + "%";
        const label = r.arrived + " / " + r.n + " · " + pct;
        return (
          <div
            className="arrival"
            key={r.scenario + r.controller}
            title={label + " · " + (r.n - r.arrived) + " non-arrivals"}
          >
            <span>
              {r.scenario} · {controllers[r.controller]}
            </span>
            <div className="track">
              <div style={{ width: pct, background: colors[r.controller] }} />
            </div>
            <b>{label}</b>
          </div>
        );
      })}
      {!shown.length && <p>No matching trials.</p>}
      <h3>Mean per trial</h3>
      <Table
        heads={[
          "Scenario",
          "Controller",
          "n",
          "Collisions",
          "Path (m)",
          "Escapes",
          "Capped (s)",
          "Arrivals only (s)",
        ]}
        rows={shown.map((r) => [
          r.scenario,
          r.controller,
          r.n,
          fmt(r.collisions),
          fmt(r.path_length_m),
          fmt(r.escapes),
          fmt(r.capped_s),
          fmt(r.success_time_s),
        ])}
      />
      <p>
        Non-arrivals count at the scenario limit (default 60 s, others 90 s). Arrival-only means use the numerator
        above and may be biased by selection. Descriptive differences alone cannot establish superiority or
        equivalence.
      </p>
    </section>
  );
}

function Learning({ arms }: { arms: RecordData[] }) {
  const mean = (m: RecordData) => fmt(m.value) + " (n=" + m.n + ")";
  return (
    <>
      <section className="card">
        <h2>Preference by agent</h2>
        <p>
          PI = (lit − dark) / (lit + dark) among arrivals. No arrivals leaves PI undefined (—). Means use agents
          with defined values. Δ pairs post minus pre within each agent.
        </p>
        <Table
          heads={["Controller", "Condition", "Agents", "Pre PI", "Post PI", "Mean ΔPI"]}
          rows={arms.map((a) => [
            a.controller,
            a.condition,
            a.agents.length,
            mean(a.means.pre),
            mean(a.means.post),
            mean(a.means.change),
          ])}
        />
        <p>
          Increased non-arrival can accompany fewer lit arrivals. Inspect all three outcomes before interpreting
          preference. Behavioral changes alone cannot identify a neural mechanism.
        </p>
      </section>
      <div className="arms">
        {arms.map((a) => (
          <section className="card" key={a.controller + a.condition}>
            <h3>
              {controllers[a.controller]} · {a.condition.replace("_", " ")}
            </h3>
            <Table
              heads={["Phase", "Lit", "Dark", "Non-arrival"]}
              rows={["pre", "train", "post"].map((k) => [
                k,
                a.totals[k].lit,
                a.totals[k].dark,
                a.totals[k].timeout,
              ])}
            />
            <p>Individual ΔPI · {a.means.change.n} paired agents · one row per index</p>
            <div className="dots">
              {a.agents.map(
                (v: RecordData, i: number) =>
                  v.change != null && (
                    <i
                      key={i}
                      title={"Agent " + v.index + " · " + fmt(v.change)}
                      style={{ left: (v.change + 2) * 25 + "%", top: i * 3 + 3 }}
                    />
                  ),
              )}
            </div>
            <div className="top">
              <span>−2</span>
              <span>0</span>
              <span>+2</span>
            </div>
            <details>
              <summary>Agent pairs</summary>
              <Table
                heads={["Index", "Pre", "Post", "ΔPI"]}
                rows={a.agents.map((v: RecordData) => [v.index, fmt(v.pre), fmt(v.post), fmt(v.change)])}
              />
            </details>
          </section>
        ))}
      </div>
    </>
  );
}

function Primary({ tests }: { tests: RecordData[] | null }) {
  if (!tests)
    return <p role="status">Primary tests unavailable. Check the private analysis and snapshot identity.</p>;
  return (
    <section className="card">
      <h2>Frozen primary comparisons</h2>
      <p>
        Full experiment · scroll tables sideways on narrow screens · two-sided exact tests. Arrival effects are
        hybrid minus comparator risk differences. Punishment compares hybrid minus designed on mean ΔPI adjusted by
        subtracting each controller’s control change.
      </p>
      <Table
        heads={[
          "Contrast",
          "Matched / planned",
          "Effect",
          "95% interval",
          "Exact test",
          "Raw p",
          "Holm p",
          "Holm decision",
        ]}
        rows={tests.map((t) => [
          t.contrast,
          t.n + " / " + t.planned,
          fmt(t.estimate),
          t.ci95.map(fmt).join(" to "),
          t.contrast.endsWith("/pi") ? "Sign" : "McNemar",
          t.p.toPrecision(4),
          t.p_holm.toPrecision(4),
          t.p_holm <= 0.05 ? "Reject" : "Do not reject",
        ])}
      />
      <p>
        Matched navigation pairs or learning quadruples. Bootstrap intervals are pointwise. Decisions use Holm
        across seven tests at α = 0.05. Failure to reject does not establish equivalence.
      </p>
    </section>
  );
}

export default function Research() {
  const [name, select] = useState(""),
    [view, show] = useState("Overview");
  const { data: d, error } = useHistory("research" + (name ? "?experiment=" + encodeURIComponent(name) : ""));
  return (
    <main className="page research">
      <header className="top">
        <h1>FlyBot research</h1>
        <nav>
          <Link href="/">Live</Link>
          <Link href="/history">History</Link>
          <form method="post" action="/api/logout">
            <button className="link">Sign out</button>
          </form>
        </nav>
      </header>
      {!d ? (
        <p role="status">
          {error ? "Research unavailable. Check the history API or sign in again." : "Loading experiment…"}
        </p>
      ) : !d.experiments.length ? (
        <p>No formal experiments imported.</p>
      ) : (
        <>
          <div className="filters">
            <label>
              Experiment
              <select value={d.experiment} onChange={(e) => select(e.target.value)}>
                {d.experiments.map((x: string) => (
                  <option key={x}>{x}</option>
                ))}
              </select>
            </label>
            <strong>{d.source} · simulation</strong>
          </div>
          <div className="views">
            {views.map((x) => (
              <button key={x} aria-pressed={view === x} onClick={() => show(x)}>
                {x}
              </button>
            ))}
          </div>
          {view === "Overview" && <Overview d={d} />}
          {view === "Navigation" && <Navigation rows={d.navigation} />}
          {view === "Learning" &&
            (d.learning.length ? <Learning arms={d.learning} /> : <p>No accepted agents.</p>)}
          {view === "Primary tests" && <Primary tests={d.primary} />}
          {view === "Explorer" && <Explorer experiment={d.experiment} />}
        </>
      )}
    </main>
  );
}
