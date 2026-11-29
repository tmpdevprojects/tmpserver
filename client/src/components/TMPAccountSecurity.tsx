import { useEffect, useState, type FormEvent } from "react";
import { LoaderCircle, Mail, ShieldCheck, UserPlus, UserRoundCog, UserRoundX } from "lucide-react";
import { useTMPAuth } from "@/lib/tmp-auth";
import "./TMPAuth.css";

type Collaborator = { id: string; email: string; role: "owner" | "admin" | "viewer"; mfaEmail: boolean; createdAt: number };
type Invitation = { id: string; email: string; role: "admin" | "viewer"; expiresAt: number };
type Props = { embedded?: boolean };

export default function TMPAccountSecurity({ embedded = false }: Props) {
  const { user, status, request, reload } = useTMPAuth();
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [challengeId, setChallengeId] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"admin" | "viewer">("viewer");
  const [users, setUsers] = useState<Collaborator[]>([]);
  const [invitations, setInvitations] = useState<Invitation[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function post(path: string, body: Record<string, unknown>) {
    const response = await request(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const payload = await response.json().catch(() => ({})) as { error?: string; challengeId?: string; message?: string; ok?: boolean };
    if (!response.ok) throw new Error(payload.error || `Request failed (HTTP ${response.status}).`);
    return payload;
  }

  async function loadCollaborators() {
    const [peopleResponse, invitesResponse] = await Promise.all([request("/api/auth/users"), request("/api/auth/invitations")]);
    const people = await peopleResponse.json().catch(() => ({})) as { users?: Collaborator[]; error?: string };
    const invites = await invitesResponse.json().catch(() => ({})) as { invitations?: Invitation[]; error?: string };
    if (!peopleResponse.ok || !invitesResponse.ok) throw new Error(people.error || invites.error || "Collaborator records could not be loaded.");
    setUsers(Array.isArray(people.users) ? people.users : []);
    setInvitations(Array.isArray(invites.invitations) ? invites.invitations : []);
  }

  useEffect(() => {
    if (user?.role !== "owner") return;
    void loadCollaborators().catch(failure => setError(failure instanceof Error ? failure.message : "Could not load collaborators."));
  }, [user?.role]);

  async function enableMfa(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      const payload = await post("/api/auth/mfa/start", { password });
      setChallengeId(String(payload.challengeId || ""));
      setNotice("A one-time verification code was sent to your account email. Enter it below to enable email 2FA.");
      setPassword("");
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Could not start email 2FA."); }
    finally { setBusy(false); }
  }

  async function verifyMfa(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      await post("/api/auth/mfa/verify", { challengeId, code: code.replace(/\s/g, "") });
      setChallengeId(""); setCode(""); setNotice("Email two-factor authentication is enabled."); await reload();
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Code verification failed."); }
    finally { setBusy(false); }
  }

  async function disableMfa(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      await post("/api/auth/mfa/disable", { password });
      setPassword(""); setNotice("Email two-factor authentication is disabled."); await reload();
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Could not disable email 2FA."); }
    finally { setBusy(false); }
  }

  async function invite(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      await post("/api/auth/invitations", { email: email.trim(), role });
      setEmail(""); setNotice(`Minecraft-only invitation sent to ${email.trim()}.`); await loadCollaborators();
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Could not send the invitation."); }
    finally { setBusy(false); }
  }

  async function updateRole(person: Collaborator, nextRole: "admin" | "viewer") {
    setBusy(true); setError(""); setNotice("");
    try { await post("/api/auth/users/role", { id: person.id, role: nextRole }); setNotice(`${person.email} is now a Minecraft ${nextRole}.`); await loadCollaborators(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Could not update role."); }
    finally { setBusy(false); }
  }

  async function removeUser(person: Collaborator) {
    if (!window.confirm(`Remove ${person.email}'s Minecraft panel access and revoke their sessions?`)) return;
    setBusy(true); setError(""); setNotice("");
    try { await post("/api/auth/users/remove", { id: person.id }); setNotice(`${person.email} has been removed.`); await loadCollaborators(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Could not remove collaborator."); }
    finally { setBusy(false); }
  }

  async function revokeInvitation(invitation: Invitation) {
    setBusy(true); setError("");
    try { await post("/api/auth/invitations/revoke", { id: invitation.id }); setNotice(`Invitation for ${invitation.email} revoked.`); await loadCollaborators(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Could not revoke invitation."); }
    finally { setBusy(false); }
  }

    if (!user || user.role !== "owner") return null;
  return <section className={`tmp-security-settings${embedded ? " embedded" : ""}`}>
    <header className="tmp-security-heading"><span className="tmp-auth-icon"><ShieldCheck size={18} /></span><div><p className="tmp-auth-eyebrow">TMP ACCOUNT / SECURITY</p><h2>Sign-in security</h2><p>{user.email} · owner sign-in across TMP Server, Mail, Cloud, and Minecraft.</p></div></header>
    <div className="tmp-security-card"><div><h3>Email two-factor authentication</h3><p>{user.mfaEmail ? "Enabled. A one-time code is required after your password at each new sign-in." : "Optional extra protection using a one-time code delivered to your account email."}</p></div>
      {!status?.mfaAvailable && <p className="tmp-security-hint">Email delivery is not configured on the host, so this option is unavailable.</p>}
      {!user.mfaEmail && status?.mfaAvailable && !challengeId && <form className="tmp-security-inline-form" onSubmit={enableMfa}><label>Password to confirm<input type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} required /></label><button className="tmp-auth-primary" disabled={busy}>{busy ? "Sending code…" : "Enable email 2FA"}<Mail size={15} /></button></form>}
      {challengeId && <form className="tmp-security-inline-form" onSubmit={verifyMfa}><label>Six-digit email code<input inputMode="numeric" autoComplete="one-time-code" value={code} onChange={event => setCode(event.target.value.replace(/\D/g, "").slice(0, 6))} required minLength={6} maxLength={6} /></label><button className="tmp-auth-primary" disabled={busy}>{busy ? "Verifying…" : "Verify and enable"}<ShieldCheck size={15} /></button></form>}
      {user.mfaEmail && <form className="tmp-security-inline-form" onSubmit={disableMfa}><label>Password to disable 2FA<input type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} required /></label><button className="tmp-auth-secondary" disabled={busy}>Disable email 2FA</button></form>}
    </div>
    {user.role === "owner" && <section className="tmp-security-collaborators"><div className="tmp-security-section-title"><div><p className="tmp-auth-eyebrow">MINECRAFT COLLABORATION / OWNER ONLY</p><h3>Collaborators</h3><p>Viewer accounts can read Minecraft status, non-identifying settings, and bounded logs with player names redacted. Admins can use approved Minecraft controls and view player/plugin inventories. Collaborators cannot access the TMP dashboard, Mail, or Cloud; account security and OAuth remain owner-only.</p></div><UserRoundCog size={20} /></div>
      <form className="tmp-security-invite-form" onSubmit={invite}><label>Email address<input type="email" value={email} onChange={event => setEmail(event.target.value)} autoComplete="email" required maxLength={254} /></label><label>Minecraft role<select value={role} onChange={event => setRole(event.target.value as "admin" | "viewer")}><option value="viewer">Viewer · Minecraft read-only</option><option value="admin">Admin · Minecraft controls</option></select></label><button className="tmp-auth-primary" disabled={busy}><UserPlus size={15} /> Send invitation</button></form>
      <div className="tmp-security-people">{users.map(person => <div className="tmp-security-person" key={person.id}><div><strong>{person.email}</strong><small>{person.role === "owner" ? "Owner · full TMP access" : `Minecraft ${person.role}`}{person.mfaEmail ? " · email 2FA" : ""}</small></div>{person.role !== "owner" && <><select aria-label={`Minecraft role for ${person.email}`} value={person.role} onChange={event => void updateRole(person, event.target.value as "admin" | "viewer")} disabled={busy}><option value="viewer">Viewer</option><option value="admin">Admin</option></select><button className="tmp-security-icon-button" type="button" title={`Remove ${person.email}`} onClick={() => void removeUser(person)} disabled={busy}><UserRoundX size={16} /></button></>}</div>)}
        {invitations.map(invitation => <div className="tmp-security-person pending" key={invitation.id}><div><strong>{invitation.email}</strong><small>Minecraft invitation pending · {invitation.role} · expires {new Date(invitation.expiresAt * 1000).toLocaleDateString()}</small></div><button className="tmp-auth-secondary" type="button" onClick={() => void revokeInvitation(invitation)} disabled={busy}>Revoke</button></div>)}
        {!users.length && !invitations.length && <p className="tmp-security-hint">No collaborators or pending invitations yet.</p>}
      </div>
    </section>}
    {(notice || error) && <p className={error ? "tmp-auth-error" : "tmp-auth-notice"} role={error ? "alert" : "status"}>{error || notice}</p>}
    {busy && <span className="tmp-security-busy"><LoaderCircle className="tmp-auth-spin" size={14} /> Working securely…</span>}
  </section>;
}
