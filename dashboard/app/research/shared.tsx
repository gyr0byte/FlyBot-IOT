import { useEffect, useState, type ReactNode } from "react";
type RecordData = Record<string, any>;
export function useHistory(path: string): { data?: RecordData; error?: boolean } {
  const [result, set] = useState<{ path: string; data?: RecordData; error?: boolean }>();
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/history/" + path, { signal: controller.signal, cache: "no-store" })
      .then(async (r) => {
        if (!r.ok) throw Error();
        const data = await r.json();
        if (
          path.startsWith("research")
            ? !Array.isArray(data.experiments) ||
              (data.experiments.length &&
                (!data.experiment ||
                  !data.scheduled ||
                  !data.statuses ||
                  !Array.isArray(data.navigation) ||
                  !Array.isArray(data.learning) ||
                  !data.reliability))
            : !Array.isArray(data.trials) || !Array.isArray(data.attempts) || !data.attempt_summary
        )
          throw Error();
        if (!controller.signal.aborted) set({ path, data });
      })
      .catch(() => {
        if (!controller.signal.aborted) set({ path, error: true });
      });
    return () => controller.abort();
  }, [path]);
  return result?.path === path ? result : {};
}

export function Table({ heads, rows }: { heads: string[]; rows: ReactNode[][] }) {
  return (
    <div className="scroll" tabIndex={0} role="region" aria-label={heads.join(", ")}>
      <table>
        <thead>
          <tr>
            {heads.map((h) => (
              <th scope="col" key={h}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {row.map((v, j) => (
                <td key={j}>{v ?? "—"}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
