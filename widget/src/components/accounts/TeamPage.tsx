import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { ChatApiClient } from "../../api/client";
import type { AgencySummary, DataClient, MemberRole, SSOSettings, TeamAccount, TeamMember } from "../../types";

const errorText = (e: unknown, fallback: string) => (e instanceof Error && e.message ? e.message : fallback);
const ROLE_OPTIONS: [MemberRole, string, string][] = [
  ["member", "Member", "chats and views data (all clients, or only some)"],
  ["planner", "Planner", "also imports and edits data and dashboards"],
  ["org_admin", "Admin", "also manages people, billing and settings"],
];
const PROVIDERS: [SSOSettings["provider"], string][] = [
  ["google", "Google Workspace"],
  ["microsoft", "Microsoft Entra ID"],
  ["oidc", "Okta or another OpenID Connect provider"],
  ["saml", "SAML (coming soon)"],
];

function RoleSelect({ value, onChange, label }: { value: MemberRole; onChange: (r: MemberRole) => void; label: string }) {
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value as MemberRole)}>
      {ROLE_OPTIONS.map(([v, l]) => (
        <option key={v} value={v}>
          {l}
        </option>
      ))}
    </select>
  );
}

function Secret({ label, value }: { label: string; value: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="aos-secret" role="status">
      <span>{label}</span>
      <code>{value}</code>
      <button
        type="button"
        className="aos-btn"
        onClick={() => void navigator.clipboard?.writeText(value).then(() => setCopied(true), () => undefined)}
      >
        {copied ? "Copied" : "Copy"}
      </button>
      <span className="aos-field__hint">Shown once. Send it privately; they must choose their own password when they sign in.</span>
    </div>
  );
}

export interface TeamPageProps {
  client: ChatApiClient;
}

/** An agency's people and sign-in settings (agency admins). */
export function TeamPage({ client }: TeamPageProps) {
  const [tab, setTab] = useState<"people" | "signin">("people");
  return (
    <div className="aos-billing aos-team">
      <h2>Team</h2>
      <div className="aos-tabs" role="tablist" aria-label="Team sections">
        {(
          [
            ["people", "People"],
            ["signin", "Sign-in settings"],
          ] as const
        ).map(([id, label]) => (
          <button key={id} type="button" role="tab" aria-selected={tab === id} className="aos-tab" onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </div>
      {tab === "people" ? <People client={client} /> : <SignInSettings client={client} />}
    </div>
  );
}

function People({ client }: { client: ChatApiClient }) {
  const [people, setPeople] = useState<TeamMember[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [secret, setSecret] = useState<{ label: string; value: string } | null>(null);
  const [approveAs, setApproveAs] = useState<Record<string, MemberRole>>({});
  const [clients, setClients] = useState<DataClient[]>([]);
  const [choosing, setChoosing] = useState<string | null>(null); // whose clients are being changed

  useEffect(() => {
    client.listDataClients().then(setClients).catch(() => undefined);
  }, [client]);

  const load = useCallback(
    () =>
      client
        .teamMembers()
        .then((r) => setPeople(r.members))
        .catch((e) => setError(errorText(e, "Couldn't load your team."))),
    [client],
  );
  useEffect(() => {
    void load();
  }, [load]);

  const run = async (fn: () => Promise<unknown>, fallback: string) => {
    setError(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(errorText(e, fallback));
    }
  };

  if (!people) return error ? <p className="aos-error">{error}</p> : <p>Loading…</p>;
  const pending = people.filter((p) => p.status === "pending");
  const active = people.filter((p) => p.status === "active");

  return (
    <>
      {error && (
        <p className="aos-error" role="alert">
          {error}
        </p>
      )}
      {secret && <Secret {...secret} />}
      <section aria-labelledby="aos-requests-title">
        <h3 id="aos-requests-title">Access requests</h3>
        {pending.length === 0 ? (
          <p className="aos-muted">No one is waiting.</p>
        ) : (
          <div className="aos-table-wrap">
            <table className="aos-table" aria-labelledby="aos-requests-title">
              <thead>
                <tr>
                  <th scope="col">Person</th>
                  <th scope="col">Note</th>
                  <th scope="col">Asked</th>
                  <th scope="col">Give them</th>
                  <th scope="col">
                    <span className="aos-sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {pending.map((p) => (
                  <tr key={p.user_id}>
                    <th scope="row">
                      {p.name}
                      <div className="aos-muted">{p.email}</div>
                    </th>
                    <td>{p.request_note ?? "–"}</td>
                    <td>{p.requested_at ? new Date(p.requested_at).toLocaleDateString() : "–"}</td>
                    <td>
                      <RoleSelect
                        label={`Role for ${p.name}`}
                        value={approveAs[p.user_id] ?? "member"}
                        onChange={(r) => setApproveAs((a) => ({ ...a, [p.user_id]: r }))}
                      />
                    </td>
                    <td className="aos-nowrap">
                      <button
                        type="button"
                        className="aos-btn aos-btn--primary"
                        onClick={() => void run(() => client.approveMember(p.user_id, approveAs[p.user_id] ?? "member"), "Couldn't approve.")}
                      >
                        Approve
                      </button>{" "}
                      <button type="button" className="aos-btn" onClick={() => void run(() => client.rejectMember(p.user_id), "Couldn't decline.")}>
                        Decline
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section aria-labelledby="aos-people-title">
        <h3 id="aos-people-title">People ({active.length})</h3>
        <div className="aos-table-wrap">
          <table className="aos-table" aria-labelledby="aos-people-title">
            <thead>
              <tr>
                <th scope="col">Person</th>
                <th scope="col">Role</th>
                <th scope="col">Sees</th>
                <th scope="col">Signs in with</th>
                <th scope="col">Last signed in</th>
                <th scope="col">
                  <span className="aos-sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {active.map((p) => (
                <tr key={p.user_id}>
                  <th scope="row">
                    {p.name}
                    <div className="aos-muted">{p.email}</div>
                  </th>
                  <td>
                    <RoleSelect
                      label={`Role for ${p.name}`}
                      value={p.role}
                      onChange={(r) => void run(() => client.setMemberRole(p.user_id, r), "Couldn't change the role.")}
                    />
                  </td>
                  <td>
                    {choosing === p.user_id ? (
                      <ClientPicker
                        name={p.name}
                        clients={clients}
                        value={p.client_ids ?? null}
                        onCancel={() => setChoosing(null)}
                        onSave={(ids) =>
                          void run(async () => {
                            await client.setMemberClients(p.user_id, ids);
                            setChoosing(null);
                          }, "Couldn't change their clients.")
                        }
                      />
                    ) : (
                      <>
                        {p.role === "org_admin" || !p.client_ids
                          ? "Every client"
                          : p.client_ids.map((id) => clients.find((c) => c.client_id === id)?.name ?? id).join(", ")}
                        {p.role !== "org_admin" && clients.length > 0 && (
                          <button
                            type="button"
                            className="aos-btn aos-btn--link"
                            aria-label={`Change which clients ${p.name} sees`}
                            onClick={() => setChoosing(p.user_id)}
                          >
                            Change
                          </button>
                        )}
                      </>
                    )}
                  </td>
                  <td>{p.sign_in.map((s) => (s === "sso" ? "SSO" : "Password")).join(", ") || "–"}</td>
                  <td>{p.last_login_at ? new Date(p.last_login_at).toLocaleDateString() : "Not yet"}</td>
                  <td className="aos-nowrap">
                    {p.can_reset_password && (
                      <button
                        type="button"
                        className="aos-btn aos-btn--link"
                        onClick={() =>
                          void run(async () => {
                            const r = await client.resetMemberPassword(p.user_id);
                            if (r.temporary_password) setSecret({ label: `New first password for ${p.email}:`, value: r.temporary_password });
                          }, "Couldn't reset the password.")
                        }
                      >
                        Reset password
                      </button>
                    )}
                    <button
                      type="button"
                      className="aos-btn aos-btn--link aos-danger-text"
                      onClick={() =>
                        window.confirm(`Remove ${p.name} from this agency? They lose access at once.`) &&
                        void run(() => client.removeMember(p.user_id), "Couldn't remove them.")
                      }
                    >
                      Remove
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <AddPerson client={client} onAdded={(temp, email) => (temp && setSecret({ label: `First password for ${email}:`, value: temp }), void load())} onError={setError} />
    </>
  );
}

/** Every client, or only some: someone limited to some clients views only those clients' data, dashboards and chat
 * answers, and can't import or change data. */
function ClientPicker({
  name,
  clients,
  value,
  onSave,
  onCancel,
}: {
  name: string;
  clients: DataClient[];
  value: string[] | null;
  onSave: (ids: string[] | null) => void;
  onCancel: () => void;
}) {
  const [all, setAll] = useState(value === null);
  const [chosen, setChosen] = useState<Set<string>>(new Set(value ?? []));
  const toggle = (id: string) =>
    setChosen((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  return (
    <fieldset className="aos-client-picker">
      <legend>Which clients {name} sees</legend>
      <label className="aos-check">
        <input type="radio" checked={all} onChange={() => setAll(true)} /> <span>Every client</span>
      </label>
      <label className="aos-check">
        <input type="radio" checked={!all} onChange={() => setAll(false)} /> <span>Only these (view only)</span>
      </label>
      {!all && (
        <div className="aos-client-picker__list">
          {clients.map((c) => (
            <label key={c.client_id} className="aos-check">
              <input type="checkbox" checked={chosen.has(c.client_id)} onChange={() => toggle(c.client_id)} /> <span>{c.name}</span>
            </label>
          ))}
        </div>
      )}
      <div className="aos-row">
        <button
          type="button"
          className="aos-btn aos-btn--primary"
          disabled={!all && chosen.size === 0}
          onClick={() => onSave(all ? null : clients.filter((c) => chosen.has(c.client_id)).map((c) => c.client_id))}
        >
          Save
        </button>
        <button type="button" className="aos-btn" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </fieldset>
  );
}

function AddPerson({
  client,
  onAdded,
  onError,
}: {
  client: ChatApiClient;
  onAdded: (temporaryPassword: string | undefined, email: string) => void;
  onError: (m: string) => void;
}) {
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState<MemberRole>("member");
  const [how, setHow] = useState<"sso" | "password">("sso");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const r = await client.addTeamMember({ email, name, role, generate_password: how === "password" });
      onAdded(r.temporary_password, r.email);
      setEmail("");
      setName("");
    } catch (err) {
      onError(errorText(err, "Couldn't add them."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="aos-form aos-form--inline" onSubmit={submit} aria-label="Add a person">
      <h4>Add a person</h4>
      <label className="aos-field">
        <span className="aos-field__label">Email</span>
        <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
      </label>
      <label className="aos-field">
        <span className="aos-field__label">Name</span>
        <input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
      </label>
      <label className="aos-field">
        <span className="aos-field__label">Role</span>
        <RoleSelect label="Role" value={role} onChange={setRole} />
      </label>
      <label className="aos-field">
        <span className="aos-field__label">Signs in with</span>
        <select value={how} onChange={(e) => setHow(e.target.value as "sso" | "password")}>
          <option value="sso">SSO (or their existing account)</option>
          <option value="password">A first password from me (skips SSO)</option>
        </select>
      </label>
      <button type="submit" className="aos-btn aos-btn--primary" disabled={busy}>
        Add
      </button>
      <span className="aos-field__hint">
        People added here get access straight away. A first password lets someone sign in without SSO; they must change it when they first sign in.
      </span>
    </form>
  );
}

function SignInSettings({ client }: { client: ChatApiClient }) {
  const [acct, setAcct] = useState<TeamAccount | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [domain, setDomain] = useState("");
  const [form, setForm] = useState({ provider: "oidc" as SSOSettings["provider"], issuer: "", client_id: "", client_secret: "", tenant_id: "", enforce: false, enabled: true });

  const load = useCallback(
    () =>
      client
        .teamAccount()
        .then((a) => {
          setAcct(a);
          if (a.sso)
            setForm({
              provider: a.sso.provider,
              issuer: a.sso.issuer ?? "",
              client_id: a.sso.client_id ?? "",
              client_secret: "",
              tenant_id: a.sso.tenant_id ?? "",
              enforce: a.sso.enforce,
              enabled: a.sso.enabled,
            });
        })
        .catch((e) => setError(errorText(e, "Couldn't load the settings."))),
    [client],
  );
  useEffect(() => {
    void load();
  }, [load]);

  const run = async (fn: () => Promise<unknown>, fallback: string, done?: string) => {
    setError(null);
    setNotice(null);
    try {
      await fn();
      await load();
      if (done) setNotice(done);
    } catch (e) {
      setError(errorText(e, fallback));
    }
  };

  if (!acct) return error ? <p className="aos-error">{error}</p> : <p>Loading…</p>;
  const verified = acct.domains.some((d) => d.verified);
  const usesPlatform = (form.provider === "google" && acct.platform.google) || (form.provider === "microsoft" && acct.platform.microsoft);

  return (
    <>
      {error && (
        <p className="aos-error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="aos-ok" role="status">
          {notice}
        </p>
      )}
      <section aria-labelledby="aos-join-title">
        <h3 id="aos-join-title">Join code</h3>
        <p>
          <code className="aos-code">{acct.join_code}</code>{" "}
          <button type="button" className="aos-btn aos-btn--link" onClick={() => void run(() => client.rotateJoinCode(), "Couldn't change it.", "New join code made. The old one no longer works.")}>
            Make a new code
          </button>
        </p>
        <p className="aos-field__hint">People who sign in can ask to join with this code. You still approve each request.</p>
      </section>

      <section aria-labelledby="aos-domains-title">
        <h3 id="aos-domains-title">Email domains</h3>
        <ul className="aos-requests">
          {acct.domains.map((d) => (
            <li key={d.domain}>
              <strong>{d.domain}</strong> · <span className="aos-muted">{d.verified ? "verified" : "waiting for AgencyOS to verify"}</span>
              <button type="button" className="aos-btn aos-btn--link" onClick={() => void run(() => client.removeTeamDomain(d.domain), "Couldn't remove it.")}>
                Remove
              </button>
            </li>
          ))}
        </ul>
        <form
          className="aos-row"
          onSubmit={(e) => {
            e.preventDefault();
            void run(() => client.addTeamDomain(domain).then(() => setDomain("")), "Couldn't add the domain.");
          }}
        >
          <input aria-label="Domain" placeholder="acme.com" value={domain} onChange={(e) => setDomain(e.target.value)} />
          <button type="submit" className="aos-btn">
            Add domain
          </button>
        </form>
        <p className="aos-field__hint">
          Once verified, people with this domain see your agency when they sign in, can ask to join without the code, and are sent to your SSO.
        </p>
      </section>

      <section aria-labelledby="aos-sso-title">
        <h3 id="aos-sso-title">Single sign-on</h3>
        <form
          className="aos-form"
          onSubmit={(e) => {
            e.preventDefault();
            void run(() => client.saveSso({ ...form, client_secret: form.client_secret || undefined }), "Couldn't save SSO.", "SSO settings saved.");
          }}
        >
          <label className="aos-field">
            <span className="aos-field__label">Provider</span>
            <select value={form.provider} onChange={(e) => setForm({ ...form, provider: e.target.value as SSOSettings["provider"] })}>
              {PROVIDERS.map(([v, l]) => (
                <option key={v} value={v} disabled={v === "saml"}>
                  {l}
                </option>
              ))}
            </select>
          </label>
          {form.provider === "oidc" && (
            <label className="aos-field">
              <span className="aos-field__label">Issuer URL</span>
              <input value={form.issuer} placeholder="https://acme.okta.com" onChange={(e) => setForm({ ...form, issuer: e.target.value })} />
            </label>
          )}
          {form.provider === "microsoft" && (
            <label className="aos-field">
              <span className="aos-field__label">Tenant ID</span>
              <input value={form.tenant_id} placeholder="00000000-0000-0000-0000-000000000000" onChange={(e) => setForm({ ...form, tenant_id: e.target.value })} />
            </label>
          )}
          <label className="aos-field">
            <span className="aos-field__label">Client ID{usesPlatform ? " (optional)" : ""}</span>
            <input value={form.client_id} onChange={(e) => setForm({ ...form, client_id: e.target.value })} />
          </label>
          <label className="aos-field">
            <span className="aos-field__label">Client secret</span>
            <input
              type="password"
              autoComplete="off"
              value={form.client_secret}
              placeholder={acct.sso?.has_secret ? "Saved. Type a new one to replace it." : ""}
              onChange={(e) => setForm({ ...form, client_secret: e.target.value })}
            />
          </label>
          {usesPlatform && (
            <span className="aos-field__hint">Leave both empty to use AgencyOS's own {form.provider === "google" ? "Google" : "Microsoft"} app.</span>
          )}
          <p className="aos-field__hint">
            In your provider, allow this sign-in address (redirect URI): <code>{acct.redirect_uri}</code>
          </p>
          <label className="aos-check">
            <input type="checkbox" checked={form.enabled} onChange={(e) => setForm({ ...form, enabled: e.target.checked })} /> SSO switched on
          </label>
          <label className="aos-check">
            <input type="checkbox" checked={form.enforce} disabled={!verified} onChange={(e) => setForm({ ...form, enforce: e.target.checked })} /> Require SSO for
            everyone with our domains (except people I gave a password)
          </label>
          {!verified && <span className="aos-field__hint">Requiring SSO needs a verified domain.</span>}
          <button type="submit" className="aos-btn aos-btn--primary">
            Save SSO
          </button>
        </form>
      </section>
    </>
  );
}

/** AgencyOS staff: every agency, creating one with its first admin, and verifying domains. */
export function AgenciesPage({ client }: { client: ChatApiClient }) {
  const [list, setList] = useState<AgencySummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [secret, setSecret] = useState<{ label: string; value: string } | null>(null);
  const [created, setCreated] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [adminEmail, setAdminEmail] = useState("");
  const [adminName, setAdminName] = useState("");
  const [domain, setDomain] = useState("");

  const load = useCallback(() => client.listAgencies().then(setList).catch((e) => setError(errorText(e, "Couldn't load agencies."))), [client]);
  useEffect(() => {
    void load();
  }, [load]);

  const create = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const r = await client.createAgency({ name, admin_email: adminEmail || undefined, admin_name: adminName || undefined });
      setCreated(`Created ${r.name}. Join code ${r.join_code}.`);
      setSecret(r.temporary_password ? { label: `First password for ${r.admin?.email}:`, value: r.temporary_password } : null);
      setName("");
      setAdminEmail("");
      setAdminName("");
      await load();
    } catch (err) {
      setError(errorText(err, "Couldn't create the agency."));
    }
  };

  return (
    <div className="aos-billing aos-team">
      <h2>Agencies</h2>
      {error && (
        <p className="aos-error" role="alert">
          {error}
        </p>
      )}
      {created && (
        <p className="aos-ok" role="status">
          {created}
        </p>
      )}
      {secret && <Secret {...secret} />}
      {list && (
        <div className="aos-table-wrap">
          <table className="aos-table">
            <thead>
              <tr>
                <th scope="col">Agency</th>
                <th scope="col">People</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {list.map((a) => (
                <tr key={a.org_id}>
                  <th scope="row">{a.name}</th>
                  <td>{a.members}</td>
                  <td>{a.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <form className="aos-form aos-form--inline" onSubmit={create} aria-label="Create an agency">
        <h4>Create an agency</h4>
        <label className="aos-field">
          <span className="aos-field__label">Agency name</span>
          <input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="aos-field">
          <span className="aos-field__label">First admin's email (optional)</span>
          <input type="email" value={adminEmail} onChange={(e) => setAdminEmail(e.target.value)} />
        </label>
        <label className="aos-field">
          <span className="aos-field__label">Their name</span>
          <input maxLength={120} value={adminName} onChange={(e) => setAdminName(e.target.value)} />
        </label>
        <button type="submit" className="aos-btn aos-btn--primary">
          Create
        </button>
      </form>
      <form
        className="aos-form aos-form--inline"
        aria-label="Verify a domain"
        onSubmit={(e) => {
          e.preventDefault();
          setError(null);
          client
            .verifyDomain(domain.trim())
            .then(() => (setCreated(`${domain.trim()} is verified.`), setDomain("")))
            .catch((err) => setError(errorText(err, "Couldn't verify it.")));
        }}
      >
        <h4>Verify a domain</h4>
        <label className="aos-field">
          <span className="aos-field__label">Domain an agency added</span>
          <input value={domain} required onChange={(e) => setDomain(e.target.value)} placeholder="acme.com" />
        </label>
        <button type="submit" className="aos-btn">
          Verify
        </button>
        <span className="aos-field__hint">Only verify a domain once you've confirmed the agency owns it (for example, a DNS record or their IT team).</span>
      </form>
    </div>
  );
}
