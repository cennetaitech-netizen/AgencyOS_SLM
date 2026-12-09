// AgencyOS Assistant web app. With user accounts (CHAT_AUTH_PROVIDER=accounts) people sign in with SSO or a password
// and ask agencies for access; otherwise testers sign in with an invite link (?invite=…) that staff create in "Testers".
import {
  StrictMode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { createRoot } from "react-dom/client";
import {
  AdminPage,
  AgenciesPage,
  ApiError,
  AssistantPanel,
  BillingPage,
  ChangePassword,
  ChatApiClient,
  DashboardsPage,
  DataPage,
  takeConnectionReturn,
  FEEDBACK_REASONS,
  RequestAccess,
  SignIn,
  TeamPage,
  type AccountMe,
} from "../src";
import "./pilot.css";

const TOKEN_KEY = "aos.invite";
const STAFF_ROLE = "agencyos_staff";
const ADMIN_ROLE = "org_admin";

type Me = {
  user_id: string;
  org_id: string;
  display_name: string;
  roles: string[];
};
type Page =
  | "chat"
  | "dashboards"
  | "data"
  | "billing"
  | "settings"
  | "team"
  | "agencies"
  | "join"
  | "password"
  | "testers"
  | "feedback";
type CreatedInvite = {
  name: string;
  org_name: string;
  role: string;
  expires_at: string;
  link: string;
};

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
    return (
      JSON.parse(atob(body + "=".repeat((4 - (body.length % 4)) % 4)))
        .org_name ?? ""
    );
  } catch {
    return "";
  }
}

const NAV_KEY = "aos.nav";
const BANNER =
  "Test version: the assistant answers from the campaign data in the Data tab. Use sample data or exports you're " +
  "allowed to share for testing. Rate answers with 👍 / 👎 to tell us what worked.";

function useNarrow(query = "(max-width: 720px)"): boolean {
  const [narrow, setNarrow] = useState(
    () =>
      typeof window.matchMedia === "function" &&
      window.matchMedia(query).matches,
  );
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia(query);
    const on = () => setNarrow(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [query]);
  return narrow;
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  return (
    (
      (parts[0]?.[0] ?? "") +
      (parts.length > 1 ? parts[parts.length - 1][0] : "")
    ).toUpperCase() || "?"
  );
}

/** Top right: only the signed-in person's name; clicking it opens their options (agency, password, sign out). */
function UserMenu({ name, children }: { name: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) =>
      ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  return (
    <div className="pilot-usermenu" ref={ref}>
      <button
        type="button"
        className="pilot-usermenu__button"
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls="pilot-usermenu"
        onClick={() => setOpen((o) => !o)}
      >
        <span className="pilot-avatar" aria-hidden="true">
          {initials(name)}
        </span>
        <span className="pilot-usermenu__name">{name}</span>
        <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
          <path
            d="m3 4.5 3 3 3-3"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </button>
      {open && (
        <div
          id="pilot-usermenu"
          className="pilot-usermenu__panel"
          role="group"
          aria-label={`${name}'s options`}
          // Choosing an option closes the menu (changing the agency dropdown doesn't need a click to close).
          onClick={(e) =>
            (e.target as HTMLElement).closest("button") && setOpen(false)
          }
        >
          {children}
        </div>
      )}
    </div>
  );
}

/** The page frame: sections in a left sidebar that opens and closes. On a wide screen the choice is
 * remembered; on a phone the sidebar slides over the page and closes once a section is chosen. */
function Shell({
  tabs,
  page,
  onPage,
  user,
  menu,
  children,
}: {
  tabs: [Page, string][];
  page: Page;
  onPage: (p: Page) => void;
  /** The signed-in person's name, shown at the top right. */
  user: string;
  /** What opens under it: the agency, account options, sign out. */
  menu: ReactNode;
  children: ReactNode;
}) {
  const narrow = useNarrow();
  const [open, setOpen] = useState(() => stored(NAV_KEY) !== "closed");
  const [drawer, setDrawer] = useState(false);
  const shown = narrow ? drawer : open;
  const toggle = () => {
    if (narrow) setDrawer((d) => !d);
    else {
      remember(NAV_KEY, open ? "closed" : "open");
      setOpen(!open);
    }
  };
  useEffect(() => {
    if (!narrow || !drawer) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setDrawer(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [narrow, drawer]);
  const title =
    tabs.find(([id]) => id === page)?.[1] ??
    (page === "join"
      ? "Join an agency"
      : page === "password"
        ? "Password"
        : "");

  return (
    <div
      className={`pilot ${shown ? "pilot--nav-open" : "pilot--nav-closed"}${narrow ? " pilot--narrow" : ""}`}
    >
      {shown && (
        <aside id="pilot-nav" className="pilot-side" aria-label="Menu">
          <div className="pilot-brand">
            AgencyOS Assistant <span className="pilot-badge">Test</span>
          </div>
          <nav className="pilot-side__nav" aria-label="Sections">
            {tabs.map(([id, label]) => (
              <button
                key={id}
                className={page === id ? "is-active" : undefined}
                aria-current={page === id ? "page" : undefined}
                onClick={() => {
                  onPage(id);
                  if (narrow) setDrawer(false);
                }}
              >
                {label}
              </button>
            ))}
          </nav>
        </aside>
      )}
      {narrow && drawer && (
        <div
          className="pilot-scrim"
          aria-hidden="true"
          onClick={() => setDrawer(false)}
        />
      )}
      <div className="pilot-body">
        <header className="pilot-topbar">
          <button
            type="button"
            className="pilot-navtoggle"
            aria-controls="pilot-nav"
            aria-expanded={shown}
            aria-label={shown ? "Close menu" : "Open menu"}
            title={shown ? "Close menu" : "Open menu"}
            onClick={toggle}
          >
            <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
              {shown && !narrow ? (
                <path
                  d="M11 4 6 9l5 5"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              ) : (
                <path
                  d="M3 5h12M3 9h12M3 13h12"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                />
              )}
            </svg>
          </button>
          {!shown && (
            <span className="pilot-brand pilot-brand--small">
              AgencyOS Assistant <span className="pilot-badge">Test</span>
            </span>
          )}
          <h1 className="pilot-topbar__title">{title}</h1>
          <UserMenu name={user}>{menu}</UserMenu>
        </header>
        <p className="pilot-banner">{BANNER}</p>
        <main
          className={
            page === "chat" ? "pilot-main pilot-main--chat" : "pilot-main"
          }
        >
          {children}
        </main>
      </div>
    </div>
  );
}

function Message({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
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
        headers: {
          Authorization: `Bearer ${token}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ name, org_name: org, role, days: Number(days) }),
      });
      const body = await resp.json();
      if (!resp.ok)
        throw new Error(
          typeof body.detail === "string"
            ? body.detail
            : "Couldn't create the link.",
        );
      setCreated((c) => [
        { ...body, link: window.location.origin + body.path },
        ...c,
      ]);
      setName("");
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Couldn't create the link.",
      );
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
        Each link signs in one person. People with the same organisation name
        share a balance, settings and chat approvals. Creating a link also
        switches the assistant on for that organisation.
      </p>
      <form className="pilot-form" onSubmit={submit}>
        <label>
          Name
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            required
            maxLength={80}
          />
        </label>
        <label>
          Organisation
          <input
            value={org}
            onChange={(e) => setOrg(e.target.value)}
            required
            maxLength={120}
            placeholder="e.g. Acme Media"
          />
        </label>
        <label>
          Role
          <select value={role} onChange={(e) => setRole(e.target.value)}>
            <option value="org_admin">
              Org admin: chat, billing and settings
            </option>
            <option value="planner">Planner: chat and billing</option>
            <option value="staff">
              AgencyOS staff: everything, and can invite others
            </option>
          </select>
        </label>
        <label>
          Valid for (days)
          <input
            type="number"
            min={1}
            max={365}
            value={days}
            onChange={(e) => setDays(e.target.value)}
            required
          />
        </label>
        <button className="aos-btn aos-btn--primary" disabled={busy}>
          {busy ? "Creating…" : "Create link"}
        </button>
      </form>
      {error && (
        <p className="pilot-error" role="alert">
          {error}
        </p>
      )}
      {created.length > 0 && (
        <>
          <h3>Links created now</h3>
          <p className="pilot-muted">
            Anyone with a link can sign in as that tester, so send each one
            privately. Links aren't shown again after you leave this page.
          </p>
          <ul className="pilot-links">
            {created.map((c) => (
              <li key={c.link}>
                <div>
                  <strong>{c.name}</strong> · {c.org_name} ·{" "}
                  {c.role.replace("_", " ")} · until{" "}
                  {new Date(c.expires_at).toLocaleDateString()}
                </div>
                <div className="pilot-link-row">
                  <input
                    readOnly
                    value={c.link}
                    aria-label={`Invite link for ${c.name}`}
                    onFocus={(e) => e.target.select()}
                  />
                  <button
                    type="button"
                    className="aos-btn"
                    onClick={() => copy(c.link)}
                  >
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

type ReviewItem = {
  message_id: string;
  created_at: string;
  question: string;
  answer: string;
  reason?: string | null;
  comment?: string | null;
  flags?: Record<string, unknown> | null;
};
type Review = {
  ratings: { up: number; down: number; up_pct: number | null };
  down_rated: ReviewItem[];
  flagged: ReviewItem[];
};

const REASON_LABEL = Object.fromEntries(FEEDBACK_REASONS);
const SHOW = 20;

function isoDay(d: Date) {
  return d.toISOString().slice(0, 10);
}

function Feedback({ headers }: { headers: Record<string, string> }) {
  const [days, setDays] = useState(7);
  const [review, setReview] = useState<Review | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const to = new Date();
    const from = new Date(to.getTime() - (days - 1) * 86400000);
    setError("");
    fetch(
      `/chat/admin/quality-review?date_from=${isoDay(from)}&date_to=${isoDay(to)}&sample=0`,
      {
        headers,
      },
    )
      .then(async (r) => {
        if (!r.ok) throw new Error(String(r.status));
        setReview(await r.json());
      })
      .catch(() => setError("Couldn't load feedback."));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(headers), days]);

  const items = (list: ReviewItem[], showReason: boolean) => (
    <ul className="pilot-feedback">
      {list.slice(0, SHOW).map((it) => (
        <li key={it.message_id}>
          <div className="pilot-muted">
            {new Date(it.created_at).toLocaleString()}
          </div>
          <div>
            <strong>Asked:</strong> {it.question || "–"}
          </div>
          <div>
            <strong>Answer:</strong>{" "}
            {it.answer.length > 400 ? it.answer.slice(0, 400) + "…" : it.answer}
          </div>
          {showReason && (it.reason || it.comment) && (
            <div className="pilot-feedback-why">
              <strong>Tester said:</strong>{" "}
              {[it.reason && (REASON_LABEL[it.reason] ?? it.reason), it.comment]
                .filter(Boolean)
                .join(" · ")}
            </div>
          )}
          {!showReason && it.flags && (
            <div className="pilot-muted">
              Check: {Object.keys(it.flags).join(", ")}
            </div>
          )}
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
      {error && (
        <p className="pilot-error" role="alert">
          {error}
        </p>
      )}
      {review && (
        <>
          <p>
            👍 {review.ratings.up} · 👎 {review.ratings.down}
            {review.ratings.up_pct !== null && (
              <span className="pilot-muted">
                {" "}
                ({review.ratings.up_pct}% positive)
              </span>
            )}
          </p>
          <h3>
            Answers rated 👎 ({review.down_rated.length}
            {review.down_rated.length > SHOW ? `, newest ${SHOW} shown` : ""})
          </h3>
          {review.down_rated.length ? (
            items(review.down_rated, true)
          ) : (
            <p className="pilot-muted">None.</p>
          )}
          <h3>
            Answers the automatic checks flagged (
            {review.flagged.length >= 200 ? "200+" : review.flagged.length}
            {review.flagged.length > SHOW ? `, newest ${SHOW} shown` : ""})
          </h3>
          <p className="pilot-muted">
            For example, a figure in the answer that doesn't match the data the
            assistant looked up.
          </p>
          {review.flagged.length ? (
            items(review.flagged, false)
          ) : (
            <p className="pilot-muted">None.</p>
          )}
        </>
      )}
    </section>
  );
}

function InviteApp() {
  const [token, setToken] = useState<string | null>(() => readToken());
  const [me, setMe] = useState<Me | null>(null);
  const [state, setState] = useState<
    "checking" | "ready" | "invalid" | "offline"
  >("checking");
  const [connectionReturn] = useState(takeConnectionReturn);
  const [page, setPage] = useState<Page>(connectionReturn ? "data" : "chat");

  const client = useMemo(
    () =>
      new ChatApiClient({
        baseUrl: "",
        getHeaders: (): Record<string, string> =>
          token ? { Authorization: `Bearer ${token}` } : {},
      }),
    [token],
  );

  const check = useCallback(async () => {
    if (!token) return;
    setState("checking");
    try {
      const resp = await fetch("/chat/me", {
        headers: { Authorization: `Bearer ${token}` },
      });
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
        <p>
          Open the invite link you were sent to sign in. Each link is personal.
        </p>
        <p className="pilot-muted">No link? Ask the AgencyOS team for one.</p>
      </Message>
    );
  }
  if (state === "invalid") {
    return (
      <Message title="This invite link doesn't work">
        <p>
          It has expired or been withdrawn. Ask the AgencyOS team for a new one.
        </p>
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
        <button
          className="aos-btn aos-btn--primary"
          onClick={() => void check()}
        >
          Try again
        </button>
      </Message>
    );
  }
  if (state === "checking" || !me)
    return <Message title="Signing you in…">{null}</Message>;

  const isStaff = me.roles.includes(STAFF_ROLE);
  const canSettings = isStaff || me.roles.includes(ADMIN_ROLE);
  const tabs: [Page, string][] = [
    ["chat", "Chat"],
    ["dashboards", "Dashboards"],
    ["data", "Data"],
    ["billing", "Billing"],
    ...(canSettings ? ([["settings", "Settings"]] as [Page, string][]) : []),
    ...(isStaff
      ? ([
          ["testers", "Testers"],
          ["feedback", "Feedback"],
        ] as [Page, string][])
      : []),
  ];
  const orgName = orgNameOf(token);

  return (
    <Shell
      tabs={tabs}
      page={page}
      onPage={setPage}
      user={me.display_name}
      menu={
        <>
          <div className="pilot-usermenu__who">
            <strong>{me.display_name}</strong>
            {orgName && <span className="pilot-muted">{orgName}</span>}
          </div>
          <button className="pilot-usermenu__item" onClick={signOut}>
            Sign out
          </button>
        </>
      }
    >
      {page === "chat" && (
        <AssistantPanel
          key={me.user_id}
          client={client}
          onBuyTokens={() => setPage("billing")}
        />
      )}
      {page === "dashboards" && (
        <DashboardsPage key={me.user_id} client={client} />
      )}
      {page === "data" && (
        <DataPage
          key={me.user_id}
          client={client}
          connectionReturn={connectionReturn}
        />
      )}
      {page === "billing" && <BillingPage key={me.user_id} client={client} />}
      {page === "settings" && <AdminPage key={me.user_id} client={client} />}
      {page === "testers" && <Testers token={token} />}
      {page === "feedback" && (
        <Feedback headers={{ Authorization: `Bearer ${token}` }} />
      )}
    </Shell>
  );
}

const ORG_KEY = "aos.org";

function stored(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function remember(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* storage blocked: the choice lasts for this visit */
  }
}

/** A failed SSO sign-in comes back as ?signin_error=…: read it once and tidy the address bar. */
function takeSignInError(): string | null {
  const url = new URL(window.location.href);
  const msg = url.searchParams.get("signin_error");
  if (msg) {
    url.searchParams.delete("signin_error");
    window.history.replaceState(null, "", url.pathname + url.search + url.hash);
  }
  return msg;
}

function AccountsApp() {
  const [signInError] = useState(takeSignInError);
  const [me, setMe] = useState<AccountMe | null>(null);
  const [state, setState] = useState<
    "checking" | "signed_out" | "ready" | "offline"
  >("checking");
  const [orgId, setOrgId] = useState<string | null>(() => stored(ORG_KEY));
  const [connectionReturn] = useState(takeConnectionReturn);
  const [page, setPage] = useState<Page>(connectionReturn ? "data" : "chat");

  const headers = useMemo(
    (): Record<string, string> => ({
      "X-AOS-Request": "1",
      ...(orgId ? { "X-Org-Id": orgId } : {}),
    }),
    [orgId],
  );
  const client = useMemo(
    () => new ChatApiClient({ baseUrl: "", getHeaders: () => headers }),
    [headers],
  );

  const refresh = useCallback(async () => {
    try {
      setMe(await client.accountMe());
      setState("ready");
    } catch (e) {
      setState(
        e instanceof ApiError && e.status === 401 ? "signed_out" : "offline",
      );
    }
  }, [client]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const signOut = async () => {
    await client.logout().catch(() => undefined);
    setMe(null);
    setPage("chat");
    setState("signed_out");
  };

  if (state === "checking")
    return <Message title="Signing you in…">{null}</Message>;
  if (state === "offline")
    return (
      <Message title="Can't reach the assistant">
        <p>The site may be starting up. This can take a minute.</p>
        <button
          className="aos-btn aos-btn--primary"
          onClick={() => void refresh()}
        >
          Try again
        </button>
      </Message>
    );
  if (state === "signed_out" || !me)
    return (
      <SignIn
        client={client}
        initialError={signInError}
        onSignedIn={() => void refresh()}
      />
    );
  if (me.user.must_change_password)
    return (
      <ChangePassword client={client} forced onDone={() => void refresh()} />
    );

  const active = me.memberships.filter((m) => m.status === "active");
  const choices =
    me.user.is_staff && me.agencies
      ? me.agencies.map((a) => ({ org_id: a.org_id, name: a.name }))
      : active;
  if (choices.length === 0 && !me.user.is_staff) {
    return (
      <div className="pilot-standalone">
        <RequestAccess
          client={client}
          me={me}
          onChange={() => void refresh()}
        />
        <p className="pilot-center">
          <button
            className="aos-btn aos-btn--link"
            onClick={() => void signOut()}
          >
            Sign out
          </button>
        </p>
      </div>
    );
  }
  const current = choices.find((c) => c.org_id === orgId) ?? choices[0];
  if (current && current.org_id !== orgId) {
    remember(ORG_KEY, current.org_id);
    setOrgId(current.org_id);
    return <Message title="Opening your agency…">{null}</Message>;
  }
  const role = active.find((m) => m.org_id === current?.org_id)?.role;
  const isAdmin = me.user.is_staff || role === "org_admin";
  const tabs: [Page, string][] = [
    ...(current
      ? ([
          ["chat", "Chat"],
          ["dashboards", "Dashboards"],
          ["data", "Data"],
          ["billing", "Billing"],
        ] as [Page, string][])
      : []),
    ...(current && isAdmin
      ? ([
          ["team", "Team"],
          ["settings", "Settings"],
        ] as [Page, string][])
      : []),
    ...(me.user.is_staff
      ? ([
          ["agencies", "Agencies"],
          ...(current ? [["feedback", "Feedback"]] : []),
        ] as [Page, string][])
      : []),
  ];
  const shown =
    tabs.some(([id]) => id === page) || page === "join" || page === "password"
      ? page
      : tabs[0][0];
  const key = `${me.user.user_id}:${current?.org_id ?? "none"}`;

  return (
    <Shell
      tabs={tabs}
      page={shown}
      onPage={setPage}
      user={me.user.name}
      menu={
        <>
          <div className="pilot-usermenu__who">
            <strong>{me.user.name}</strong>
            <span className="pilot-muted">{me.user.email}</span>
          </div>
          {choices.length > 1 && current ? (
            <label className="pilot-usermenu__agency">
              <span className="pilot-muted">Agency</span>
              <select
                aria-label="Agency"
                value={current.org_id}
                onChange={(e) => {
                  remember(ORG_KEY, e.target.value);
                  setOrgId(e.target.value);
                }}
              >
                {choices.map((c) => (
                  <option key={c.org_id} value={c.org_id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            current && (
              <div className="pilot-usermenu__agency">
                <span className="pilot-muted">Agency</span>
                <span>{current.name}</span>
              </div>
            )
          )}
          <hr className="pilot-usermenu__rule" />
          <button
            className="pilot-usermenu__item"
            onClick={() => setPage("join")}
          >
            Join another agency
          </button>
          {me.user.has_password && (
            <button
              className="pilot-usermenu__item"
              onClick={() => setPage("password")}
            >
              Change password
            </button>
          )}
          <hr className="pilot-usermenu__rule" />
          <button
            className="pilot-usermenu__item"
            onClick={() => void signOut()}
          >
            Sign out
          </button>
        </>
      }
    >
      {shown === "chat" && (
        <AssistantPanel
          key={key}
          client={client}
          onBuyTokens={() => setPage("billing")}
        />
      )}
      {shown === "dashboards" && <DashboardsPage key={key} client={client} />}
      {shown === "data" && (
        <DataPage
          key={key}
          client={client}
          connectionReturn={connectionReturn}
        />
      )}
      {shown === "billing" && <BillingPage key={key} client={client} />}
      {shown === "team" && <TeamPage key={key} client={client} />}
      {shown === "settings" && <AdminPage key={key} client={client} />}
      {shown === "agencies" && <AgenciesPage client={client} />}
      {shown === "feedback" && <Feedback headers={headers} />}
      {shown === "join" && (
        <RequestAccess
          client={client}
          me={me}
          onChange={() => void refresh()}
        />
      )}
      {shown === "password" && (
        <ChangePassword
          client={client}
          forced={false}
          onDone={() => setPage("chat")}
        />
      )}
    </Shell>
  );
}

/** Which sign-in the server uses: its own accounts (GET /auth/options answers) or invite links (404). */
function Root() {
  const [mode, setMode] = useState<"probe" | "accounts" | "invite" | "offline">(
    "probe",
  );
  const probe = useCallback(() => {
    setMode("probe");
    fetch("/auth/options")
      .then((r) =>
        setMode(r.ok ? "accounts" : r.status === 404 ? "invite" : "offline"),
      )
      .catch(() => setMode("offline"));
  }, []);
  useEffect(probe, [probe]);
  if (mode === "probe") return <Message title="Loading…">{null}</Message>;
  if (mode === "offline")
    return (
      <Message title="Can't reach the assistant">
        <p>The site may be starting up. This can take a minute.</p>
        <button className="aos-btn aos-btn--primary" onClick={probe}>
          Try again
        </button>
      </Message>
    );
  return mode === "accounts" ? <AccountsApp /> : <InviteApp />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Root />
  </StrictMode>,
);
