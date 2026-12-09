import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from "react";
import { ApiError, type ChatApiClient } from "../api/client";
import { ConnectionsPanel } from "./ConnectionsPanel";
import type {
  Breakdown,
  CatalogueField,
  CoreField,
  FieldAggregation,
  FieldChanges,
  FieldUnit,
  FieldWeight,
  DailyMetrics,
  DailyResult,
  DataCampaign,
  DataClient,
  DataField,
  DataSummary,
  ImportHistoryItem,
  ImportPreview,
} from "../types";

export interface DataPageProps {
  client: ChatApiClient;
  initialTab?: DataTab;
  /** Back from a platform's sign-in page (see takeConnectionReturn). */
  connectionReturn?: { connection?: string; error?: string } | null;
}

type DataTab = "import" | "connections" | "campaigns" | "fields" | "history";

/** A platform sign-in sends the browser back to /?connection=<id> or /?connection_error=…: read it once and tidy the
 * address bar. */
export function takeConnectionReturn(): {
  connection?: string;
  error?: string;
} | null {
  const url = new URL(window.location.href);
  const connection = url.searchParams.get("connection") ?? undefined;
  const error = url.searchParams.get("connection_error") ?? undefined;
  if (!connection && !error) return null;
  url.searchParams.delete("connection");
  url.searchParams.delete("connection_error");
  window.history.replaceState(null, "", url.pathname + url.search + url.hash);
  return { connection, error };
}

const FIELD_LABELS: Record<DataField, string> = {
  date: "Date",
  client: "Client",
  campaign: "Campaign name",
  campaign_id: "Campaign ID",
  platform: "Platform",
  spend: "Spend",
  impressions: "Impressions",
  clicks: "Clicks",
  conversions: "Conversions",
  revenue: "Revenue",
};
const REQUIRED: DataField[] = ["date", "campaign", "spend"];
const METRICS: (keyof DailyMetrics)[] = [
  "spend",
  "impressions",
  "clicks",
  "conversions",
  "revenue",
];
const STATUS_LABEL = {
  active: "Active",
  paused: "Paused",
  ended: "Ended",
} as const;
const UNIT_LABELS: Record<FieldUnit, string> = {
  money: "Money",
  count: "Count",
  number: "Number",
  percent: "Percentage",
  text: "Text",
};
const AGG_LABELS: Record<FieldAggregation, string> = {
  sum: "Added up",
  weighted_avg: "Weighted average",
  avg: "Plain average",
  last: "Latest value",
  none: "Can't be added up (e.g. reach)",
};
const WEIGHT_LABELS: Record<FieldWeight, string> = {
  impressions: "impressions",
  clicks: "clicks",
  conversions: "conversions",
  spend: "spend",
};

const num = (n: number | null | undefined, digits = 2) =>
  n == null
    ? "–"
    : n.toLocaleString(undefined, { maximumFractionDigits: digits });
const day = (iso: string | null | undefined) =>
  iso
    ? new Date(iso.length === 10 ? iso + "T00:00:00" : iso).toLocaleDateString(
        undefined,
        { dateStyle: "medium" },
      )
    : "–";
const errorText = (e: unknown, fallback: string) =>
  e instanceof ApiError && typeof e.detail === "string" ? e.detail : fallback;
/** "client" or "clients" for a count: 1 client, 0 clients, 3 clients. */
const word = (n: number, one: string, many = `${one}s`) =>
  n === 1 ? one : many;
const count = (n: number, one: string, many?: string) =>
  `${num(n, 0)} ${word(n, one, many)}`;

function download(name: string, text: string, type = "text/csv") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

/** The organisation's own campaign data: import files, add and edit by hand, and see what was imported. */
export function DataPage({
  client,
  initialTab = "import",
  connectionReturn,
}: DataPageProps) {
  const [tab, setTab] = useState<DataTab>(
    connectionReturn ? "connections" : initialTab,
  );
  const [summary, setSummary] = useState<DataSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [version, setVersion] = useState(0); // bump to reload every section after a change

  const refresh = useCallback(() => setVersion((v) => v + 1), []);
  useEffect(() => {
    client
      .getDataSummary()
      .then(setSummary)
      .catch((e) => setError(errorText(e, "Couldn't load your data.")));
  }, [client, version]);

  const loadSample = async () => {
    setError(null);
    try {
      const r = await client.loadSampleData();
      setNotice(
        `Loaded sample data: ${count(r.clients, "client")}, ${count(r.campaigns, "campaign")}, ${count(r.daily_rows, "day")} of results.`,
      );
      refresh();
    } catch (e) {
      setError(errorText(e, "Couldn't load the sample data."));
    }
  };

  const deleteAll = async () => {
    if (
      !window.confirm(
        "Delete all clients, campaigns and results for your organisation? This can't be undone.",
      )
    )
      return;
    try {
      const r = await client.deleteAllData();
      setNotice(
        `Deleted ${count(r.clients, "client")}, ${count(r.campaigns, "campaign")} and ${count(r.daily_rows, "day")} of results.`,
      );
      refresh();
    } catch (e) {
      setError(errorText(e, "Couldn't delete the data."));
    }
  };

  const tabs: [DataTab, string][] = [
    ["import", "Import a file"],
    ["connections", "Connections"],
    ["campaigns", "Clients & campaigns"],
    ["fields", "Fields"],
    ["history", "Import history"],
  ];
  const empty = summary !== null && summary.clients === 0;

  return (
    <div className="aos-billing aos-data">
      <h2>Campaign data</h2>
      {summary && !summary.assistant_reads_this_data && (
        <p className="aos-banner aos-banner--warn" role="note">
          The assistant on this server reads campaign data from elsewhere, not
          from this page.
        </p>
      )}
      {summary && (
        <p className="aos-data-stats" aria-label="Data summary">
          <span>
            <strong>{num(summary.clients, 0)}</strong>{" "}
            {word(summary.clients, "client")}
          </span>
          <span>
            <strong>{num(summary.campaigns, 0)}</strong>{" "}
            {word(summary.campaigns, "campaign")}
          </span>
          <span>
            <strong>{num(summary.daily_rows, 0)}</strong>{" "}
            {word(summary.daily_rows, "day")} of results
          </span>
          {summary.date_from && (
            <span>
              {day(summary.date_from)} – {day(summary.date_to)}
            </span>
          )}
          {summary.updated_at && (
            <span className="aos-muted">
              Updated {new Date(summary.updated_at).toLocaleString()}
            </span>
          )}
        </p>
      )}
      {summary?.limited_to_some_clients && (
        <p className="aos-banner" role="note">
          {empty
            ? "Your agency lets you see only some of its clients, and none of them has data yet. Ask your agency's admin if you need another client."
            : "Your agency lets you see only some of its clients. You can view their data but not import or change it."}
        </p>
      )}
      {empty && !summary?.limited_to_some_clients && (
        <div className="aos-notice">
          <p>
            <strong>No data yet.</strong> Import an export from Google Ads, Meta
            or another platform, add campaigns by hand
            {summary?.can_edit
              ? ", or load sample data to try the assistant."
              : "."}
          </p>
          {summary?.can_edit && (
            <button
              type="button"
              className="aos-btn"
              onClick={() => void loadSample()}
            >
              Load sample data
            </button>
          )}
        </div>
      )}
      {notice && (
        <p className="aos-ok" role="status">
          {notice}
        </p>
      )}
      {error && (
        <p className="aos-error" role="alert">
          {error}
        </p>
      )}

      <div className="aos-tabs" role="tablist" aria-label="Data sections">
        {tabs.map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            id={`aos-data-tab-${id}`}
            aria-selected={tab === id}
            aria-controls={`aos-data-panel-${id}`}
            className="aos-tab"
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id={`aos-data-panel-${tab}`}
        aria-labelledby={`aos-data-tab-${tab}`}
      >
        {summary && tab === "import" && (
          <ImportPanel
            client={client}
            summary={summary}
            onImported={refresh}
            onDone={() => setTab("campaigns")}
          />
        )}
        {tab === "connections" && (
          <ConnectionsPanel
            client={client}
            initialConnection={connectionReturn?.connection}
            connectionError={connectionReturn?.error}
            onSynced={refresh}
          />
        )}
        {summary && tab === "campaigns" && (
          <CampaignsPanel
            client={client}
            summary={summary}
            version={version}
            onChange={refresh}
          />
        )}
        {tab === "fields" && (
          <FieldsPanel
            client={client}
            version={version}
            platforms={summary?.platforms ?? []}
          />
        )}
        {tab === "history" && (
          <HistoryPanel client={client} version={version} />
        )}
      </div>

      {summary?.can_delete && !empty && (
        <section className="aos-data-danger">
          <h3>Delete everything</h3>
          <p className="aos-muted">
            Removes every client, campaign and result for your organisation.
          </p>
          <button
            type="button"
            className="aos-btn aos-btn--danger"
            onClick={() => void deleteAll()}
          >
            Delete all data
          </button>
        </section>
      )}
    </div>
  );
}

// --------------------------------------------------------------------------- import

function ImportPanel({
  client,
  summary,
  onImported,
  onDone,
}: {
  client: ChatApiClient;
  summary: DataSummary;
  onImported: () => void;
  onDone: () => void;
}) {
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [clients, setClients] = useState<DataClient[]>([]);
  const [clientName, setClientName] = useState("");
  const [platform, setPlatform] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    void client
      .listDataClients()
      .then(setClients)
      .catch(() => undefined);
  }, [client]);

  if (!summary.can_edit) {
    return (
      <p className="aos-muted">
        Your role can view this data but not import files. Ask an admin or
        planner.
      </p>
    );
  }

  const upload = async (file: File) => {
    setError(null);
    setPreview(null);
    if (file.size > summary.max_upload_bytes) {
      setError(
        `The file is ${num(file.size / 1e6, 1)} MB; the limit is ${num(summary.max_upload_bytes / 1e6, 0)} MB.`,
      );
      return;
    }
    setBusy("Reading the file…");
    try {
      setPreview(await client.uploadImport(file, file.name));
    } catch (e) {
      setError(errorText(e, "Couldn't read the file."));
    } finally {
      setBusy(null);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  const remap = async (field: DataField, header: string) => {
    if (!preview) return;
    setBusy("Checking again…");
    setError(null);
    try {
      setPreview(
        await client.remapImport(preview.import_id, {
          [field]: header || null,
        }),
      );
    } catch (e) {
      setError(errorText(e, "Couldn't change the column."));
    } finally {
      setBusy(null);
    }
  };

  const setBreakdown = async (column: string, on: boolean) => {
    if (!preview) return;
    setBusy("Checking again…");
    setError(null);
    try {
      setPreview(
        await client.remapImport(
          preview.import_id,
          {},
          on
            ? { breakdown_columns: [column] }
            : { not_breakdown_columns: [column] },
        ),
      );
    } catch (e) {
      setError(errorText(e, "Couldn't change the column."));
    } finally {
      setBusy(null);
    }
  };

  const keepColumn = async (column: string, keep: boolean) => {
    if (!preview) return;
    setBusy("Checking again…");
    setError(null);
    try {
      setPreview(
        await client.remapImport(
          preview.import_id,
          {},
          keep ? { keep_columns: [column] } : { skip_columns: [column] },
        ),
      );
    } catch (e) {
      setError(errorText(e, "Couldn't change the column."));
    } finally {
      setBusy(null);
    }
  };

  const commit = async () => {
    if (!preview) return;
    setBusy("Importing…");
    setError(null);
    try {
      const done = await client.commitImport(preview.import_id, {
        ...(preview.needs.includes("client")
          ? { client_name: clientName.trim() }
          : {}),
        ...(preview.needs.includes("platform") ? { platform } : {}),
      });
      setPreview(done);
      onImported();
    } catch (e) {
      setError(errorText(e, "The import failed. Nothing was saved."));
    } finally {
      setBusy(null);
    }
  };

  const cancel = async () => {
    if (preview?.status === "preview")
      await client.discardImport(preview.import_id).catch(() => undefined);
    setPreview(null);
    setError(null);
  };

  const template = async () => {
    try {
      download(
        "agencyos-import-template.csv",
        await client.importTemplateCsv(),
      );
    } catch {
      setError("Couldn't download the template.");
    }
  };

  if (preview?.status === "imported" && preview.imported) {
    const r = preview.imported;
    return (
      <section aria-live="polite">
        <h3>Imported {preview.filename}</h3>
        <p className="aos-ok">
          Saved {count(r.daily_rows, "day")} of results
          {r.new_campaigns
            ? `, with ${r.new_campaigns} new campaign${r.new_campaigns === 1 ? "" : "s"}`
            : ""}
          {r.new_clients
            ? ` and ${r.new_clients} new client${r.new_clients === 1 ? "" : "s"}`
            : ""}
          .
          {r.rows_rejected
            ? ` ${r.rows_rejected} row${r.rows_rejected === 1 ? " was" : "s were"} skipped because of errors.`
            : ""}
          {r.detail_rows
            ? ` Kept ${count(r.detail_rows, "row")} at ${(r.level ?? "").toLowerCase()} level.`
            : ""}
          {r.campaign_days_kept
            ? ` ${count(r.campaign_days_kept, "campaign day")} already imported at campaign level kept ${r.campaign_days_kept === 1 ? "its" : "their"} figures.`
            : ""}
          {r.extra_fields
            ? ` Also kept ${count(r.extra_fields, "other column")}${r.new_fields ? ` (${count(r.new_fields, "new field")} in the Fields tab)` : ""}.`
            : ""}
        </p>
        <p className="aos-muted">
          The assistant can answer questions about it now, for example “How did
          my campaigns do last week?”
        </p>
        <div className="aos-row">
          <button
            type="button"
            className="aos-btn aos-btn--primary"
            onClick={() => setPreview(null)}
          >
            Import another file
          </button>
          <button type="button" className="aos-btn" onClick={onDone}>
            See campaigns
          </button>
        </div>
      </section>
    );
  }

  if (!preview) {
    return (
      <section>
        <h3>Import a file</h3>
        <p>
          Upload a <strong>.csv</strong> or <strong>.xlsx</strong> export with
          one row per campaign per day: date, campaign, spend, and ideally
          client, platform, impressions, clicks, conversions and revenue.
          Exports from Google Ads, Meta, LinkedIn and DV360 work as they are.
        </p>
        <div className="aos-row">
          <label className="aos-btn aos-btn--primary aos-file">
            Choose file…
            <input
              ref={fileRef}
              type="file"
              accept=".csv,.tsv,.txt,.xlsx,.xlsm,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              disabled={!!busy}
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) void upload(f);
              }}
            />
          </label>
          <button
            type="button"
            className="aos-btn aos-btn--link"
            onClick={() => void template()}
          >
            Download a template
          </button>
        </div>
        <p className="aos-field__hint">
          Up to {num(summary.max_upload_bytes / 1e6, 0)} MB. Nothing is saved
          until you check the preview and click Import. Importing the same
          campaign and day again replaces the earlier figures.
        </p>
        {busy && <p role="status">{busy}</p>}
        {error && (
          <p className="aos-error" role="alert">
            {error}
          </p>
        )}
      </section>
    );
  }

  const p = preview;
  const missingFill =
    (p.needs.includes("client") && !clientName.trim()) ||
    (p.needs.includes("platform") && !platform);
  const canImport = !p.blocking && p.daily_rows > 0 && !missingFill && !busy;

  return (
    <section aria-label={`Preview of ${p.filename}`}>
      <h3>Check {p.filename}</h3>
      {p.blocking && (
        <p className="aos-banner aos-banner--block" role="alert">
          {p.blocking}
        </p>
      )}
      <p className="aos-data-stats">
        <span>
          <strong>{num(p.rows_ok, 0)}</strong> {word(p.rows_ok, "row")} ready
        </span>
        {p.rows_rejected > 0 && (
          <span className="aos-warn-text">
            <strong>{num(p.rows_rejected, 0)}</strong> with errors (skipped)
          </span>
        )}
        {p.rows_skipped > 0 && (
          <span className="aos-muted">
            {count(p.rows_skipped, "total or blank row")} ignored
          </span>
        )}
        {p.date_from && (
          <span>
            {day(p.date_from)} – {day(p.date_to)}
          </span>
        )}
        <span>
          Spend <strong>{num(p.totals.spend)}</strong>
        </span>
      </p>

      <h4>Columns</h4>
      <p className="aos-field__hint">
        We matched the file's columns automatically. Change any that are wrong.
      </p>
      <div className="aos-table-wrap">
        <table className="aos-table aos-data-mapping">
          <thead>
            <tr>
              <th scope="col">Field</th>
              <th scope="col">Column in your file</th>
            </tr>
          </thead>
          <tbody>
            {(Object.keys(FIELD_LABELS) as DataField[]).map((f) => (
              <tr
                key={f}
                className={
                  p.missing_required.includes(f) ? "is-missing" : undefined
                }
              >
                <th scope="row">
                  {FIELD_LABELS[f]}
                  {REQUIRED.includes(f) && (
                    <span className="aos-muted"> (required)</span>
                  )}
                </th>
                <td>
                  <select
                    aria-label={`Column for ${FIELD_LABELS[f]}`}
                    value={p.mapping[f] ?? ""}
                    disabled={!!busy}
                    onChange={(e) => void remap(f, e.target.value)}
                  >
                    <option value="">— not in the file —</option>
                    {p.header.filter(Boolean).map((h) => (
                      <option key={h} value={h}>
                        {h}
                      </option>
                    ))}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {(p.breakdowns?.length ?? 0) > 0 && (
        <section className="aos-data-levels" aria-label="Levels and breakdowns">
          <h4>Level: {p.level}</h4>
          <p className="aos-field__hint">
            This file splits each campaign's day by{" "}
            {p.breakdowns!.map((b) => b.label.toLowerCase()).join(", ")}. Its{" "}
            {count(p.detail_rows ?? 0, "row")} are kept at that level, so you
            can report by any of them. Campaign totals are added up from them,
            except on days that already have figures imported at campaign level.
          </p>
          <div className="aos-table-wrap">
            <table className="aos-table">
              <thead>
                <tr>
                  <th scope="col">Column</th>
                  <th scope="col">Breakdown</th>
                  <th scope="col">Values</th>
                  <th scope="col">
                    <span className="aos-sr-only">Change</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {p.breakdowns!.map((b) => (
                  <tr key={b.column}>
                    <th scope="row">
                      {b.column}
                      {b.auto && (
                        <span
                          className="aos-tag"
                          title="Its value changes within a campaign's day"
                        >
                          Worked out
                        </span>
                      )}
                    </th>
                    <td>{b.label}</td>
                    <td>
                      {num(b.values, 0)}
                      {b.sample.length > 0 && (
                        <span className="aos-muted aos-small">
                          {" "}
                          · {b.sample.join(", ")}
                        </span>
                      )}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="aos-btn aos-btn--link"
                        disabled={!!busy}
                        aria-label={`${b.column} is not a breakdown`}
                        onClick={() => void setBreakdown(b.column, false)}
                      >
                        Not a breakdown
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {(p.extra_fields?.length ?? 0) > 0 && (
        <details
          className="aos-data-extra"
          open={(p.extra_fields?.length ?? 0) <= 12}
        >
          <summary>
            Also keeping {count(p.extra_fields!.length, "other column")}
            {p.extra_fields!.some((f) => f.new) && (
              <>
                {" "}
                (
                {count(
                  p.extra_fields!.filter((f) => f.new).length,
                  "new field",
                )}
                )
              </>
            )}
          </summary>
          <p className="aos-field__hint">
            Every column is kept so you and the assistant can use it later.
            Check how each one adds up; you can change it in the Fields tab
            after importing.
          </p>
          <div className="aos-table-wrap">
            <table className="aos-table">
              <thead>
                <tr>
                  <th scope="col">Column</th>
                  <th scope="col">Type</th>
                  <th scope="col">Across days and campaigns</th>
                  <th scope="col">Rows with a value</th>
                  <th scope="col">
                    <span className="aos-sr-only">Keep</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {p.extra_fields!.map((f) => (
                  <tr key={f.column}>
                    <th scope="row">
                      {f.column}
                      {f.label !== f.column && (
                        <span className="aos-muted"> → {f.label}</span>
                      )}
                      {f.new && <span className="aos-tag">New</span>}
                    </th>
                    <td>{UNIT_LABELS[f.unit]}</td>
                    <td>{f.how}</td>
                    <td>{num(f.filled, 0)}</td>
                    <td className="aos-nowrap">
                      {f.unit === "text" && (
                        <button
                          type="button"
                          className="aos-btn aos-btn--link"
                          disabled={!!busy}
                          aria-label={`Split rows by ${f.column}`}
                          onClick={() => void setBreakdown(f.column, true)}
                        >
                          Split rows by this
                        </button>
                      )}
                      <button
                        type="button"
                        className="aos-btn aos-btn--link"
                        disabled={!!busy}
                        aria-label={`Don't keep ${f.column}`}
                        onClick={() => void keepColumn(f.column, false)}
                      >
                        Don't keep
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
      {(p.skipped_columns?.length ?? 0) > 0 && (
        <p className="aos-field__hint">
          Not kept:{" "}
          {p.skipped_columns!.map((c, i) => (
            <span key={c}>
              {i > 0 && ", "}
              {c}{" "}
              <button
                type="button"
                className="aos-btn aos-btn--link"
                disabled={!!busy}
                onClick={() => void keepColumn(c, true)}
              >
                Keep
              </button>
            </span>
          ))}
        </p>
      )}

      {(p.needs.includes("client") || p.needs.includes("platform")) &&
        !p.blocking && (
          <fieldset className="aos-form aos-data-fill">
            <legend>The file doesn't say…</legend>
            {p.needs.includes("client") && (
              <label className="aos-field">
                <span className="aos-field__label">
                  Which client these campaigns belong to
                </span>
                <input
                  list="aos-data-clients"
                  value={clientName}
                  onChange={(e) => setClientName(e.target.value)}
                  placeholder="Choose or type a new client"
                  maxLength={200}
                />
                <datalist id="aos-data-clients">
                  {clients.map((c) => (
                    <option key={c.client_id} value={c.name} />
                  ))}
                </datalist>
              </label>
            )}
            {p.needs.includes("platform") && (
              <label className="aos-field">
                <span className="aos-field__label">
                  Which platform they ran on
                </span>
                <select
                  value={platform}
                  onChange={(e) => setPlatform(e.target.value)}
                >
                  <option value="">Choose…</option>
                  {summary.platforms.map((pl) => (
                    <option key={pl.id} value={pl.id}>
                      {pl.label}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </fieldset>
        )}

      {p.warnings.length > 0 && (
        <ul className="aos-action__warnings">
          {p.warnings.map((w) => (
            <li key={w}>⚠ {w}</li>
          ))}
        </ul>
      )}

      {p.errors.length > 0 && (
        <>
          <h4>
            Rows with errors ({num(p.errors_total, 0)}
            {p.errors_total > p.errors.length
              ? `, first ${p.errors.length} shown`
              : ""}
            )
          </h4>
          <p className="aos-field__hint">
            These rows are skipped. Fix them in the file and import it again to
            add them.
          </p>
          <div className="aos-table-wrap">
            <table className="aos-table">
              <thead>
                <tr>
                  <th scope="col">Row</th>
                  <th scope="col">Column</th>
                  <th scope="col">Value</th>
                  <th scope="col">Problem</th>
                </tr>
              </thead>
              <tbody>
                {p.errors.map((e, i) => (
                  <tr key={i}>
                    <td>{e.row}</td>
                    <td>{e.column}</td>
                    <td>{e.value || "(empty)"}</td>
                    <td>{e.problem}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {p.campaigns.length > 0 && (
        <>
          <h4>Campaigns in the file ({p.campaigns.length})</h4>
          <div className="aos-table-wrap">
            <table className="aos-table">
              <thead>
                <tr>
                  <th scope="col">Campaign</th>
                  <th scope="col">Client</th>
                  <th scope="col">Platform</th>
                  <th scope="col">Days</th>
                  <th scope="col">Spend</th>
                </tr>
              </thead>
              <tbody>
                {p.campaigns.slice(0, 50).map((c) => (
                  <tr key={`${c.client}|${c.campaign}`}>
                    <td>
                      {c.campaign}{" "}
                      {c.new && <span className="aos-badge-new">New</span>}
                    </td>
                    <td>{c.client ?? (clientName.trim() || "–")}</td>
                    <td>
                      {platformLabel(summary, c.platform ?? (platform || null))}
                    </td>
                    <td>{c.days}</td>
                    <td>{num(c.spend)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {p.sample.length > 0 && (
        <details>
          <summary>
            First {count(p.sample.length, "row")} as they will be saved
          </summary>
          <div className="aos-table-wrap">
            <table className="aos-table">
              <thead>
                <tr>
                  <th scope="col">Date</th>
                  <th scope="col">Campaign</th>
                  {METRICS.map((m) => (
                    <th key={m} scope="col">
                      {FIELD_LABELS[m]}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {p.sample.map((r, i) => (
                  <tr key={i}>
                    <td>{r.date}</td>
                    <td>{r.campaign}</td>
                    {METRICS.map((m) => (
                      <td key={m}>{num(r[m])}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}

      {busy && <p role="status">{busy}</p>}
      {error && (
        <p className="aos-error" role="alert">
          {error}
        </p>
      )}
      <div className="aos-row aos-data-actions">
        <button
          type="button"
          className="aos-btn aos-btn--primary"
          disabled={!canImport}
          onClick={() => void commit()}
        >
          Import {num(p.daily_rows, 0)} {p.daily_rows === 1 ? "row" : "rows"}
        </button>
        <button
          type="button"
          className="aos-btn"
          disabled={!!busy}
          onClick={() => void cancel()}
        >
          Cancel
        </button>
        {missingFill && !p.blocking && (
          <span className="aos-muted">Fill in the questions above first.</span>
        )}
      </div>
    </section>
  );
}

function platformLabel(summary: DataSummary, id: string | null) {
  if (!id) return "–";
  return summary.platforms.find((p) => p.id === id)?.label ?? id;
}

// --------------------------------------------------------------------------- clients and campaigns

type CampaignDraft = {
  client_id: string;
  name: string;
  platform: string;
  status: DataCampaign["status"];
  budget: string;
  flight_start: string;
  flight_end: string;
};

const draftOf = (c?: DataCampaign, clientId = ""): CampaignDraft => ({
  client_id: c?.client_id ?? clientId,
  name: c?.name ?? "",
  platform: c?.platform ?? "",
  status: c?.status ?? "active",
  budget: c?.budget != null ? String(c.budget) : "",
  flight_start: c?.flight_start ?? "",
  flight_end: c?.flight_end ?? "",
});

function CampaignsPanel({
  client,
  summary,
  version,
  onChange,
}: {
  client: ChatApiClient;
  summary: DataSummary;
  version: number;
  onChange: () => void;
}) {
  const [clients, setClients] = useState<DataClient[]>([]);
  const [campaigns, setCampaigns] = useState<DataCampaign[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [newClient, setNewClient] = useState("");
  const [editing, setEditing] = useState<{
    id: string | null;
    draft: CampaignDraft;
  } | null>(null);
  const [resultsFor, setResultsFor] = useState<DataCampaign | null>(null);
  const [filter, setFilter] = useState("");

  useEffect(() => {
    Promise.all([client.listDataClients(), client.listDataCampaigns()])
      .then(([cl, ca]) => {
        setClients(cl);
        setCampaigns(ca);
      })
      .catch((e) =>
        setError(errorText(e, "Couldn't load clients and campaigns.")),
      );
  }, [client, version]);

  const clientName = useMemo(
    () => Object.fromEntries(clients.map((c) => [c.client_id, c.name])),
    [clients],
  );
  const shown = filter
    ? campaigns.filter((c) => c.client_id === filter)
    : campaigns;
  const edit = summary.can_edit;

  const act = async (fn: () => Promise<unknown>, fallback: string) => {
    setError(null);
    try {
      await fn();
      onChange();
      return true;
    } catch (e) {
      setError(errorText(e, fallback));
      return false;
    }
  };

  const addClient = async (e: FormEvent) => {
    e.preventDefault();
    if (
      await act(
        () => client.createDataClient(newClient.trim()),
        "Couldn't add the client.",
      )
    )
      setNewClient("");
  };

  const saveCampaign = async (e: FormEvent) => {
    e.preventDefault();
    if (!editing) return;
    const d = editing.draft;
    const body = {
      client_id: d.client_id,
      name: d.name.trim(),
      platform: d.platform,
      status: d.status,
      budget: d.budget === "" ? null : Number(d.budget),
      flight_start: d.flight_start || null,
      flight_end: d.flight_end || null,
    };
    const ok = await act(
      () =>
        editing.id
          ? client.updateDataCampaign(editing.id, body)
          : client.createDataCampaign(body),
      "Couldn't save the campaign.",
    );
    if (ok) setEditing(null);
  };

  const setDraft = (k: keyof CampaignDraft, v: string) =>
    setEditing((cur) =>
      cur ? { ...cur, draft: { ...cur.draft, [k]: v } } : cur,
    );

  return (
    <>
      {error && (
        <p className="aos-error" role="alert">
          {error}
        </p>
      )}
      <section>
        <h3>Clients</h3>
        {clients.length === 0 ? (
          <p className="aos-muted">No clients yet.</p>
        ) : (
          <ul className="aos-data-clients">
            {clients.map((c) => (
              <li key={c.client_id}>
                <span>
                  {c.name}{" "}
                  <span className="aos-muted">
                    · {count(c.campaigns ?? 0, "campaign")}
                  </span>
                </span>
                {edit && (
                  <button
                    type="button"
                    className="aos-btn aos-btn--link"
                    onClick={() => {
                      const name = window.prompt(
                        "New name for this client",
                        c.name,
                      );
                      if (name && name.trim() && name !== c.name)
                        void act(
                          () =>
                            client.renameDataClient(c.client_id, name.trim()),
                          "Couldn't rename the client.",
                        );
                    }}
                  >
                    Rename
                  </button>
                )}
                {summary.can_delete && (
                  <button
                    type="button"
                    className="aos-btn aos-btn--link aos-danger-text"
                    onClick={() => {
                      if (
                        window.confirm(
                          `Delete ${c.name} with its ${c.campaigns ?? 0} campaigns and all their results?`,
                        )
                      )
                        void act(
                          () => client.deleteDataClient(c.client_id),
                          "Couldn't delete the client.",
                        );
                    }}
                  >
                    Delete
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
        {edit && (
          <form
            className="aos-form aos-form--inline"
            onSubmit={(e) => void addClient(e)}
          >
            <label className="aos-field">
              <span className="aos-field__label">New client</span>
              <input
                value={newClient}
                onChange={(e) => setNewClient(e.target.value)}
                maxLength={200}
                required
              />
            </label>
            <button className="aos-btn">Add client</button>
          </form>
        )}
      </section>

      <section>
        <h3>Campaigns</h3>
        <div className="aos-row">
          {clients.length > 1 && (
            <label className="aos-inline-field">
              Client{" "}
              <select
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              >
                <option value="">All</option>
                {clients.map((c) => (
                  <option key={c.client_id} value={c.client_id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          {edit && clients.length > 0 && !editing && (
            <button
              type="button"
              className="aos-btn"
              onClick={() =>
                setEditing({
                  id: null,
                  draft: draftOf(undefined, filter || clients[0].client_id),
                })
              }
            >
              Add campaign
            </button>
          )}
        </div>

        {editing && (
          <form
            className="aos-form aos-data-campaign-form"
            onSubmit={(e) => void saveCampaign(e)}
            aria-label={editing.id ? "Edit campaign" : "Add campaign"}
          >
            <fieldset>
              <legend>{editing.id ? "Edit campaign" : "Add campaign"}</legend>
              <label className="aos-field">
                <span className="aos-field__label">Client</span>
                <select
                  value={editing.draft.client_id}
                  onChange={(e) => setDraft("client_id", e.target.value)}
                  required
                >
                  {clients.map((c) => (
                    <option key={c.client_id} value={c.client_id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="aos-field">
                <span className="aos-field__label">Name</span>
                <input
                  value={editing.draft.name}
                  onChange={(e) => setDraft("name", e.target.value)}
                  maxLength={200}
                  required
                />
              </label>
              <label className="aos-field">
                <span className="aos-field__label">Platform</span>
                <select
                  value={editing.draft.platform}
                  onChange={(e) => setDraft("platform", e.target.value)}
                  required
                >
                  <option value="">Choose…</option>
                  {summary.platforms.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="aos-field">
                <span className="aos-field__label">Status</span>
                <select
                  value={editing.draft.status}
                  onChange={(e) => setDraft("status", e.target.value)}
                >
                  {Object.entries(STATUS_LABEL).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </label>
              <label className="aos-field">
                <span className="aos-field__label">Budget</span>
                <input
                  type="number"
                  min={0}
                  step="any"
                  inputMode="decimal"
                  value={editing.draft.budget}
                  onChange={(e) => setDraft("budget", e.target.value)}
                />
                <span className="aos-field__hint">
                  Total for the flight. Needed for budget pacing questions.
                </span>
              </label>
              <div className="aos-row">
                <label className="aos-field">
                  <span className="aos-field__label">Flight start</span>
                  <input
                    type="date"
                    value={editing.draft.flight_start}
                    onChange={(e) => setDraft("flight_start", e.target.value)}
                  />
                </label>
                <label className="aos-field">
                  <span className="aos-field__label">Flight end</span>
                  <input
                    type="date"
                    value={editing.draft.flight_end}
                    min={editing.draft.flight_start || undefined}
                    onChange={(e) => setDraft("flight_end", e.target.value)}
                  />
                </label>
              </div>
              <div className="aos-row">
                <button className="aos-btn aos-btn--primary">Save</button>
                <button
                  type="button"
                  className="aos-btn"
                  onClick={() => setEditing(null)}
                >
                  Cancel
                </button>
              </div>
            </fieldset>
          </form>
        )}

        {shown.length === 0 ? (
          <p className="aos-muted">No campaigns yet.</p>
        ) : (
          <div className="aos-table-wrap">
            <table className="aos-table aos-data-campaigns">
              <thead>
                <tr>
                  <th scope="col">Campaign</th>
                  <th scope="col">Client</th>
                  <th scope="col">Platform</th>
                  <th scope="col">Status</th>
                  <th scope="col">Budget</th>
                  <th scope="col">Flight</th>
                  <th scope="col">
                    <span className="aos-sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {shown.map((c) => (
                  <tr key={c.campaign_id}>
                    <td>{c.name}</td>
                    <td>{clientName[c.client_id] ?? c.client_id}</td>
                    <td>{platformLabel(summary, c.platform)}</td>
                    <td>{STATUS_LABEL[c.status]}</td>
                    <td>{num(c.budget)}</td>
                    <td>
                      {c.flight_start
                        ? `${day(c.flight_start)} – ${day(c.flight_end)}`
                        : "–"}
                    </td>
                    <td className="aos-nowrap">
                      <button
                        type="button"
                        className="aos-btn aos-btn--link"
                        onClick={() => setResultsFor(c)}
                      >
                        Results
                      </button>
                      {edit && (
                        <>
                          <button
                            type="button"
                            className="aos-btn aos-btn--link"
                            onClick={() =>
                              setEditing({
                                id: c.campaign_id,
                                draft: draftOf(c),
                              })
                            }
                          >
                            Edit
                          </button>
                          <button
                            type="button"
                            className="aos-btn aos-btn--link aos-danger-text"
                            onClick={() => {
                              if (
                                window.confirm(
                                  `Delete ${c.name} and all its daily results?`,
                                )
                              )
                                void act(
                                  () =>
                                    client.deleteDataCampaign(c.campaign_id),
                                  "Couldn't delete the campaign.",
                                );
                            }}
                          >
                            Delete
                          </button>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {resultsFor && (
        <DailyResults
          key={resultsFor.campaign_id + version}
          client={client}
          campaign={resultsFor}
          canEdit={edit}
          onClose={() => setResultsFor(null)}
          onChange={onChange}
        />
      )}
    </>
  );
}

const emptyDay = (): { day: string } & Record<keyof DailyMetrics, string> => ({
  day: new Date(Date.now() - 86400000).toISOString().slice(0, 10),
  spend: "",
  impressions: "",
  clicks: "",
  conversions: "",
  revenue: "",
});

function DailyResults({
  client,
  campaign,
  canEdit,
  onClose,
  onChange,
}: {
  client: ChatApiClient;
  campaign: DataCampaign;
  canEdit: boolean;
  onClose: () => void;
  onChange: () => void;
}) {
  const [days, setDays] = useState<DailyResult[] | null>(null);
  const [form, setForm] = useState(emptyDay);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    client
      .listDailyResults(campaign.campaign_id)
      .then((r) => setDays(r.days))
      .catch((e) => setError(errorText(e, "Couldn't load the results.")));
  }, [client, campaign.campaign_id]);
  useEffect(load, [load]);

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await client.saveDailyResult(campaign.campaign_id, form.day, {
        spend: Number(form.spend || 0),
        impressions: Math.round(Number(form.impressions || 0)),
        clicks: Math.round(Number(form.clicks || 0)),
        conversions: Number(form.conversions || 0),
        revenue: Number(form.revenue || 0),
      });
      setForm(emptyDay());
      load();
      onChange();
    } catch (err) {
      setError(errorText(err, "Couldn't save that day."));
    }
  };

  return (
    <section
      aria-label={`Daily results for ${campaign.name}`}
      className="aos-data-daily"
    >
      <div className="aos-row aos-row--between">
        <h3>Daily results: {campaign.name}</h3>
        <button type="button" className="aos-btn" onClick={onClose}>
          Close
        </button>
      </div>
      {error && (
        <p className="aos-error" role="alert">
          {error}
        </p>
      )}
      {canEdit && (
        <form
          className="aos-form aos-form--inline"
          onSubmit={(e) => void save(e)}
        >
          <h4>Add or correct a day</h4>
          <label className="aos-field">
            <span className="aos-field__label">Date</span>
            <input
              type="date"
              value={form.day}
              onChange={(e) => setForm({ ...form, day: e.target.value })}
              required
            />
          </label>
          {METRICS.map((m) => (
            <label key={m} className="aos-field aos-field--narrow">
              <span className="aos-field__label">{FIELD_LABELS[m]}</span>
              <input
                type="number"
                min={0}
                step={m === "impressions" || m === "clicks" ? 1 : "any"}
                inputMode="decimal"
                value={form[m]}
                onChange={(e) => setForm({ ...form, [m]: e.target.value })}
              />
            </label>
          ))}
          <button className="aos-btn aos-btn--primary">Save day</button>
          <span className="aos-field__hint">
            Saving a date that already has results replaces them.
          </span>
        </form>
      )}
      {days === null ? (
        <p>Loading…</p>
      ) : days.length === 0 ? (
        <p className="aos-muted">No results saved for this campaign.</p>
      ) : (
        <div className="aos-table-wrap">
          <table className="aos-table">
            <caption className="aos-muted">Latest {days.length} days</caption>
            <thead>
              <tr>
                <th scope="col">Date</th>
                {METRICS.map((m) => (
                  <th key={m} scope="col">
                    {FIELD_LABELS[m]}
                  </th>
                ))}
                {canEdit && (
                  <th scope="col">
                    <span className="aos-sr-only">Actions</span>
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {days.map((d) => (
                <tr key={d.day}>
                  <td>{day(d.day)}</td>
                  {METRICS.map((m) => (
                    <td key={m}>{num(d[m])}</td>
                  ))}
                  {canEdit && (
                    <td className="aos-nowrap">
                      <button
                        type="button"
                        className="aos-btn aos-btn--link"
                        onClick={() =>
                          setForm({
                            day: d.day,
                            spend: String(d.spend),
                            impressions: String(d.impressions),
                            clicks: String(d.clicks),
                            conversions: String(d.conversions),
                            revenue: String(d.revenue),
                          })
                        }
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        className="aos-btn aos-btn--link aos-danger-text"
                        onClick={() => {
                          if (
                            window.confirm(
                              `Delete the results for ${day(d.day)}?`,
                            )
                          )
                            void client
                              .deleteDailyResult(campaign.campaign_id, d.day)
                              .then(() => {
                                load();
                                onChange();
                              })
                              .catch((e) =>
                                setError(
                                  errorText(e, "Couldn't delete that day."),
                                ),
                              );
                        }}
                      >
                        Delete
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

// --------------------------------------------------------------------------- history

function HistoryPanel({
  client,
  version,
}: {
  client: ChatApiClient;
  version: number;
}) {
  const [items, setItems] = useState<ImportHistoryItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    client
      .listImports()
      .then(setItems)
      .catch((e) =>
        setError(errorText(e, "Couldn't load the import history.")),
      );
  }, [client, version]);

  if (error)
    return (
      <p className="aos-error" role="alert">
        {error}
      </p>
    );
  if (!items) return <p>Loading…</p>;
  if (!items.length) return <p className="aos-muted">No files imported yet.</p>;
  return (
    <div className="aos-table-wrap">
      <table className="aos-table">
        <thead>
          <tr>
            <th scope="col">File</th>
            <th scope="col">By</th>
            <th scope="col">When</th>
            <th scope="col">Dates</th>
            <th scope="col">Result</th>
          </tr>
        </thead>
        <tbody>
          {items.map((i) => (
            <tr key={i.import_id}>
              <td>{i.filename}</td>
              <td>{i.by ?? "–"}</td>
              <td>
                {new Date(i.committed_at ?? i.created_at).toLocaleString()}
              </td>
              <td>
                {i.date_from ? `${day(i.date_from)} – ${day(i.date_to)}` : "–"}
              </td>
              <td>
                {i.status === "imported" && i.imported
                  ? `${count(i.imported.daily_rows, "row")} saved${i.imported.rows_rejected ? `, ${i.imported.rows_rejected} skipped` : ""}`
                  : "Not imported (preview only)"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// --------------------------------------------------------------------------- the field catalogue

/** Every field the organisation has: the core measures, and every other column kept from imports, with how each
 * adds up. Editors can correct a field's name, type, rule and description, or hide it. */
function FieldsPanel({
  client,
  version,
  platforms,
}: {
  client: ChatApiClient;
  version: number;
  platforms: { id: string; label: string }[];
}) {
  const platformName = (id: string) =>
    platforms.find((p) => p.id === id)?.label ?? id;
  const [data, setData] = useState<{
    core: CoreField[];
    fields: CatalogueField[];
    breakdowns?: Breakdown[];
    can_edit: boolean;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState<string | null>(null);

  useEffect(() => {
    client
      .listFields()
      .then(setData)
      .catch((e) => setError(errorText(e, "Couldn't load the fields.")));
  }, [client, version]);

  if (!data)
    return error ? <p className="aos-error">{error}</p> : <p>Loading…</p>;
  const q = query.trim().toLowerCase();
  const dims = data.fields.filter((f) => f.is_dimension);
  const figures = data.fields.filter((f) => !f.is_dimension);
  const levels = new Map((data.breakdowns ?? []).map((b) => [b.key, b]));
  const shown = figures.filter(
    (f) =>
      !q ||
      [f.label, f.key, ...f.aliases, ...f.platforms].some((t) =>
        t.toLowerCase().includes(q),
      ),
  );

  const save = async (key: string, changes: FieldChanges) => {
    setError(null);
    try {
      const updated = await client.updateField(key, changes);
      setData((d) =>
        d
          ? { ...d, fields: d.fields.map((f) => (f.key === key ? updated : f)) }
          : d,
      );
      setEditing(null);
    } catch (e) {
      setError(errorText(e, "Couldn't save the field."));
    }
  };

  return (
    <section>
      <h3>Fields</h3>
      <p className="aos-field__hint">
        The core measures are the same for everyone. Every other column from
        your imports is kept as a field, which the assistant, charts and
        dashboards can use. How a field adds up matters: spend adds up across
        days, impression share is an average weighted by impressions, and reach
        can't be added up at all.
      </p>
      {error && (
        <p className="aos-error" role="alert">
          {error}
        </p>
      )}
      <details>
        <summary>Core measures ({data.core.length})</summary>
        <ul className="aos-data-core">
          {data.core.map((f) => (
            <li key={f.key}>
              <strong>{f.label}</strong>{" "}
              <span className="aos-muted">· {f.how}</span>
            </li>
          ))}
        </ul>
      </details>
      {dims.length > 0 && (
        <section aria-label="Levels and breakdowns">
          <h4>Levels and breakdowns</h4>
          <p className="aos-field__hint">
            Rows below the campaign that you can report by. Each report is kept
            at its own level, and a chart reads one level only, so the same
            spend is never counted twice.
          </p>
          <div className="aos-table-wrap">
            <table className="aos-table aos-data-fields">
              <thead>
                <tr>
                  <th scope="col">Breakdown</th>
                  <th scope="col">Most common values</th>
                  <th scope="col">In reports at level</th>
                  <th scope="col">From columns</th>
                </tr>
              </thead>
              <tbody>
                {dims.map((d) => (
                  <tr key={d.key}>
                    <th scope="row">
                      {d.label}
                      <div className="aos-muted aos-small">{d.key}</div>
                    </th>
                    <td className="aos-small">
                      {levels.get(d.key)?.top_values.slice(0, 5).join(", ") ||
                        "–"}
                    </td>
                    <td className="aos-small">
                      {levels.get(d.key)?.levels.join("; ") || "–"}
                    </td>
                    <td className="aos-small">{d.aliases.join(", ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {figures.length === 0 ? (
        <p className="aos-muted">
          No other columns yet. Import an export with more columns and they'll
          appear here.
        </p>
      ) : (
        <>
          <label className="aos-field aos-field--search">
            <span className="aos-field__label">Find a field</span>
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="e.g. impression share"
            />
          </label>
          <p className="aos-muted">
            {count(shown.length, "field")}
            {shown.length !== figures.length ? ` of ${figures.length}` : ""}
          </p>
          <div className="aos-table-wrap">
            <table className="aos-table aos-data-fields">
              <thead>
                <tr>
                  <th scope="col">Field</th>
                  <th scope="col">Type</th>
                  <th scope="col">Across days and campaigns</th>
                  <th scope="col">Platforms</th>
                  <th scope="col">From columns</th>
                  {data.can_edit && (
                    <th scope="col">
                      <span className="aos-sr-only">Edit</span>
                    </th>
                  )}
                </tr>
              </thead>
              <tbody>
                {shown.map((f) =>
                  editing === f.key ? (
                    <tr key={f.key}>
                      <td colSpan={data.can_edit ? 6 : 5}>
                        <FieldForm
                          field={f}
                          onSave={(c) => void save(f.key, c)}
                          onCancel={() => setEditing(null)}
                        />
                      </td>
                    </tr>
                  ) : (
                    <tr
                      key={f.key}
                      className={f.hidden ? "is-hidden" : undefined}
                    >
                      <th scope="row">
                        {f.label}
                        {f.hidden && <span className="aos-tag">Hidden</span>}
                        <div className="aos-muted aos-small">{f.key}</div>
                        {f.description && (
                          <div className="aos-small">{f.description}</div>
                        )}
                      </th>
                      <td>{UNIT_LABELS[f.unit]}</td>
                      <td>{f.how}</td>
                      <td>{f.platforms.map(platformName).join(", ") || "–"}</td>
                      <td className="aos-small">{f.aliases.join(", ")}</td>
                      {data.can_edit && (
                        <td>
                          <button
                            type="button"
                            className="aos-btn aos-btn--link"
                            aria-label={`Edit ${f.label}`}
                            onClick={() => setEditing(f.key)}
                          >
                            Edit
                          </button>
                        </td>
                      )}
                    </tr>
                  ),
                )}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

function FieldForm({
  field,
  onSave,
  onCancel,
}: {
  field: CatalogueField;
  onSave: (c: FieldChanges) => void;
  onCancel: () => void;
}) {
  const [label, setLabel] = useState(field.label);
  const [unit, setUnit] = useState<FieldUnit>(field.unit);
  const [aggregation, setAggregation] = useState<FieldAggregation>(
    field.aggregation,
  );
  const [weight, setWeight] = useState<FieldWeight>(
    field.weight ?? "impressions",
  );
  const [description, setDescription] = useState(field.description ?? "");
  const [hidden, setHidden] = useState(field.hidden);
  const isText = field.unit === "text";
  const units = (Object.keys(UNIT_LABELS) as FieldUnit[]).filter(
    (u) => (u === "text") === isText,
  );
  const aggs = isText
    ? (["last", "none"] as FieldAggregation[])
    : (Object.keys(AGG_LABELS) as FieldAggregation[]);

  return (
    <form
      className="aos-form aos-form--inline"
      aria-label={`Edit ${field.label}`}
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        onSave({
          label: label.trim(),
          unit,
          aggregation,
          weight: aggregation === "weighted_avg" ? weight : null,
          description: description.trim() || null,
          hidden,
        });
      }}
    >
      <label className="aos-field">
        <span className="aos-field__label">Name</span>
        <input
          value={label}
          maxLength={200}
          required
          onChange={(e) => setLabel(e.target.value)}
        />
      </label>
      <label className="aos-field">
        <span className="aos-field__label">Type</span>
        <select
          value={unit}
          onChange={(e) => setUnit(e.target.value as FieldUnit)}
          disabled={isText}
        >
          {units.map((u) => (
            <option key={u} value={u}>
              {UNIT_LABELS[u]}
            </option>
          ))}
        </select>
      </label>
      <label className="aos-field">
        <span className="aos-field__label">Across days and campaigns</span>
        <select
          value={aggregation}
          onChange={(e) => setAggregation(e.target.value as FieldAggregation)}
        >
          {aggs.map((a) => (
            <option key={a} value={a}>
              {AGG_LABELS[a]}
            </option>
          ))}
        </select>
      </label>
      {aggregation === "weighted_avg" && (
        <label className="aos-field">
          <span className="aos-field__label">Weighted by</span>
          <select
            value={weight}
            onChange={(e) => setWeight(e.target.value as FieldWeight)}
          >
            {(Object.keys(WEIGHT_LABELS) as FieldWeight[]).map((w) => (
              <option key={w} value={w}>
                {WEIGHT_LABELS[w]}
              </option>
            ))}
          </select>
        </label>
      )}
      <label className="aos-field">
        <span className="aos-field__label">Description (optional)</span>
        <input
          value={description}
          maxLength={1000}
          onChange={(e) => setDescription(e.target.value)}
        />
      </label>
      <label className="aos-check">
        <input
          type="checkbox"
          checked={hidden}
          onChange={(e) => setHidden(e.target.checked)}
        />
        <span>Hide from charts and the assistant</span>
      </label>
      <div className="aos-row">
        <button type="submit" className="aos-btn aos-btn--primary">
          Save
        </button>
        <button type="button" className="aos-btn" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
