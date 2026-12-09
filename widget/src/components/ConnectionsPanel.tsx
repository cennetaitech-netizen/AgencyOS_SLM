import { useCallback, useEffect, useState } from "react";
import { ApiError, type ChatApiClient } from "../api/client";
import type {
  Connection,
  ConnectionAccount,
  ConnectorPlatform,
  DataClient,
  SyncRun,
} from "../types";

const errorText = (e: unknown, fallback: string) =>
  e instanceof ApiError && typeof e.detail === "string"
    ? e.detail
    : e instanceof Error && e.message
      ? e.message
      : fallback;
const when = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString() : "Never";
const day = (iso: string | null) =>
  iso
    ? new Date(iso + "T00:00:00").toLocaleDateString(undefined, {
        dateStyle: "medium",
      })
    : "–";

const STATUS: Record<Connection["status"], [string, string]> = {
  setup: ["Choose accounts", "aos-status--warn"],
  active: ["Connected", "aos-status--ok"],
  syncing: ["Pulling figures…", "aos-status--busy"],
  error: ["Last pull failed", "aos-status--bad"],
  reconnect: ["Connect again", "aos-status--bad"],
  paused: ["Paused", "aos-status--muted"],
};
const HISTORY: [number, string][] = [
  [30, "30 days"],
  [90, "90 days"],
  [180, "6 months"],
  [365, "1 year"],
  [730, "2 years"],
];

export interface ConnectionsPanelProps {
  client: ChatApiClient;
  /** A connection just made on the platform's sign-in page: opened for choosing its accounts. */
  initialConnection?: string;
  /** The platform sign-in didn't complete (from the return address). */
  connectionError?: string;
  onSynced?: () => void;
}

/** Ad platforms connected to the organisation: they pull figures on a schedule into the same data as imports. */
export function ConnectionsPanel({
  client,
  initialConnection,
  connectionError,
  onSynced,
}: ConnectionsPanelProps) {
  const [data, setData] = useState<{
    platforms: ConnectorPlatform[];
    connections: Connection[];
    can_manage: boolean;
  } | null>(null);
  const [error, setError] = useState<string | null>(connectionError ?? null);
  const [editing, setEditing] = useState<string | null>(
    initialConnection ?? null,
  );
  const [history, setHistory] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(
    () =>
      client
        .listConnectors()
        .then(setData)
        .catch((e) => setError(errorText(e, "Couldn't load the connections."))),
    [client],
  );
  useEffect(() => {
    void load();
  }, [load]);

  // While a pull is running, check back every few seconds.
  const running =
    data?.connections.some((c) => c.status === "syncing" || c.sync_requested) ??
    false;
  useEffect(() => {
    if (!running) return;
    const t = window.setInterval(() => {
      void load();
      onSynced?.();
    }, 3000);
    return () => window.clearInterval(t);
  }, [running, load, onSynced]);

  const act = async (label: string, fn: () => Promise<unknown>) => {
    setBusy(label);
    setError(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(errorText(e, "That didn't work."));
    } finally {
      setBusy(null);
    }
  };

  const connect = (p: ConnectorPlatform) =>
    act(`connect-${p.platform}`, async () => {
      const { authorize_url } = await client.startConnector(p.platform);
      window.location.assign(authorize_url);
    });

  if (!data)
    return error ? <p className="aos-error">{error}</p> : <p>Loading…</p>;
  if (!data.can_manage)
    return (
      <section>
        <h3>Connections</h3>
        <p className="aos-muted">
          Planners and admins who see every client connect ad platforms here.
        </p>
      </section>
    );

  return (
    <section className="aos-connections">
      <h3>Connections</h3>
      <p className="aos-field__hint">
        Connect an ad platform once and its figures arrive by themselves: the
        first pull loads past months, and each later pull also fetches the last
        few days again, because platforms revise them. Everything lands in the
        same data as your imports, with every column and breakdown kept.
      </p>
      {error && (
        <p className="aos-error" role="alert">
          {error}
        </p>
      )}

      <h4>Add a platform</h4>
      <ul className="aos-platforms">
        {data.platforms.map((p) => (
          <li key={p.platform} className="aos-platform">
            <div>
              <strong>{p.label}</strong>
              <div className="aos-muted aos-small">
                {p.configured
                  ? `Pulls ${p.levels.map((l) => l.label.toLowerCase()).join(", ")}.`
                  : p.note}
              </div>
            </div>
            {p.configured ? (
              <button
                type="button"
                className="aos-btn aos-btn--primary"
                disabled={!!busy}
                onClick={() => void connect(p)}
              >
                Connect
              </button>
            ) : (
              <span className="aos-tag">Needs setup</span>
            )}
          </li>
        ))}
      </ul>

      <h4>Connected</h4>
      {data.connections.length === 0 ? (
        <p className="aos-muted">Nothing connected yet.</p>
      ) : (
        <div className="aos-table-wrap">
          <table className="aos-table aos-connections__table">
            <thead>
              <tr>
                <th scope="col">Platform</th>
                <th scope="col">Accounts → client</th>
                <th scope="col">Status</th>
                <th scope="col">Last pull</th>
                <th scope="col">
                  <span className="aos-sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data.connections.map((c) => {
                const [label, cls] = STATUS[c.status] ?? [c.status, ""];
                return (
                  <tr key={c.connection_id}>
                    <th scope="row">
                      {c.platform_label}
                      <div className="aos-muted aos-small">{c.name}</div>
                    </th>
                    <td className="aos-small">
                      {c.accounts.length === 0
                        ? "None chosen yet"
                        : c.accounts.map((a) => (
                            <div key={a.id}>
                              {a.name} → <strong>{a.client_name}</strong>
                            </div>
                          ))}
                    </td>
                    <td>
                      <span className={`aos-status ${cls}`}>
                        {c.sync_requested && c.status === "active"
                          ? "Starting…"
                          : label}
                      </span>
                      {c.last_error && (
                        <div className="aos-error aos-small">
                          {c.last_error}
                        </div>
                      )}
                    </td>
                    <td className="aos-small">
                      {when(c.last_success_at)}
                      {c.synced_through && (
                        <div className="aos-muted">
                          Figures up to {day(c.synced_through)}
                        </div>
                      )}
                    </td>
                    <td className="aos-nowrap">
                      <button
                        type="button"
                        className="aos-btn aos-btn--link"
                        onClick={() =>
                          setEditing(
                            editing === c.connection_id
                              ? null
                              : c.connection_id,
                          )
                        }
                      >
                        {c.status === "setup" ? "Choose accounts" : "Settings"}
                      </button>
                      {c.status !== "setup" &&
                        c.status !== "reconnect" &&
                        c.status !== "paused" && (
                          <button
                            type="button"
                            className="aos-btn aos-btn--link"
                            disabled={!!busy || c.status === "syncing"}
                            onClick={() =>
                              void act("sync", () =>
                                client.syncConnection(c.connection_id),
                              )
                            }
                          >
                            Pull now
                          </button>
                        )}
                      {c.status === "reconnect" && (
                        <button
                          type="button"
                          className="aos-btn aos-btn--link"
                          onClick={() => {
                            const p = data.platforms.find(
                              (x) => x.platform === c.platform,
                            );
                            if (p) void connect(p);
                          }}
                        >
                          Connect again
                        </button>
                      )}
                      <button
                        type="button"
                        className="aos-btn aos-btn--link"
                        onClick={() =>
                          setHistory(
                            history === c.connection_id
                              ? null
                              : c.connection_id,
                          )
                        }
                      >
                        History
                      </button>
                      <button
                        type="button"
                        className="aos-btn aos-btn--link aos-danger-text"
                        onClick={() =>
                          window.confirm(
                            `Disconnect ${c.platform_label}? Figures already pulled stay in your data.`,
                          ) &&
                          void act("disconnect", () =>
                            client.disconnect(c.connection_id),
                          )
                        }
                      >
                        Disconnect
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {editing && data.connections.some((c) => c.connection_id === editing) && (
        <ConnectionSetup
          key={editing}
          client={client}
          connection={data.connections.find(
            (c) => c.connection_id === editing,
          )!}
          platform={data.platforms.find(
            (p) =>
              p.platform ===
              data.connections.find((c) => c.connection_id === editing)!
                .platform,
          )}
          onDone={() => {
            setEditing(null);
            void load();
          }}
          onError={setError}
        />
      )}
      {history && (
        <RunHistory key={history} client={client} connectionId={history} />
      )}
    </section>
  );
}

function ConnectionSetup({
  client,
  connection,
  platform,
  onDone,
  onError,
}: {
  client: ChatApiClient;
  connection: Connection;
  platform?: ConnectorPlatform;
  onDone: () => void;
  onError: (msg: string) => void;
}) {
  const [accounts, setAccounts] = useState<ConnectionAccount[] | null>(null);
  const [clients, setClients] = useState<DataClient[]>([]);
  const [chosen, setChosen] = useState<Record<string, string>>(
    Object.fromEntries(
      connection.accounts.map((a) => [a.id, a.client_name ?? ""]),
    ),
  );
  const [levels, setLevels] = useState<string[]>(connection.settings.levels);
  const [history, setHistory] = useState<number>(
    connection.settings.history_days ?? 90,
  );
  const [conversion, setConversion] = useState(
    connection.settings.conversion_action ?? "",
  );
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    client
      .connectorAccounts(connection.connection_id)
      .then(setAccounts)
      .catch((e) => onError(errorText(e, "Couldn't list the accounts.")));
    client
      .listDataClients()
      .then(setClients)
      .catch(() => undefined);
  }, [client, connection.connection_id, onError]);

  const toggle = (a: ConnectionAccount) =>
    setChosen((c) => {
      const next = { ...c };
      if (a.id in next) delete next[a.id];
      else next[a.id] = a.name;
      return next;
    });

  const ids = Object.keys(chosen);
  const ready = ids.length > 0 && ids.every((id) => chosen[id].trim());
  const save = async () => {
    setSaving(true);
    try {
      await client.updateConnection(connection.connection_id, {
        accounts: ids.map((id) => ({ id, client_name: chosen[id].trim() })),
        levels,
        history_days: history,
        ...(connection.platform === "meta"
          ? { conversion_action: conversion.trim() || null }
          : {}),
      });
      onDone();
    } catch (e) {
      onError(errorText(e, "Couldn't save the connection."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <section
      className="aos-connection-setup"
      aria-label={`Set up ${connection.platform_label}`}
    >
      <h4>
        {connection.status === "setup"
          ? `Choose ${connection.platform_label} accounts`
          : `${connection.platform_label} settings`}
      </h4>
      {accounts === null ? (
        <p>Asking {connection.platform_label} for your accounts…</p>
      ) : accounts.length === 0 ? (
        <p className="aos-muted">This sign-in can't see any ad accounts.</p>
      ) : (
        <div className="aos-table-wrap">
          <table className="aos-table">
            <thead>
              <tr>
                <th scope="col">Pull</th>
                <th scope="col">Account</th>
                <th scope="col">Client it belongs to</th>
              </tr>
            </thead>
            <tbody>
              {accounts.map((a) => (
                <tr key={a.id}>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={`Pull ${a.name}`}
                      checked={a.id in chosen}
                      onChange={() => toggle(a)}
                    />
                  </td>
                  <td>
                    {a.name}
                    <div className="aos-muted aos-small">
                      {a.id}
                      {a.currency ? ` · ${a.currency}` : ""}
                      {a.timezone ? ` · ${a.timezone}` : ""}
                    </div>
                  </td>
                  <td>
                    {a.id in chosen && (
                      <input
                        aria-label={`Client for ${a.name}`}
                        list="aos-connection-clients"
                        value={chosen[a.id]}
                        maxLength={200}
                        onChange={(e) =>
                          setChosen((c) => ({ ...c, [a.id]: e.target.value }))
                        }
                      />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <datalist id="aos-connection-clients">
            {clients.map((c) => (
              <option key={c.client_id} value={c.name} />
            ))}
          </datalist>
        </div>
      )}
      {platform && (
        <fieldset className="aos-connection-levels">
          <legend>What to pull</legend>
          {platform.levels.map((lv) => (
            <label key={lv.key} className="aos-check">
              <input
                type="checkbox"
                checked={lv.key === "campaign" || levels.includes(lv.key)}
                disabled={lv.key === "campaign"}
                onChange={(e) =>
                  setLevels((l) =>
                    e.target.checked
                      ? [...l, lv.key]
                      : l.filter((x) => x !== lv.key),
                  )
                }
              />
              <span>{lv.label}</span>
            </label>
          ))}
        </fieldset>
      )}
      <div className="aos-row">
        <label className="aos-field">
          <span className="aos-field__label">First pull goes back</span>
          <select
            value={history}
            onChange={(e) => setHistory(Number(e.target.value))}
          >
            {HISTORY.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        {connection.platform === "meta" && (
          <label className="aos-field">
            <span className="aos-field__label">
              Count as conversions (Meta action type)
            </span>
            <input
              value={conversion}
              placeholder="omni_purchase"
              maxLength={100}
              onChange={(e) => setConversion(e.target.value)}
            />
          </label>
        )}
      </div>
      <div className="aos-row">
        <button
          type="button"
          className="aos-btn aos-btn--primary"
          disabled={!ready || saving}
          onClick={() => void save()}
        >
          {connection.status === "setup" ? "Save and start pulling" : "Save"}
        </button>
        <button type="button" className="aos-btn" onClick={onDone}>
          Cancel
        </button>
        {!ready && ids.length > 0 && (
          <span className="aos-muted aos-small">
            Say which client each account belongs to.
          </span>
        )}
      </div>
    </section>
  );
}

function RunHistory({
  client,
  connectionId,
}: {
  client: ChatApiClient;
  connectionId: string;
}) {
  const [runs, setRuns] = useState<SyncRun[] | null>(null);
  useEffect(() => {
    client
      .connectionRuns(connectionId)
      .then(setRuns)
      .catch(() => setRuns([]));
  }, [client, connectionId]);
  if (!runs) return <p>Loading…</p>;
  return (
    <section aria-label="Pull history">
      <h4>Pull history</h4>
      {runs.length === 0 ? (
        <p className="aos-muted">No pulls yet.</p>
      ) : (
        <div className="aos-table-wrap">
          <table className="aos-table">
            <thead>
              <tr>
                <th scope="col">Started</th>
                <th scope="col">Kind</th>
                <th scope="col">Days</th>
                <th scope="col">Result</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => {
                const campaignDays = Object.values(r.summary ?? {}).reduce(
                  (n, acc) => {
                    const lv = (
                      acc as Record<string, { campaign_days?: number }>
                    ).campaign;
                    return n + (lv?.campaign_days ?? 0);
                  },
                  0,
                );
                return (
                  <tr key={r.run_id}>
                    <td>{when(r.started_at)}</td>
                    <td>
                      {r.kind === "first"
                        ? "First pull"
                        : r.kind === "manual"
                          ? "Pull now"
                          : "Scheduled"}
                    </td>
                    <td>
                      {r.date_from
                        ? `${day(r.date_from)} – ${day(r.date_to)}`
                        : "–"}
                    </td>
                    <td>
                      {r.status === "ok" ? (
                        `${campaignDays} campaign days`
                      ) : r.status === "running" ? (
                        "Running…"
                      ) : (
                        <span className="aos-error">{r.error}</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
