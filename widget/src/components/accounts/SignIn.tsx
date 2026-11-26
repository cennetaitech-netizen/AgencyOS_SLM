import { useEffect, useId, useState, type FormEvent } from "react";
import type { ChatApiClient } from "../../api/client";
import type { AccountMe, SignInOptions } from "../../types";

const errorText = (e: unknown, fallback: string) => (e instanceof Error && e.message ? e.message : fallback);

export interface SignInProps {
  client: ChatApiClient;
  /** A message from a failed SSO sign-in (the server sends it back in the address). */
  initialError?: string | null;
  /** Called after a password sign-in; SSO sign-ins come back through a page load instead. */
  onSignedIn: () => void;
  /** Sends the browser to the SSO provider (a test can replace it). */
  navigate?: (url: string) => void;
}

/** Email first: we then offer the agency's SSO for that domain, the platform SSO buttons, and a password. */
export function SignIn({ client, initialError, onSignedIn, navigate = (u) => window.location.assign(u) }: SignInProps) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [options, setOptions] = useState<SignInOptions | null>(null);
  const [forEmail, setForEmail] = useState<string | null>(null);
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(initialError ?? null);

  useEffect(() => {
    client.signInOptions().then(setOptions).catch(() => undefined);
  }, [client]);

  const sso = (connection: string) => navigate(client.ssoStartUrl(connection, "/", forEmail ?? (email || undefined)));

  const next = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (forEmail !== null && (showPassword || options?.password)) {
      setBusy(true);
      try {
        await client.login(email, password);
        onSignedIn();
      } catch (err) {
        setError(errorText(err, "Couldn't sign you in."));
      } finally {
        setBusy(false);
      }
      return;
    }
    setBusy(true);
    try {
      const o = await client.signInOptions(email.trim());
      setOptions(o);
      setForEmail(email.trim());
      setShowPassword(o.password);
    } catch (err) {
      setError(errorText(err, "Couldn't check how you sign in."));
    } finally {
      setBusy(false);
    }
  };

  const agency = forEmail !== null ? options?.agency_sso : null;
  const passwordVisible = forEmail !== null && showPassword;

  return (
    <section className="aos-signin" aria-labelledby="aos-signin-title">
      <h1 id="aos-signin-title">Sign in</h1>
      {error && (
        <p className="aos-error" role="alert">
          {error}
        </p>
      )}
      <form className="aos-form" onSubmit={next}>
        <label className="aos-field">
          <span className="aos-field__label">Work email</span>
          <input
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(e) => {
              setEmail(e.target.value);
              if (forEmail !== null && e.target.value.trim() !== forEmail) setForEmail(null);
            }}
          />
        </label>
        {agency && (
          <button type="button" className="aos-btn aos-btn--primary" onClick={() => sso(agency.connection)}>
            {agency.label}
          </button>
        )}
        {passwordVisible && (
          <label className="aos-field">
            <span className="aos-field__label">Password</span>
            <input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>
        )}
        {(forEmail === null || passwordVisible) && (
          <button type="submit" className={agency ? "aos-btn" : "aos-btn aos-btn--primary"} disabled={busy}>
            {forEmail === null ? "Continue" : busy ? "Signing in…" : "Sign in"}
          </button>
        )}
        {forEmail !== null && !passwordVisible && (
          <button type="button" className="aos-btn aos-btn--link" onClick={() => setShowPassword(true)}>
            I have a password from my admin
          </button>
        )}
      </form>
      {options && options.providers.length > 0 && (
        <div className="aos-signin__providers">
          <p className="aos-muted">Or continue with</p>
          {options.providers.map((p) => (
            <button key={p.connection} type="button" className="aos-btn" onClick={() => sso(p.connection)}>
              {p.label}
            </button>
          ))}
        </div>
      )}
    </section>
  );
}

/** First sign-in with a password an admin chose (or a reset): the person picks their own. */
export function ChangePassword({ client, forced, onDone }: { client: ChatApiClient; forced: boolean; onDone: () => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const id = useId();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (next !== again) {
      setError("The two new passwords don't match.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await client.changePassword(next, forced ? undefined : current);
      onDone();
    } catch (err) {
      setError(errorText(err, "Couldn't change the password."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="aos-signin" aria-labelledby="aos-password-title">
      <h1 id="aos-password-title">{forced ? "Choose your own password" : "Change your password"}</h1>
      {forced && <p className="aos-muted">Your admin gave you a first password. Choose one only you know to continue.</p>}
      {error && (
        <p className="aos-error" role="alert">
          {error}
        </p>
      )}
      <form className="aos-form" onSubmit={submit}>
        {!forced && (
          <label className="aos-field">
            <span className="aos-field__label">Current password</span>
            <input type="password" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} />
          </label>
        )}
        <div className="aos-field">
          <label className="aos-field__label" htmlFor={`${id}-new`}>
            New password
          </label>
          <input
            id={`${id}-new`}
            type="password"
            autoComplete="new-password"
            required
            minLength={12}
            aria-describedby={`${id}-hint`}
            value={next}
            onChange={(e) => setNext(e.target.value)}
          />
          <span id={`${id}-hint`} className="aos-field__hint">
            At least 12 characters. A few unrelated words work well.
          </span>
        </div>
        <label className="aos-field">
          <span className="aos-field__label">New password again</span>
          <input type="password" autoComplete="new-password" required value={again} onChange={(e) => setAgain(e.target.value)} />
        </label>
        <button type="submit" className="aos-btn aos-btn--primary" disabled={busy}>
          {busy ? "Saving…" : "Save password"}
        </button>
      </form>
    </section>
  );
}

const STATUS_TEXT: Record<string, string> = {
  pending: "Waiting for an admin to approve",
  rejected: "Declined. You can ask again after a day, or contact the admin.",
  active: "You have access",
};

/** Signed in but no agency yet (or asking to join another): join by code, or ask an agency that owns your domain. */
export function RequestAccess({ client, me, onChange }: { client: ChatApiClient; me: AccountMe; onChange: () => void }) {
  const [code, setCode] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const id = useId();

  const ask = async (req: { join_code?: string; org_id?: string }) => {
    setBusy(true);
    setError(null);
    try {
      const r = await client.requestAccess({ ...req, note: note.trim() || undefined });
      setNotice(`Asked to join ${r.name}. You'll get access once an admin approves.`);
      setCode("");
      setNote("");
      onChange();
    } catch (err) {
      setError(errorText(err, "Couldn't send the request."));
    } finally {
      setBusy(false);
    }
  };

  const requests = me.memberships.filter((m) => m.status !== "active");
  return (
    <section className="aos-signin aos-signin--wide" aria-labelledby="aos-access-title">
      <h1 id="aos-access-title">Ask for access</h1>
      <p className="aos-muted">
        Signed in as {me.user.email}. You'll see an agency's campaigns once one of its admins approves you.
      </p>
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
      {requests.length > 0 && (
        <ul className="aos-requests" aria-label="Your requests">
          {requests.map((m) => (
            <li key={m.org_id}>
              <strong>{m.name}</strong> · <span className="aos-muted">{STATUS_TEXT[m.status]}</span>
              {m.status === "pending" && (
                <button type="button" className="aos-btn aos-btn--link" onClick={() => void client.cancelAccessRequest(m.org_id).then(onChange)}>
                  Withdraw
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {me.suggested.length > 0 && (
        <div className="aos-row">
          {me.suggested.map((o) => (
            <button key={o.org_id} type="button" className="aos-btn" disabled={busy} onClick={() => void ask({ org_id: o.org_id })}>
              Ask to join {o.name}
            </button>
          ))}
        </div>
      )}
      <form
        className="aos-form"
        onSubmit={(e) => {
          e.preventDefault();
          void ask({ join_code: code });
        }}
      >
        <div className="aos-field">
          <label className="aos-field__label" htmlFor={`${id}-code`}>
            Agency join code
          </label>
          <input
            id={`${id}-code`}
            value={code}
            required
            maxLength={32}
            aria-describedby={`${id}-code-hint`}
            onChange={(e) => setCode(e.target.value)}
            placeholder="e.g. K7QM-4TZP"
          />
          <span id={`${id}-code-hint`} className="aos-field__hint">
            Your agency's admin finds it under Team → Sign-in settings.
          </span>
        </div>
        <label className="aos-field">
          <span className="aos-field__label">Note for the admin (optional)</span>
          <input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} placeholder="Which clients you work on" />
        </label>
        <button type="submit" className="aos-btn aos-btn--primary" disabled={busy}>
          Ask to join
        </button>
      </form>
    </section>
  );
}
