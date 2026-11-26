import { useState } from "react";
import type { ChatApiClient } from "../api/client";
import type { ChartData, DashboardSummary } from "../types";

/** "Add to dashboard" under a chart in an answer. The tile keeps what the chart shows (measure, grouping, client),
 * not its dates: on the dashboard it follows the dashboard's date range. */
export function AddToDashboard({ client, chart }: { client: ChatApiClient; chart: ChartData }) {
  const [state, setState] = useState<"idle" | "loading" | "choose" | "saving" | "done" | "denied">("idle");
  const [dashboards, setDashboards] = useState<DashboardSummary[]>([]);
  const [target, setTarget] = useState("");
  const [message, setMessage] = useState<string | null>(null);

  const open = async () => {
    setState("loading");
    setMessage(null);
    try {
      const r = await client.listDashboards();
      if (!r.can_edit) {
        setState("denied");
        return;
      }
      setDashboards(r.dashboards);
      setTarget(r.dashboards[0]?.dashboard_id ?? "__new__");
      setState("choose");
    } catch (e) {
      setMessage((e as Error).message || "Couldn't load your dashboards.");
      setState("idle");
    }
  };

  const add = async () => {
    setState("saving");
    setMessage(null);
    try {
      const spec = { ...chart.spec, title: chart.spec.title ?? chart.title };
      let id = target;
      let name = dashboards.find((d) => d.dashboard_id === target)?.name ?? "";
      if (target === "__new__") {
        const d = await client.createDashboard("My dashboard");
        id = d.dashboard_id;
        name = d.name;
      }
      await client.addDashboardTile(id, spec);
      setMessage(`Added to “${name}”. There it follows the dashboard's date range.`);
      setState("done");
    } catch (e) {
      setMessage((e as Error).message || "Couldn't add the chart.");
      setState("choose");
    }
  };

  if (state === "denied") return <span className="aos-muted">Only planners and admins can change dashboards.</span>;
  if (state === "done") return <span className="aos-ok-inline" role="status">{message}</span>;
  if (state === "idle" || state === "loading")
    return (
      <>
        <button type="button" className="aos-btn aos-btn--link" onClick={open} disabled={state === "loading"}>
          Add to dashboard
        </button>
        {message && <span className="aos-error">{message}</span>}
      </>
    );
  return (
    <span className="aos-pin">
      <select aria-label="Dashboard to add the chart to" value={target} onChange={(e) => setTarget(e.target.value)}>
        {dashboards.map((d) => (
          <option key={d.dashboard_id} value={d.dashboard_id}>
            {d.name}
          </option>
        ))}
        <option value="__new__">New dashboard</option>
      </select>
      <button type="button" className="aos-btn" onClick={add} disabled={state === "saving"}>
        Add
      </button>
      <button type="button" className="aos-btn aos-btn--link" onClick={() => setState("idle")}>
        Cancel
      </button>
      {message && <span className="aos-error">{message}</span>}
    </span>
  );
}
