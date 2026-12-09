import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import type { ChatApiClient } from "../api/client";
import type {
  Breakdown,
  CatalogueField,
  ChartData,
  ChartGroup,
  ChartKind,
  ChartMetric,
  ChartSpec,
  Dashboard,
  DashboardFilters,
  DashboardSummary,
  DataClient,
  RangePreset,
  Tile,
} from "../types";
import { ChartCard, METRIC_LABELS } from "./charts/Chart";
import { formatRange } from "./charts/format";

export interface DashboardsPageProps {
  client: ChatApiClient;
}

const PRESETS: [RangePreset, string][] = [
  ["last_7_days", "Last 7 days"],
  ["last_30_days", "Last 30 days"],
  ["last_90_days", "Last 90 days"],
  ["this_month", "This month"],
  ["last_month", "Last month"],
  ["all", "All dates"],
  ["custom", "Custom dates"],
];
const KINDS: [ChartKind, string][] = [
  ["number", "Number"],
  ["line", "Trend line"],
  ["bar", "Bar chart"],
  ["table", "Table"],
];
const TIME_GROUPS: [ChartGroup, string][] = [
  ["auto", "Best fit"],
  ["day", "Day"],
  ["week", "Week"],
  ["month", "Month"],
];
const CATEGORY_GROUPS: [ChartGroup, string][] = [
  ["campaign", "Campaign"],
  ["client", "Client"],
  ["platform", "Platform"],
];

const errorText = (e: unknown, fallback: string) => (e instanceof Error && e.message ? e.message : fallback);
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** Saved dashboards: one filter row (dates, client) above tiles that all follow it. */
export function DashboardsPage({ client }: DashboardsPageProps) {
  const [list, setList] = useState<DashboardSummary[] | null>(null);
  const [canEdit, setCanEdit] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [dash, setDash] = useState<Dashboard | null>(null);
  const [filters, setFilters] = useState<DashboardFilters | null>(null);
  const [clients, setClients] = useState<DataClient[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [naming, setNaming] = useState<"new" | "rename" | null>(null);
  const [name, setName] = useState("");

  const loadList = useCallback(async (select?: string) => {
    try {
      const r = await client.listDashboards();
      setList(r.dashboards);
      setCanEdit(r.can_edit);
      setSelected((cur) => select ?? (cur && r.dashboards.some((d) => d.dashboard_id === cur) ? cur : r.dashboards[0]?.dashboard_id ?? null));
    } catch (e) {
      setError(errorText(e, "Couldn't load your dashboards."));
    }
  }, [client]);

  useEffect(() => {
    void loadList();
    client.listDataClients().then(setClients).catch(() => undefined);
  }, [client, loadList]);

  useEffect(() => {
    if (!selected) {
      setDash(null);
      return;
    }
    let live = true;
    client
      .getDashboard(selected)
      .then((d) => {
        if (!live) return;
        setDash(d);
        setFilters(d.filters);
      })
      .catch((e) => live && setError(errorText(e, "Couldn't open the dashboard.")));
    return () => {
      live = false;
    };
  }, [client, selected]);

  const run = async (fn: () => Promise<void>, fallback: string) => {
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(errorText(e, fallback));
    }
  };

  const create = (starter: boolean, title: string) =>
    run(async () => {
      const d = await client.createDashboard(title, starter);
      setNaming(null);
      await loadList(d.dashboard_id);
    }, "Couldn't create the dashboard.");

  const saveTiles = (tiles: Tile[]) =>
    run(async () => {
      if (!dash) return;
      setDash({ ...dash, tiles });
      setDash(await client.updateDashboard(dash.dashboard_id, { tiles }));
    }, "Couldn't save the change.");

  const onName = (e: FormEvent) => {
    e.preventDefault();
    const n = name.trim();
    if (!n) return;
    if (naming === "new") void create(false, n);
    else if (dash)
      void run(async () => {
        setDash(await client.updateDashboard(dash.dashboard_id, { name: n }));
        setNaming(null);
        await loadList(dash.dashboard_id);
      }, "Couldn't rename the dashboard.");
  };

  const remove = () =>
    dash &&
    window.confirm(`Delete the dashboard “${dash.name}”? The data itself isn't affected.`) &&
    void run(async () => {
      await client.deleteDashboard(dash.dashboard_id);
      setSelected(null);
      await loadList();
    }, "Couldn't delete the dashboard.");

  if (list === null) return <div className="aos-billing aos-dash">{error ? <p className="aos-error" role="alert">{error}</p> : <p>Loading…</p>}</div>;

  return (
    <div className="aos-billing aos-dash">
      <h2>Dashboards</h2>
      {error && (
        <p className="aos-error" role="alert">
          {error}
        </p>
      )}
      {list.length === 0 ? (
        <section className="aos-empty">
          <p>No dashboards yet. A dashboard shows your campaign data from the Data tab as numbers, trends and charts.</p>
          {canEdit ? (
            <div className="aos-row">
              <button type="button" className="aos-btn aos-btn--primary" onClick={() => void create(true, "Overview")}>
                Create the starter dashboard
              </button>
              <button type="button" className="aos-btn" onClick={() => void create(false, "My dashboard")}>
                Start an empty one
              </button>
            </div>
          ) : (
            <p className="aos-muted">A planner or admin in your organisation can create one.</p>
          )}
        </section>
      ) : (
        <>
          <div className="aos-dash__bar">
            {list.length > 1 ? (
              <label>
                <span className="aos-sr-only">Dashboard</span>
                <select value={selected ?? ""} onChange={(e) => setSelected(e.target.value)} aria-label="Dashboard">
                  {list.map((d) => (
                    <option key={d.dashboard_id} value={d.dashboard_id}>
                      {d.name}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <strong>{dash?.name ?? list[0].name}</strong>
            )}
            {canEdit && naming === null && (
              <>
                <button type="button" className="aos-btn" onClick={() => (setNaming("new"), setName(""))}>
                  New dashboard
                </button>
                {dash && (
                  <>
                    <button type="button" className="aos-btn aos-btn--link" onClick={() => (setNaming("rename"), setName(dash.name))}>
                      Rename
                    </button>
                    <button type="button" className="aos-btn aos-btn--link aos-danger-text" onClick={remove}>
                      Delete
                    </button>
                  </>
                )}
              </>
            )}
            {naming && (
              <form className="aos-row" onSubmit={onName}>
                <input
                  aria-label={naming === "new" ? "New dashboard name" : "Dashboard name"}
                  value={name}
                  maxLength={120}
                  onChange={(e) => setName(e.target.value)}
                  autoFocus
                />
                <button type="submit" className="aos-btn aos-btn--primary">
                  {naming === "new" ? "Create" : "Save"}
                </button>
                <button type="button" className="aos-btn" onClick={() => setNaming(null)}>
                  Cancel
                </button>
              </form>
            )}
          </div>
          {dash && filters && (
            <DashboardView
              key={dash.dashboard_id}
              client={client}
              dash={dash}
              filters={filters}
              setFilters={setFilters}
              clients={clients}
              canEdit={canEdit}
              onTiles={saveTiles}
              onAdded={setDash}
              onSaveFilters={() =>
                run(async () => setDash(await client.updateDashboard(dash.dashboard_id, { filters })), "Couldn't save the filters.")
              }
              onError={setError}
            />
          )}
        </>
      )}
    </div>
  );
}

interface ViewProps {
  client: ChatApiClient;
  dash: Dashboard;
  filters: DashboardFilters;
  setFilters: (f: DashboardFilters) => void;
  clients: DataClient[];
  canEdit: boolean;
  onTiles: (tiles: Tile[]) => void;
  onAdded: (d: Dashboard) => void;
  onSaveFilters: () => void;
  onError: (msg: string) => void;
}

function DashboardView({ client, dash, filters, setFilters, clients, canEdit, onTiles, onAdded, onSaveFilters, onError }: ViewProps) {
  // Custom dates apply once both are filled in and in order.
  const [draft, setDraft] = useState({ from: filters.range.date_from ?? "", to: filters.range.date_to ?? "" });
  // The dates the tiles actually cover (presets are worked out on the server in the organisation's time zone).
  const [shown, setShown] = useState<string | null>(null);
  const setPreset = (preset: RangePreset) => {
    if (preset !== "custom") setFilters({ ...filters, range: { preset } });
    else if (draft.from && draft.to && draft.from <= draft.to)
      setFilters({ ...filters, range: { preset, date_from: draft.from, date_to: draft.to } });
    else setFilters({ ...filters, range: { ...filters.range, preset } });
  };
  const setDates = (from: string, to: string) => {
    setDraft({ from, to });
    if (from && to && from <= to) setFilters({ ...filters, range: { preset: "custom", date_from: from, date_to: to } });
  };
  const customPending = filters.range.preset === "custom" && !(filters.range.date_from && filters.range.date_to);
  const changed = !same(filters, dash.filters);
  const move = (i: number, by: number) => {
    const tiles = [...dash.tiles];
    const [t] = tiles.splice(i, 1);
    tiles.splice(i + by, 0, t);
    onTiles(tiles);
  };

  return (
    <>
      <div className="aos-dash__filters" role="group" aria-label="Filters for every tile">
        <label>
          Dates
          <select value={filters.range.preset} onChange={(e) => setPreset(e.target.value as RangePreset)}>
            {PRESETS.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        {filters.range.preset === "custom" && (
          <>
            <label>
              From
              <input type="date" value={draft.from} onChange={(e) => setDates(e.target.value, draft.to)} />
            </label>
            <label>
              To
              <input type="date" value={draft.to} onChange={(e) => setDates(draft.from, e.target.value)} />
            </label>
          </>
        )}
        <label>
          Client
          <select value={filters.client_id ?? ""} onChange={(e) => setFilters({ ...filters, client_id: e.target.value || null })}>
            <option value="">All clients</option>
            {clients.map((c) => (
              <option key={c.client_id} value={c.client_id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        {shown && <span className="aos-muted aos-dash__shown">Showing {shown}</span>}
        {canEdit && changed && !customPending && (
          <button type="button" className="aos-btn" onClick={onSaveFilters}>
            Save as this dashboard's default
          </button>
        )}
      </div>
      {customPending && <p className="aos-muted">Choose both dates to update the tiles.</p>}
      {dash.tiles.length === 0 && <p className="aos-muted">This dashboard has no tiles yet.{canEdit ? " Add one below, or add a chart from the chat." : ""}</p>}
      <div className="aos-dash__wrap">
        <div className="aos-dash__grid">
          {dash.tiles.map((t, i) => (
            <TileView
              key={t.id}
              client={client}
              tile={t}
              filters={customPending ? dash.filters : filters}
              onRange={i === 0 ? setShown : undefined}
              menu={
                canEdit ? (
                  <span className="aos-tile-menu">
                    <button type="button" className="aos-icon-btn" aria-label={`Move tile ${i + 1} earlier`} disabled={i === 0} onClick={() => move(i, -1)}>
                      ←
                    </button>
                    <button
                      type="button"
                      className="aos-icon-btn"
                      aria-label={`Move tile ${i + 1} later`}
                      disabled={i === dash.tiles.length - 1}
                      onClick={() => move(i, 1)}
                    >
                      →
                    </button>
                    <button type="button" className="aos-icon-btn" aria-label={`Remove tile ${i + 1}`} onClick={() => onTiles(dash.tiles.filter((x) => x.id !== t.id))}>
                      ✕
                    </button>
                  </span>
                ) : undefined
              }
            />
          ))}
        </div>
      </div>
      {canEdit && <AddTile client={client} dashboardId={dash.dashboard_id} clients={clients} onAdded={onAdded} onError={onError} />}
    </>
  );
}

function TileView({
  client,
  tile,
  filters,
  menu,
  onRange,
}: {
  client: ChatApiClient;
  tile: Tile;
  filters: DashboardFilters;
  menu?: ReactNode;
  onRange?: (dates: string) => void;
}) {
  const [data, setData] = useState<ChartData | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const key = JSON.stringify([tile, filters]);

  useEffect(() => {
    const ctrl = new AbortController();
    const { id: _id, ...spec } = tile;
    setBusy(true);
    client
      .queryChart(spec, filters.range, filters.client_id, ctrl.signal)
      .then((d) => {
        setData(d);
        setError(null);
        onRange?.(formatRange(d.date_from, d.date_to));
      })
      .catch((e) => {
        if ((e as Error).name !== "AbortError") setError(errorText(e, "Couldn't load this tile."));
      })
      .finally(() => !ctrl.signal.aborted && setBusy(false));
    return () => ctrl.abort();
    // key covers tile and filters by value
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, key]);

  const cls = `aos-tile--${tile.kind}`;
  if (error)
    return (
      <figure className={`aos-chart ${cls}`}>
        <figcaption className="aos-chart__head">
          <span className="aos-chart__title">{tile.title ?? "Tile"}</span>
        </figcaption>
        <p className="aos-error">{error}</p>
        {menu && <div className="aos-chart__foot">{menu}</div>}
      </figure>
    );
  if (!data)
    return (
      <figure className={`aos-chart ${cls}`} aria-busy="true">
        <p className="aos-muted">Loading…</p>
      </figure>
    );
  return (
    <div className={cls}>
      <ChartCard data={data} busy={busy} actions={menu} hideRange />
    </div>
  );
}

function AddTile({
  client,
  dashboardId,
  clients,
  onAdded,
  onError,
}: {
  client: ChatApiClient;
  dashboardId: string;
  clients: DataClient[];
  onAdded: (d: Dashboard) => void;
  onError: (msg: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<ChartKind>("line");
  const [metric, setMetric] = useState<string>("spend");
  const [extraCols, setExtraCols] = useState<string[]>([]);
  // Every number field kept from imports can be charted too (text fields can't be added up).
  const [extras, setExtras] = useState<CatalogueField[]>([]);
  useEffect(() => {
    if (!open) return;
    client
      .listFields()
      .then((r) => {
        setExtras(r.fields.filter((f) => f.unit !== "text" && !f.hidden && !f.is_dimension));
        setBreakdowns(r.breakdowns ?? []);
      })
      .catch(() => undefined);
  }, [client, open]);
  const [group, setGroup] = useState<ChartGroup>("auto");
  // Levels and breakdowns imported below the campaign (ad group, keyword, device, …).
  const [breakdowns, setBreakdowns] = useState<Breakdown[]>([]);
  const [split, setSplit] = useState(""); // "" = one line; "platform" or a breakdown key = one line per value
  const [filterKey, setFilterKey] = useState("");
  const [filterValue, setFilterValue] = useState("");
  const [clientId, setClientId] = useState("");
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);

  const changeKind = (k: ChartKind) => {
    setKind(k);
    setGroup(k === "line" ? "auto" : "campaign");
    if (k !== "line") setSplit("");
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const spec: ChartSpec = { kind };
    if (kind !== "table") spec.metric = metric;
    if (kind === "table" && extraCols.length) spec.fields = extraCols.slice(0, 10);
    if (kind !== "number") spec.group = group;
    if (split) spec.split_by = split;
    if (filterKey && filterValue.trim()) spec.filters = { [filterKey]: filterValue.trim() };
    if (clientId) spec.client_id = clientId;
    if (title.trim()) spec.title = title.trim();
    setBusy(true);
    try {
      onAdded(await client.addDashboardTile(dashboardId, spec));
      setTitle("");
      setOpen(false);
    } catch (err) {
      onError(errorText(err, "Couldn't add the tile."));
    } finally {
      setBusy(false);
    }
  };

  if (!open)
    return (
      <div className="aos-dash__add">
        <button type="button" className="aos-btn" onClick={() => setOpen(true)}>
          Add tile
        </button>
      </div>
    );
  return (
    <div className="aos-dash__add">
      <form onSubmit={submit} aria-label="Add a tile">
        <label>
          Show as
          <select value={kind} onChange={(e) => changeKind(e.target.value as ChartKind)}>
            {KINDS.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        {kind !== "table" && (
          <label>
            Measure
            <select value={metric} onChange={(e) => setMetric(e.target.value)}>
              <optgroup label="Core measures">
                {(Object.keys(METRIC_LABELS) as ChartMetric[]).map((m) => (
                  <option key={m} value={m}>
                    {METRIC_LABELS[m]}
                  </option>
                ))}
              </optgroup>
              {extras.length > 0 && (
                <optgroup label="Other fields from your imports">
                  {extras.map((f) => (
                    <option key={f.key} value={f.key}>
                      {f.label}
                    </option>
                  ))}
                </optgroup>
              )}
            </select>
          </label>
        )}
        {kind !== "number" && (
          <label>
            {kind === "line" ? "Each point is a" : "One row per"}
            <select value={group} onChange={(e) => setGroup(e.target.value as ChartGroup)}>
              {(kind === "line" ? TIME_GROUPS : CATEGORY_GROUPS).map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
              {kind !== "line" &&
                breakdowns.map((b) => (
                  <option key={b.key} value={b.key}>
                    {b.label}
                  </option>
                ))}
            </select>
          </label>
        )}
        {kind === "table" && extras.length > 0 && (
          <label>
            Extra columns (up to 10)
            <select
              multiple
              size={Math.min(6, extras.length)}
              value={extraCols}
              onChange={(e) => setExtraCols(Array.from(e.target.selectedOptions, (o) => o.value).slice(0, 10))}
            >
              {extras.map((f) => (
                <option key={f.key} value={f.key}>
                  {f.label}
                </option>
              ))}
            </select>
          </label>
        )}
        {kind === "line" && (
          <label>
            Lines
            <select value={split} onChange={(e) => setSplit(e.target.value)}>
              <option value="">One line</option>
              <option value="platform">One per platform</option>
              {breakdowns
                .filter((b) => b.can_split_lines)
                .map((b) => (
                  <option key={b.key} value={b.key}>
                    One per {b.label.toLowerCase()}
                  </option>
                ))}
            </select>
          </label>
        )}
        {breakdowns.length > 0 && (
          <>
            <label>
              Only where
              <select
                value={filterKey}
                onChange={(e) => {
                  setFilterKey(e.target.value);
                  setFilterValue("");
                }}
              >
                <option value="">— all rows —</option>
                {breakdowns
                  .filter((b) => b.key !== group && b.key !== split)
                  .map((b) => (
                    <option key={b.key} value={b.key}>
                      {b.label}
                    </option>
                  ))}
              </select>
            </label>
            {filterKey && (
              <label>
                is
                <input
                  list="aos-dash-filter-values"
                  value={filterValue}
                  maxLength={200}
                  onChange={(e) => setFilterValue(e.target.value)}
                  placeholder="Choose or type a value"
                />
                <datalist id="aos-dash-filter-values">
                  {(breakdowns.find((b) => b.key === filterKey)?.top_values ?? []).map((v) => (
                    <option key={v} value={v} />
                  ))}
                </datalist>
              </label>
            )}
          </>
        )}
        <label>
          Client
          <select value={clientId} onChange={(e) => setClientId(e.target.value)}>
            <option value="">Dashboard's client filter</option>
            {clients.map((c) => (
              <option key={c.client_id} value={c.client_id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Title (optional)
          <input value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <button type="submit" className="aos-btn aos-btn--primary" disabled={busy}>
          Add tile
        </button>
        <button type="button" className="aos-btn" onClick={() => setOpen(false)}>
          Cancel
        </button>
      </form>
    </div>
  );
}
