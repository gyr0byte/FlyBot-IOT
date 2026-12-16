import { useState } from "react";
import { Table, useHistory } from "./shared";

const choices: Record<string, string[]> = {
  validity: ["valid", "invalid", "interrupted", "unverified"],
  controller: ["baseline", "designed", "hybrid"],
  scenario: ["default", "obstacles", "two_sources", "learning"],
  condition: ["control", "reward_lit", "punish_lit"],
  phase: ["pre", "train", "post"],
  outcome: ["reached", "timeout"],
};

export function Explorer({ experiment }: { experiment: string }) {
  const [filters, set] = useState<Record<string, string>>({});
  const [offset, page] = useState(0);
  const [source, scope] = useState("formal");
  function change(next: Record<string, string>) {
    page(0);
    set(Object.fromEntries(Object.entries(next).filter(([, v]) => v)));
  }
  const params = new URLSearchParams({ ...filters, source_type: source, limit: "20", offset: String(offset) });
  if (source === "formal") params.set("experiment", experiment);
  const { data, error } = useHistory("trials?" + params);
  const attempts = data ? Object.values<number>(data.attempt_summary).reduce((a, b) => a + b, 0) : 0;
  return (
    <section className="card">
      <h2>Trials and attempts</h2>
      <p>
        Formal uses the selected experiment. Other sources browse separate imports across experiments. Phase and
        outcome require a matching trial. Pages follow import order, not recording time.
      </p>
      <div className="filters">
        <label>
          Source
          <select
            value={source}
            onChange={(e) => {
              scope(e.target.value);
              change({});
            }}
          >
            {["formal", "commissioning", "historical", "recorded"].map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        </label>
        {Object.entries(choices).map(([k, items]) => (
          <label key={k}>
            {k}
            <select value={filters[k] ?? ""} onChange={(e) => change({ ...filters, [k]: e.target.value })}>
              <option value="">Any</option>
              {items.map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </label>
        ))}
        <label>
          Unit
          <input
            maxLength={96}
            value={filters.unit ?? ""}
            onChange={(e) => change({ ...filters, unit: e.target.value })}
          />
        </label>
        <label>
          Agent index
          <input
            type="number"
            min="0"
            value={filters.agent ?? ""}
            onChange={(e) => change({ ...filters, agent: e.target.value })}
          />
        </label>
        <button onClick={() => change({})}>Clear filters</button>
      </div>
      {!data ? (
        <p role="status">{error ? "Trial query unavailable. Check filters or retry." : "Loading records…"}</p>
      ) : (
        <>
          <div className="filters">
            <button disabled={!offset} onClick={() => page(offset - 20)}>
              Previous
            </button>
            <span role="status">
              Page {offset / 20 + 1} · {attempts} attempts · {data.total} {data.total === 1 ? "trial" : "trials"}
            </span>
            <button disabled={offset + 20 >= Math.max(attempts, data.total)} onClick={() => page(offset + 20)}>
              Next
            </button>
          </div>
          {filters.experiment && <p>Selected import · {filters.experiment}</p>}
          <h3>Attempts · select a unit to see all its attempts and trials</h3>
          {data.attempts.length ? (
            <Table
              heads={["Experiment", "Unit", "Attempt", "Validity", "Reason", "Agent", "Seed"]}
              rows={data.attempts.map((a: Record<string, any>) => [
                a.experiment,
                <button
                  className="link"
                  onClick={() =>
                    change({ unit: a.unit, ...(source === "formal" ? {} : { experiment: a.experiment }) })
                  }
                >
                  {a.unit}
                </button>,
                a.attempt,
                a.validity,
                a.reason,
                a.agent,
                a.brain_seed,
              ])}
            />
          ) : (
            <p>No attempts on this page.</p>
          )}
          <h3>Trials</h3>
          {data.trials.length ? (
            <Table
              heads={[
                "Experiment",
                "Unit",
                "Attempt",
                "Validity",
                "Trial",
                "Controller",
                "Phase",
                "Outcome",
                "Details",
              ]}
              rows={data.trials.map((t: Record<string, any>) => [
                t.experiment,
                t.unit,
                t.attempt,
                t.validity,
                t.trial,
                t.controller,
                t.phase,
                t.outcome,
                <details key={t.id}>
                  <summary>Inspect</summary>
                  <p>
                    {t.scenario} · {t.condition} · agent {t.agent ?? "—"} · brain seed {t.brain_seed ?? "—"}
                  </p>
                  {Object.entries(t.metrics ?? {})
                    .filter(([, v]) => v != null && typeof v !== "object")
                    .map(([k, v]) => (
                      <div key={k}>
                        {k} = {String(v)}
                      </div>
                    ))}
                </details>,
              ])}
            />
          ) : (
            <p>No trials on this page.</p>
          )}
        </>
      )}
    </section>
  );
}
