import { useEffect, useState } from "react";
import { LockKeyhole, LogOut, Mail, Settings2, ShieldCheck, X } from "lucide-react";
import MailPanel from "@/pages/MailPanel";
import TMPAccountSecurity from "@/components/TMPAccountSecurity";
import { useTMPAuth } from "@/lib/tmp-auth";
import "./TMPMailWorkspace.css";

export default function TMPMail() {
  const { user, request, signOut } = useTMPAuth();
  const [settingsOpen, setSettingsOpen] = useState(false);

  useEffect(() => { document.title = "TMP Mail · TMP Server"; }, []);
  useEffect(() => {
    const close = (event: KeyboardEvent) => { if (event.key === "Escape") setSettingsOpen(false); };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, []);

  if (!user) return null;
  return <div className="tm-mail-app tm-mail-app-open">
    <header className="tm-mail-topbar">
      <a className="tm-mail-brand" href="https://tmpserver.com/" aria-label="TMP Server dashboard">
        <span className="tm-mail-brand-mark"><Mail size={18} /></span>
        <span><strong>TMP</strong><b>MAIL</b><small>PRIVATE SHARED MAILBOX</small></span>
      </a>
      <div className="tm-mail-top-actions">
        <span className="tm-mail-private"><ShieldCheck size={14} /> Signed in as {user.role}</span>
        {user.role === "owner" && <button className="button secondary" type="button" onClick={() => setSettingsOpen(true)}><Settings2 size={14} /> Account security</button>}
        <button className="button secondary" type="button" onClick={() => void signOut()}><LogOut size={14} /> Sign out</button>
      </div>
    </header>
    <main className="tm-mail-main"><MailPanel request={request} ownerEmail={user.email} role={user.role} variant="workspace" /></main>
    <footer className="tm-mail-footer"><LockKeyhole size={13} /> TMP Server · Gmail mailbox access requires the shared TMP password · <a href="https://tmpserver.com/">Return to dashboard</a></footer>
    {settingsOpen && user.role === "owner" && <div className="tm-mail-security-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) setSettingsOpen(false); }}><section className="tm-mail-security-dialog" role="dialog" aria-modal="true" aria-labelledby="tm-mail-security-title"><header><h2 id="tm-mail-security-title">Account security</h2><button type="button" onClick={() => setSettingsOpen(false)} aria-label="Close account security"><X size={18} /></button></header><TMPAccountSecurity embedded /></section></div>}
  </div>;
}
