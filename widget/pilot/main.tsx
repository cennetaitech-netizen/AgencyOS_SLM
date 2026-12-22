// AgencyOS Assistant test site: testers sign in with an invite link (?invite=…); staff create links in "Testers".
import { StrictMode, useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import { AdminPage, AssistantPanel, BillingPage, ChatApiClient, FEEDBACK_REASONS, type Plan } from "../src";
import "./pilot.css";

const TOKEN_KEY = "aos.invite";
const STAFF_ROLE = "agencyos_staff";
const ADMIN_ROLE = "org_admin";

type Me = { user_id: string; org_id: string; display_name: string; roles: string[] };
type Page = "chat" | "billing" | "settings" | "testers" | "models" | "feedback" | "plans";
type ModelState = { available_models: string[]; default_model: string };
type CreatedInvite = { name: string; org_name: string; role: string; expires_at: string; link: string };

let memoryToken: string | null = null; // used when the browser blocks storage

function readToken(): string | null {
  const url = new URL(window.location.href);
  const fromUrl = url.searchParams.get("invite");
  if (fromUrl) {
    memoryToken = fromUrl;
    try {
      localStorage.setItem(TOKEN_KEY, fromUrl);
    } catch {
      /* storage blocked: keep it for this visit only */
    }
    url.searchParams.delete("invite"); // don't leave the link in the address bar or history
    window.history.replaceState(null, "", url.pathname + url.search + url.hash);
    return fromUrl;
  }
  try {
    return localStorage.getItem(TOKEN_KEY) ?? memoryToken;
  } catch {
    return memoryToken;
  }
}

function forgetToken() {
  memoryToken = null;
  try {
    localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* nothing stored */
  }
}

/** The organisation's name, from the invite itself (display only; the server checks the signature). */
function orgNameOf(token: string): string {
  try {
    const body = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    return JSON.parse(atob(body + "=".repeat((4 - (body.length % 4)) % 4))).org_name ?? "";
  } catch {
    return "";
  }
}

function Message({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <main className="pilot-message">
      <h1>{title}</h1>
      {children}
    </main>
  );
}

function Testers({ token }: { token: string }) {
  const [name, setName] = useState("");
  const [org, setOrg] = useState("");
  const [role, setRole] = useState("org_admin");
  const [days, setDays] = useState("30");
  const [model, setModel] = useState("");
  const models = useModels(token);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [created, setCreated] = useState<CreatedInvite[]>([]);
  const [copied, setCopied] = useState("");

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const resp = await fetch("/chat/admin/invites", {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ name, org_name: org, role, days: Number(days), model: model || null }),
      });
      const body = await resp.json();
      if (!resp.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Couldn't create the link.");
      setCreated((c) => [{ ...body, link: window.location.origin + body.path }, ...c]);
      setName("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't create the link.");
    } finally {
      setBusy(false);
    }
  }

  async function copy(link: string) {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(link);
    } catch {
      setCopied("");
    }
  }

  return (
    <section className="pilot-card">
      <h2>Invite testers</h2>
      <p className="pilot-muted">
        Each link signs in one person. People with the same organisation name share a balance, settings and chat
        approvals. Creating a link also switches the assistant on for that organisation.
      </p>
      <form className="pilot-form" onSubmit={submit}>
        <label>
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} />
        </label>
        <label>
          Organisation
          <input value={org} onChange={(e) => setOrg(e.target.value)} required maxLength={120} placeholder="e.g. Acme Media" />
        </label>
        <label>
          Role
          <select value={role} onChange={(e) => setRole(e.target.value)}>
            <option value="org_admin">Org admin: chat, billing and settings</option>
            <option value="planner">Planner: chat and billing</option>
            <option value="staff">AgencyOS staff: everything, and can invite others</option>
          </select>
        </label>
        {models.data && models.data.available_models.length > 1 && (
          <label>
            Model for this organisation
            <select value={model} onChange={(e) => setModel(e.target.value)}>
              <option value="">Default ({models.data.default_model})</option>
              {models.data.available_models.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          Valid for (days)
          <input type="number" min={1} max={365} value={days} onChange={(e) => setDays(e.target.value)} required />
        </label>
        <button className="aos-btn aos-btn--primary" disabled={busy}>
          {busy ? "Creating…" : "Create link"}
        </button>
      </form>
      {error && <p className="pilot-error" role="alert">{error}</p>}
      {created.length > 0 && (
        <>
          <h3>Links created now</h3>
          <p className="pilot-muted">
            Anyone with a link can sign in as that tester, so send each one privately. Links aren't shown again after
            you leave this page.
          </p>
          <ul className="pilot-links">
            {created.map((c) => (
              <li key={c.link}>
                <div>
                  <strong>{c.name}</strong> · {c.org_name} · {c.role.replace("_", " ")} · until{" "}
                  {new Date(c.expires_at).toLocaleDateString()}
                </div>
                <div className="pilot-link-row">
                  <input readOnly value={c.link} aria-label={`Invite link for ${c.name}`} onFocus={(e) => e.target.select()} />
                  <button type="button" className="aos-btn" onClick={() => copy(c.link)}>
                    {copied === c.link ? "Copied" : "Copy"}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function useModels(token: string) {
  const [data, setData] = useState<ModelState | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    setError("");
    try {
      const resp = await fetch("/chat/admin/model-rollout", { headers: { Authorization: `Bearer ${token}` } });
      if (!resp.ok) throw new Error();
      setData(await resp.json());
    } catch {
      setError("Couldn't load the models.");
    }
  }, [token]);
  useEffect(() => {
    void load();
  }, [load]);
  return { data, error, reload: load };
}

function Models({ token }: { token: string }) {
  const models = useModels(token);
  const [choice, setChoice] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    setSaved("");
    try {
      const resp = await fetch("/chat/admin/model-rollout/production", {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ model: choice }),
      });
      const body = await resp.json();
      if (!resp.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Couldn't change the model.");
      setSaved(choice);
      await models.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't change the model.");
    } finally {
      setBusy(false);
    }
  }

  const current = models.data?.default_model ?? "";
  return (
    <section className="pilot-card">
      <h2>Models</h2>
      <p className="pilot-muted">
        The default model answers every organisation that hasn't been given its own. To give an organisation its own
        model, pick it when you create its tester link in Testers. Models are added in the server settings
        (Gemini key, Ollama address or other hosts in .env.testsite).
      </p>
      {models.error && <p className="pilot-error" role="alert">{models.error}</p>}
      {models.data && (
        <form className="pilot-form" onSubmit={save}>
          <label>
            Default model
            <select value={choice || current} onChange={(e) => setChoice(e.target.value)}>
              {models.data.available_models.map((m) => (
                <option key={m} value={m}>
                  {m}
                  {m === current ? " (current)" : ""}
                </option>
              ))}
            </select>
          </label>
          <button className="aos-btn aos-btn--primary" disabled={busy || !choice || choice === current}>
            {busy ? "Saving…" : "Use for everyone"}
          </button>
        </form>
      )}
      {saved && <p className="pilot-muted">Saved: new messages are answered by {saved}.</p>}
      {error && <p className="pilot-error" role="alert">{error}</p>}
    </section>
  );
}

type ReviewItem = { message_id: string; created_at: string; question: string; answer: string; reason?: string | null; comment?: string | null; flags?: Record<string, unknown> | null };
type Review = { ratings: { up: number; down: number; up_pct: number | null }; down_rated: ReviewItem[]; flagged: ReviewItem[] };

const REASON_LABEL = Object.fromEntries(FEEDBACK_REASONS);
const SHOW = 20;

function isoDay(d: Date) {
  return d.toISOString().slice(0, 10);
}

function Feedback({ token }: { token: string }) {
  const [days, setDays] = useState(7);
  const [review, setReview] = useState<Review | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const to = new Date();
    const from = new Date(to.getTime() - (days - 1) * 86400000);
    setError("");
    fetch(`/chat/admin/quality-review?date_from=${isoDay(from)}&date_to=${isoDay(to)}&sample=0`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(async (r) => {
        if (!r.ok) throw new Error(String(r.status));
        setReview(await r.json());
      })
      .catch(() => setError("Couldn't load feedback."));
  }, [token, days]);

  const items = (list: ReviewItem[], showReason: boolean) => (
    <ul className="pilot-feedback">
      {list.slice(0, SHOW).map((it) => (
        <li key={it.message_id}>
          <div className="pilot-muted">{new Date(it.created_at).toLocaleString()}</div>
          <div><strong>Asked:</strong> {it.question || "–"}</div>
          <div><strong>Answer:</strong> {it.answer.length > 400 ? it.answer.slice(0, 400) + "…" : it.answer}</div>
          {showReason && (it.reason || it.comment) && (
            <div className="pilot-feedback-why">
              <strong>Tester said:</strong>{" "}
              {[it.reason && (REASON_LABEL[it.reason] ?? it.reason), it.comment].filter(Boolean).join(" · ")}
            </div>
          )}
          {!showReason && it.flags && <div className="pilot-muted">Check: {Object.keys(it.flags).join(", ")}</div>}
        </li>
      ))}
    </ul>
  );

  return (
    <section className="pilot-card">
      <h2>Feedback</h2>
      <label className="pilot-inline">
        Period{" "}
        <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
          <option value={1}>Today</option>
          <option value={7}>Last 7 days</option>
          <option value={30}>Last 30 days</option>
        </select>
      </label>
      {error && <p className="pilot-error" role="alert">{error}</p>}
      {review && (
        <>
          <p>
            👍 {review.ratings.up} · 👎 {review.ratings.down}
            {review.ratings.up_pct !== null && <span className="pilot-muted"> ({review.ratings.up_pct}% positive)</span>}
          </p>
          <h3>Answers rated 👎 ({review.down_rated.length}{review.down_rated.length > SHOW ? `, newest ${SHOW} shown` : ""})</h3>
          {review.down_rated.length ? items(review.down_rated, true) : <p className="pilot-muted">None.</p>}
          <h3>
            Answers the automatic checks flagged ({review.flagged.length >= 200 ? "200+" : review.flagged.length}
            {review.flagged.length > SHOW ? `, newest ${SHOW} shown` : ""})
          </h3>
          <p className="pilot-muted">For example, a figure in the answer that doesn't match the data the assistant looked up.</p>
          {review.flagged.length ? items(review.flagged, false) : <p className="pilot-muted">None.</p>}
        </>
      )}
    </section>
  );
}


const EMPTY_PLAN = { plan_id: "", name: "", fee: "", currency: "INR", tokens: "", overage: false, overage_price: "" };

function Plans({ token }: { token: string }) {
  const [plans, setPlans] = useState<Plan[] | null>(null);
  const [form, setForm] = useState(EMPTY_PLAN);
  const [msg, setMsg] = useState<{ ok?: string; error?: string }>({});
  const headers = { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };

  const load = useCallback(async () => {
    const r = await fetch("/chat/plans", { headers: { Authorization: `Bearer ${token}` } });
    if (r.ok) setPlans((await r.json()).plans);
    else setMsg({ error: "Couldn't load plans." });
  }, [token]);
  useEffect(() => {
    void load();
  }, [load]);

  const set = (k: keyof typeof EMPTY_PLAN) => (e: { target: { value: string; checked?: boolean } }) =>
    setForm((f) => ({ ...f, [k]: k === "overage" ? Boolean(e.target.checked) : e.target.value }));

  const save = async (body: Record<string, unknown>, id: string, done: string) => {
    setMsg({});
    const r = await fetch(`/chat/admin/plans/${encodeURIComponent(id)}`, { method: "PUT", headers, body: JSON.stringify(body) });
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      setMsg({ error: typeof d.detail === "string" ? d.detail : "Check the plan's fields and try again." });
      return false;
    }
    setMsg({ ok: done });
    await load();
    return true;
  };

  async function submit(e: FormEvent) {
    e.preventDefault();
    const id = form.plan_id.trim().toLowerCase().replace(/[^a-z0-9_-]+/g, "-");
    if (!id) return setMsg({ error: "Give the plan a short ID, e.g. starter." });
    const body = {
      name: form.name.trim(),
      monthly_fee_minor: Math.round(Number(form.fee) * 100),
      currency: form.currency.trim().toUpperCase(),
      monthly_included_tokens: Math.round(Number(form.tokens) * 1_000_000),
      overage_allowed: form.overage,
      price_per_1m_tokens_minor: form.overage ? Math.round(Number(form.overage_price) * 100) : null,
    };
    if (await save(body, id, `Saved ${body.name}. Org admins can subscribe to it now.`)) setForm(EMPTY_PLAN);
  }

  const edit = (p: Plan) =>
    setForm({
      plan_id: p.plan_id,
      name: p.name,
      fee: String(p.monthly_fee_minor / 100),
      currency: p.currency,
      tokens: String(p.monthly_included_tokens / 1_000_000),
      overage: p.overage_allowed,
      overage_price: p.price_per_1m_tokens_minor ? String(p.price_per_1m_tokens_minor / 100) : "",
    });

  const hide = (p: Plan) =>
    save(
      {
        name: p.name,
        monthly_fee_minor: p.monthly_fee_minor,
        currency: p.currency,
        monthly_included_tokens: p.monthly_included_tokens,
        overage_allowed: p.overage_allowed,
        price_per_1m_tokens_minor: p.price_per_1m_tokens_minor,
        active: false,
      },
      p.plan_id,
      `${p.name} is no longer offered. Current subscribers keep it until they change plan.`,
    );

  const money = (minor: number, cur: string) =>
    new Intl.NumberFormat(undefined, { style: "currency", currency: cur, maximumFractionDigits: 2 }).format(minor / 100);

  return (
    <section className="pilot-card">
      <h2>Plans</h2>
      <p className="pilot-muted">
        The monthly plans org admins can choose in Settings, under Plan &amp; spend. During the pilot, usage is free and
        tokens are only counted. Subscribing creates an invoice, which staff confirm by hand.
      </p>
      {plans && plans.length > 0 ? (
        <table className="pilot-table">
          <thead>
            <tr>
              <th>Plan</th>
              <th>Monthly fee</th>
              <th>Tokens included</th>
              <th>After that</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {plans.map((p) => (
              <tr key={p.plan_id}>
                <td>
                  <strong>{p.name}</strong> <span className="pilot-muted">({p.plan_id})</span>
                </td>
                <td>{money(p.monthly_fee_minor, p.currency)}</td>
                <td>{(p.monthly_included_tokens / 1_000_000).toLocaleString()}M</td>
                <td>
                  {p.overage_allowed && p.price_per_1m_tokens_minor
                    ? `${money(p.price_per_1m_tokens_minor, p.currency)} per 1M`
                    : "Stops"}
                </td>
                <td className="pilot-row-actions">
                  <button type="button" className="aos-btn" onClick={() => edit(p)}>
                    Edit
                  </button>
                  <button type="button" className="aos-btn" onClick={() => void hide(p)}>
                    Stop offering
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        plans && <p>No plans yet. Add the first one below.</p>
      )}
      <h3>{form.plan_id && plans?.some((p) => p.plan_id === form.plan_id) ? `Edit ${form.name}` : "Add a plan"}</h3>
      <form className="pilot-form" onSubmit={submit}>
        <label>
          Plan ID
          <input value={form.plan_id} onChange={set("plan_id")} required maxLength={64} placeholder="e.g. starter" />
        </label>
        <label>
          Name
          <input value={form.name} onChange={set("name")} required maxLength={80} placeholder="e.g. Starter" />
        </label>
        <label>
          Monthly fee
          <input type="number" min={0} step="0.01" value={form.fee} onChange={set("fee")} required placeholder="e.g. 4999" />
        </label>
        <label>
          Currency
          <input value={form.currency} onChange={set("currency")} required minLength={3} maxLength={3} />
        </label>
        <label>
          Tokens included per month (millions)
          <input type="number" min={0} step="0.1" value={form.tokens} onChange={set("tokens")} required placeholder="e.g. 2" />
        </label>
        <label className="pilot-check">
          <input type="checkbox" checked={form.overage} onChange={set("overage")} />
          Allow use beyond the allowance, billed per 1M tokens
        </label>
        {form.overage && (
          <label>
            Price per 1M extra tokens
            <input type="number" min={0.01} step="0.01" value={form.overage_price} onChange={set("overage_price")} required />
          </label>
        )}
        <div className="pilot-row-actions">
          <button className="aos-btn aos-btn--primary">Save plan</button>
          {form.plan_id && (
            <button type="button" className="aos-btn" onClick={() => setForm(EMPTY_PLAN)}>
              Clear
            </button>
          )}
        </div>
      </form>
      {msg.ok && <p className="pilot-ok" role="status">{msg.ok}</p>}
      {msg.error && <p className="pilot-error" role="alert">{msg.error}</p>}
    </section>
  );
}

function App() {
  const [token, setToken] = useState<string | null>(() => readToken());
  const [me, setMe] = useState<Me | null>(null);
  const [state, setState] = useState<"checking" | "ready" | "invalid" | "offline">("checking");
  const [page, setPage] = useState<Page>("chat");

  const client = useMemo(
    () => new ChatApiClient({ baseUrl: "", getHeaders: (): Record<string, string> => (token ? { Authorization: `Bearer ${token}` } : {}) }),
    [token],
  );

  const check = useCallback(async () => {
    if (!token) return;
    setState("checking");
    try {
      const resp = await fetch("/chat/me", { headers: { Authorization: `Bearer ${token}` } });
      if (resp.status === 401) {
        setState("invalid");
        return;
      }
      if (!resp.ok) throw new Error(String(resp.status));
      setMe(await resp.json());
      setState("ready");
    } catch {
      setState("offline");
    }
  }, [token]);

  useEffect(() => {
    void check();
  }, [check]);

  const signOut = () => {
    forgetToken();
    setToken(null);
    setMe(null);
  };

  if (!token) {
    return (
      <Message title="AgencyOS Assistant test site">
        <p>Open the invite link you were sent to sign in. Each link is personal.</p>
        <p className="pilot-muted">No link? Ask the AgencyOS team for one.</p>
      </Message>
    );
  }
  if (state === "invalid") {
    return (
      <Message title="This invite link doesn't work">
        <p>It has expired or been withdrawn. Ask the AgencyOS team for a new one.</p>
        <button className="aos-btn" onClick={signOut}>
          Forget this link
        </button>
      </Message>
    );
  }
  if (state === "offline") {
    return (
      <Message title="Can't reach the assistant">
        <p>The test site may be starting up. This can take a minute.</p>
        <button className="aos-btn aos-btn--primary" onClick={() => void check()}>
          Try again
        </button>
      </Message>
    );
  }
  if (state === "checking" || !me) return <Message title="Signing you in…">{null}</Message>;

  const isStaff = me.roles.includes(STAFF_ROLE);
  const canSettings = isStaff || me.roles.includes(ADMIN_ROLE);
  const tabs: [Page, string][] = [
    ["chat", "Chat"],
    ["billing", "Billing"],
    ...(canSettings ? ([["settings", "Settings"]] as [Page, string][]) : []),
    ...(isStaff
      ? ([
          ["testers", "Testers"],
          ["models", "Models"],
          ["plans", "Plans"],
          ["feedback", "Feedback"],
        ] as [Page, string][])
      : []),
  ];
  const orgName = orgNameOf(token);

  return (
    <div className="pilot">
      <header className="pilot-header">
        <div className="pilot-brand">
          AgencyOS Assistant <span className="pilot-badge">Test</span>
        </div>
        <nav className="pilot-tabs" aria-label="Sections">
          {tabs.map(([id, label]) => (
            <button
              key={id}
              className={page === id ? "is-active" : undefined}
              aria-current={page === id ? "page" : undefined}
              onClick={() => setPage(id)}
            >
              {label}
            </button>
          ))}
        </nav>
        <div className="pilot-user">
          <span>
            {me.display_name}
            {orgName && <span className="pilot-muted"> · {orgName}</span>}
          </span>
          <button className="aos-btn aos-btn--link" onClick={signOut}>
            Sign out
          </button>
        </div>
      </header>
      <p className="pilot-banner">
        Test version: campaign figures are sample data, not your real accounts. Rate answers with 👍 / 👎 to tell us
        what worked.
      </p>
      <main className={page === "chat" ? "pilot-main pilot-main--chat" : "pilot-main"}>
        {page === "chat" && <AssistantPanel key={me.user_id} client={client} onBuyTokens={() => setPage("billing")} />}
        {page === "billing" && <BillingPage key={me.user_id} client={client} />}
        {page === "settings" && <AdminPage key={me.user_id} client={client} />}
        {page === "testers" && <Testers token={token} />}
        {page === "models" && <Models token={token} />}
        {page === "feedback" && <Feedback token={token} />}
        {page === "plans" && <Plans token={token} />}
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
