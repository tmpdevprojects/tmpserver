import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { ArrowRight, CheckCircle2, ChevronLeft, KeyRound, LoaderCircle, LockKeyhole, Mail, ShieldCheck, Users } from "lucide-react";
import { ownerEmail, supabase } from "@/lib/supabase";
import { useTMPAuth, type TMPUser } from "@/lib/tmp-auth";
import "./TMPAuth.css";

type Screen = "login" | "login-code" | "bootstrap" | "bootstrap-code" | "recovery" | "recovery-code" | "owner-recovery-code" | "invite";
type AuthResponse = { user?: TMPUser; error?: string; message?: string; mfaRequired?: boolean; mfaAvailable?: boolean; challengeId?: string };

function productName(host: string) {
  if (host === "minecraft.tmpserver.com") return "MINECRAFT OPERATIONS";
  if (host === "mail.tmpserver.com") return "TMP MAIL";
  if (host === "cloud.tmpserver.com") return "TMP CLOUD";
  return "TMP SERVER";
}

export default function TMPAuthGate({ children }: { children: ReactNode }) {
  const { user, status, loading, securityError, request, reload, setAuthenticatedUser } = useTMPAuth();
  const host = typeof window === "undefined" ? "tmpserver.com" : window.location.hostname.toLowerCase();
  const product = productName(host);
  const inviteFromUrl = useMemo(() => typeof window === "undefined" ? "" : new URLSearchParams(window.location.search).get("invite") ?? "", []);
  const [screen, setScreen] = useState<Screen>(inviteFromUrl ? "invite" : "login");
  const [email, setEmail] = useState(ownerEmail);
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [code, setCode] = useState("");
  const [challengeId, setChallengeId] = useState("");
  const [inviteToken] = useState(inviteFromUrl);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (!status) return;
    if (!status.initialized && screen === "login") setScreen("bootstrap");
    if (status.initialized && screen.startsWith("bootstrap")) {
      setScreen("login");
      setPassword("");
      setConfirmPassword("");
      setCode("");
      setError("");
      setNotice("Owner setup is complete. Sign in with your password.");
    }
  }, [status?.initialized, screen]);

  async function jsonRequest(path: string, body: Record<string, unknown>, bearer?: string) {
    const headers = new Headers({ "Content-Type": "application/json" });
    if (bearer) headers.set("Authorization", `Bearer ${bearer}`);
    const response = await request(path, { method: "POST", headers, body: JSON.stringify(body) });
    const payload = await response.json().catch(() => ({})) as AuthResponse;
    if (!response.ok) throw new Error(payload.error || `Request failed (HTTP ${response.status}).`);
    return payload;
  }

  function acceptUser(payload: AuthResponse) {
    if (!payload.user) throw new Error("The server did not return an authenticated account.");
    setAuthenticatedUser(payload.user);
    setPassword(""); setConfirmPassword(""); setCode(""); setError(""); setNotice("");
    if (inviteToken) window.history.replaceState({}, "", window.location.pathname);
  }

  async function onLogin(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      const payload = await jsonRequest("/api/auth/login", { email: email.trim(), password });
      if (payload.mfaRequired && payload.challengeId) {
        setChallengeId(payload.challengeId); setCode(""); setScreen("login-code"); setNotice(payload.message || "A one-time code was sent to your email.");
      } else acceptUser(payload);
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Sign-in failed."); }
    finally { setBusy(false); }
  }

  async function onLoginCode(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try { acceptUser(await jsonRequest("/api/auth/login/verify", { challengeId, code: code.replace(/\s/g, "") })); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Code verification failed."); }
    finally { setBusy(false); }
  }

  async function sendBootstrapCode(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    if (!supabase || !ownerEmail) { setError("Owner verification is not configured in this website build. Restore the TMP owner email and Supabase public settings before first-time setup."); setBusy(false); return; }
    if (email.trim().toLowerCase() !== ownerEmail) { setError(`Use the configured TMP Server owner email: ${ownerEmail}.`); setBusy(false); return; }
    try {
      const { error: supabaseError } = await supabase.auth.signInWithOtp({ email: ownerEmail, options: { shouldCreateUser: false } });
      if (supabaseError) throw new Error(supabaseError.message);
      setScreen("bootstrap-code"); setNotice(`A one-time owner verification code was sent to ${ownerEmail}.`);
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Owner verification could not be started."); }
    finally { setBusy(false); }
  }

  async function completeBootstrap(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    if (password.length < 12 || password !== confirmPassword) { setError("Use matching passwords of at least 12 characters."); setBusy(false); return; }
    try {
      if (!supabase || !ownerEmail) throw new Error("Owner verification is not configured in this website build.");
      const { data, error: supabaseError } = await supabase.auth.verifyOtp({ email: ownerEmail, token: code.replace(/\s/g, ""), type: "email" });
      if (supabaseError || !data.session?.access_token) throw new Error(supabaseError?.message || "The owner code could not be verified.");
      const payload = await jsonRequest("/api/auth/bootstrap", { password }, data.session.access_token);
      await supabase.auth.signOut();
      acceptUser(payload);
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Owner password setup failed."); }
    finally { setBusy(false); }
  }

  async function startRecovery(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      if (ownerEmail && email.trim().toLowerCase() === ownerEmail) {
        if (!supabase) throw new Error("Verified owner recovery is not configured in this website build.");
        const { error: supabaseError } = await supabase.auth.signInWithOtp({ email: ownerEmail, options: { shouldCreateUser: false } });
        if (supabaseError) throw new Error(supabaseError.message);
        setCode(""); setScreen("owner-recovery-code"); setNotice(`A one-time owner recovery code was sent to ${ownerEmail}.`);
        return;
      }
      const payload = await jsonRequest("/api/auth/recovery/request", { email: email.trim() });
      setChallengeId(payload.challengeId || ""); setScreen("recovery-code"); setNotice(payload.message || "If an account matches, a recovery code has been sent.");
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Recovery could not be started."); }
    finally { setBusy(false); }
  }

  async function completeRecovery(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    if (password.length < 12 || password !== confirmPassword) { setError("Use matching passwords of at least 12 characters."); setBusy(false); return; }
    try {
      await jsonRequest("/api/auth/recovery/complete", { challengeId, code: code.replace(/\s/g, ""), password });
      setScreen("login"); setPassword(""); setConfirmPassword(""); setCode(""); setNotice("Password updated. Sign in with the new password.");
      await reload();
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Password recovery failed."); }
    finally { setBusy(false); }
  }

  async function completeOwnerRecovery(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    if (password.length < 12 || password !== confirmPassword) { setError("Use matching passwords of at least 12 characters."); setBusy(false); return; }
    if (!supabase || !ownerEmail) { setError("Verified owner recovery is not configured in this website build."); setBusy(false); return; }
    try {
      const { data, error: supabaseError } = await supabase.auth.verifyOtp({ email: ownerEmail, token: code.replace(/\s/g, ""), type: "email" });
      if (supabaseError || !data.session?.access_token) throw new Error(supabaseError?.message || "The owner code could not be verified.");
      let payload: AuthResponse;
      try { payload = await jsonRequest("/api/auth/recovery/owner", { password }, data.session.access_token); }
      finally { await supabase.auth.signOut(); }
      acceptUser(payload);
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Owner password recovery failed."); }
    finally { setBusy(false); }
  }

  async function acceptInvite(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    if (password.length < 12 || password !== confirmPassword) { setError("Use matching passwords of at least 12 characters."); setBusy(false); return; }
    try { acceptUser(await jsonRequest("/api/auth/invitations/accept", { token: inviteToken, password })); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Invitation could not be accepted."); }
    finally { setBusy(false); }
  }

  if (loading) return <div className="tmp-auth-loading"><LoaderCircle className="tmp-auth-spin" size={20} /> Verifying TMP account security…</div>;
  if (securityError || !status) return <main className="tmp-auth-shell"><section className="tmp-auth-card" role="alert"><Brand product={product} /><span className="tmp-auth-icon"><LockKeyhole size={22} /></span><p className="tmp-auth-eyebrow">SECURITY GATE / UNAVAILABLE</p><h1>Sign-in is paused.</h1><p>{securityError || "The host security service did not return a status."} Protected TMP data remains locked until account security is reachable.</p><button className="tmp-auth-primary" type="button" onClick={() => void reload()}>Retry secure connection <ArrowRight size={16} /></button></section></main>;

  if (user && user.role !== "owner" && host !== "minecraft.tmpserver.com") return <main className="tmp-auth-shell"><section className="tmp-auth-card" role="status"><Brand product={product} /><span className="tmp-auth-icon"><LockKeyhole size={22} /></span><p className="tmp-auth-eyebrow">MINECRAFT-ONLY COLLABORATOR ACCESS</p><h1>This account is limited to Minecraft.</h1><p>Your {user.role} account can use the Minecraft operations panel only. It does not include the TMP dashboard, Mail, or Cloud.</p><a className="tmp-auth-primary" href="https://minecraft.tmpserver.com/">Open Minecraft Operations <ArrowRight size={16} /></a></section></main>;
  if (user) return <>{children}</>;

  return <main className="tmp-auth-shell"><section className="tmp-auth-card" aria-labelledby="tmp-auth-title">
    <Brand product={product} />
    <span className="tmp-auth-icon">{screen.includes("code") ? <Mail size={22} /> : screen === "invite" ? <Users size={22} /> : <KeyRound size={22} />}</span>
    <p className="tmp-auth-eyebrow">PRIVATE TMP ACCESS / {screen === "invite" ? "INVITATION" : screen.startsWith("bootstrap") ? "OWNER SETUP" : (screen.startsWith("recovery") || screen === "owner-recovery-code") ? "ACCOUNT RECOVERY" : "PASSWORD SIGN-IN"}</p>
    <h1 id="tmp-auth-title">{screen === "bootstrap" || screen === "bootstrap-code" ? "Set your owner password." : screen === "login-code" ? "Verify your email." : screen === "recovery" || screen === "recovery-code" || screen === "owner-recovery-code" ? "Recover your password." : screen === "invite" ? "Join TMP operations." : "Your TMP control plane."}</h1>
    <p className="tmp-auth-description">{screen.startsWith("bootstrap") ? "No owner account is initialized yet. This one-time setup requires an email verification code to create the owner password; it is separate from optional sign-in 2FA. After setup, use password sign-in unless you enable email 2FA." : screen === "login-code" ? "Email two-factor is enabled for this account. Enter the single-use code to finish signing in." : screen === "owner-recovery-code" ? "Verify the configured owner email, then the host resets the owner password and revokes existing sessions." : screen.startsWith("recovery") ? "Recovery codes expire after 10 minutes, are single-use, and do not create a session." : screen === "invite" ? "This one-time invitation grants Viewer or Admin access to the Minecraft operations panel only. It expires after 7 days; the owner keeps access to the other TMP sites, and account security remains owner-only." : "Use your TMP password to sign in. The owner can access TMP Server, Mail, Cloud, and Minecraft; collaborators are limited to Minecraft. Failed sign-in is locked for one hour after three attempts."}</p>

    {screen === "login" && <form className="tmp-auth-form" onSubmit={onLogin}><label>Email<input type="email" autoComplete="username" value={email} onChange={event => setEmail(event.target.value)} required maxLength={254} /></label><label>Password<input type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} required maxLength={256} /></label><button className="tmp-auth-primary" disabled={busy}>{busy ? "Signing in…" : "Sign in securely"}<ArrowRight size={16} /></button><button className="tmp-auth-text" type="button" onClick={() => { setError(""); setScreen("recovery"); }}>Forgot password?</button><div className="tmp-auth-footnote"><ShieldCheck size={14} /> Three failed attempts trigger a one-hour account lock.</div></form>}

    {screen === "login-code" && <form className="tmp-auth-form" onSubmit={onLoginCode}><label>Six-digit email code<input inputMode="numeric" autoComplete="one-time-code" value={code} onChange={event => setCode(event.target.value.replace(/\D/g, "").slice(0, 6))} required minLength={6} maxLength={6} /></label><button className="tmp-auth-primary" disabled={busy}>{busy ? "Verifying…" : "Verify and continue"}<ArrowRight size={16} /></button><button className="tmp-auth-text" type="button" onClick={() => { setScreen("login"); setCode(""); setError(""); }}>Back to password sign-in</button></form>}

    {screen === "bootstrap" && <form className="tmp-auth-form" onSubmit={sendBootstrapCode}><label>Configured owner email<input type="email" autoComplete="email" value={email} onChange={event => setEmail(event.target.value)} required maxLength={254} /></label><label>Create password<input type="password" autoComplete="new-password" value={password} onChange={event => setPassword(event.target.value)} required minLength={12} maxLength={256} /></label><label>Confirm password<input type="password" autoComplete="new-password" value={confirmPassword} onChange={event => setConfirmPassword(event.target.value)} required minLength={12} maxLength={256} /></label><button className="tmp-auth-primary" disabled={busy}>{busy ? "Sending owner code…" : "Verify owner email"}<ArrowRight size={16} /></button><div className="tmp-auth-footnote"><ShieldCheck size={14} /> One-time owner email verification is required to initialize the account; this is not optional login 2FA.</div></form>}

    {screen === "bootstrap-code" && <form className="tmp-auth-form" onSubmit={completeBootstrap}><label>Owner email code<input inputMode="numeric" autoComplete="one-time-code" value={code} onChange={event => setCode(event.target.value.replace(/\D/g, "").slice(0, 8))} required /></label><label>Create password<input type="password" autoComplete="new-password" value={password} onChange={event => setPassword(event.target.value)} required minLength={12} maxLength={256} /></label><label>Confirm password<input type="password" autoComplete="new-password" value={confirmPassword} onChange={event => setConfirmPassword(event.target.value)} required minLength={12} maxLength={256} /></label><button className="tmp-auth-primary" disabled={busy}>{busy ? "Creating owner account…" : "Create secure account"}<ArrowRight size={16} /></button></form>}

    {screen === "recovery" && <form className="tmp-auth-form" onSubmit={startRecovery}><label>Account email<input type="email" autoComplete="email" value={email} onChange={event => setEmail(event.target.value)} required maxLength={254} /></label><button className="tmp-auth-primary" disabled={busy}>{busy ? "Requesting code…" : "Send recovery code"}<ArrowRight size={16} /></button><button className="tmp-auth-text" type="button" onClick={() => { setScreen("login"); setError(""); }}>Back to sign in</button></form>}

    {screen === "owner-recovery-code" && <form className="tmp-auth-form" onSubmit={completeOwnerRecovery}><label>Owner email verification code<input inputMode="numeric" autoComplete="one-time-code" value={code} onChange={event => setCode(event.target.value.replace(/\D/g, "").slice(0, 8))} required /></label><label>New password<input type="password" autoComplete="new-password" value={password} onChange={event => setPassword(event.target.value)} required minLength={12} maxLength={256} /></label><label>Confirm new password<input type="password" autoComplete="new-password" value={confirmPassword} onChange={event => setConfirmPassword(event.target.value)} required minLength={12} maxLength={256} /></label><button className="tmp-auth-primary" disabled={busy}>{busy ? "Verifying and resetting…" : "Reset owner password"}<ArrowRight size={16} /></button></form>}

    {screen === "recovery-code" && <form className="tmp-auth-form" onSubmit={completeRecovery}><label>Recovery email code<input inputMode="numeric" autoComplete="one-time-code" value={code} onChange={event => setCode(event.target.value.replace(/\D/g, "").slice(0, 8))} required /></label><label>New password<input type="password" autoComplete="new-password" value={password} onChange={event => setPassword(event.target.value)} required minLength={12} maxLength={256} /></label><label>Confirm new password<input type="password" autoComplete="new-password" value={confirmPassword} onChange={event => setConfirmPassword(event.target.value)} required minLength={12} maxLength={256} /></label><button className="tmp-auth-primary" disabled={busy}>{busy ? "Updating password…" : "Reset password"}<ArrowRight size={16} /></button></form>}

    {screen === "invite" && <form className="tmp-auth-form" onSubmit={acceptInvite}><label>New password<input type="password" autoComplete="new-password" value={password} onChange={event => setPassword(event.target.value)} required minLength={12} maxLength={256} /></label><label>Confirm password<input type="password" autoComplete="new-password" value={confirmPassword} onChange={event => setConfirmPassword(event.target.value)} required minLength={12} maxLength={256} /></label><button className="tmp-auth-primary" disabled={busy}>{busy ? "Accepting invitation…" : "Accept Minecraft access"}<ArrowRight size={16} /></button></form>}

    {notice && <p className="tmp-auth-notice" role="status"><CheckCircle2 size={15} />{notice}</p>}
    {error && <p className="tmp-auth-error" role="alert">{error}</p>}
    {screen === "login" && status.mfaAvailable && <p className="tmp-auth-optional"><ShieldCheck size={14} /> Email 2FA is optional and off until enabled in owner account security settings. A code is required only if it has already been enabled for the signing-in account.</p>}
    {screen !== "login" && screen !== "invite" && <button className="tmp-auth-back" type="button" onClick={() => { setScreen("login"); setError(""); setNotice(""); setCode(""); }}><ChevronLeft size={14} /> Back to sign in</button>}
    <footer><span>TMP SERVER</span><span>Private · Role-scoped · Host-verified</span></footer>
  </section></main>;
}

function Brand({ product }: { product: string }) {
  return <div className="tmp-auth-brand"><span className="tmp-auth-brand-mark"><LockKeyhole size={16} /></span><span><strong>TMP</strong><b>{product}</b></span></div>;
}
