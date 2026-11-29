# Shared TMP authentication and Minecraft panel rollout

This repository adds a shared host-issued password session for `tmpserver.com`, `mail.tmpserver.com`, `cloud.tmpserver.com`, and `minecraft.tmpserver.com`. The owner retains access across all four sites. Viewer/Admin collaborators are scoped to the Minecraft panel only: Viewers can read permitted Minecraft status, redacted settings, and bounded logs; Admins can perform approved Minecraft operations. The host agent denies collaborator API access to dashboard, Mail, and Cloud routes, and the shared login gate blocks those non-Minecraft surfaces. **A GitHub Pages deployment alone does not activate the host-side APIs.** The Linux host must install the updated repository and restart `tmpserver-host-agent`; the already-configured Cloudflare Minecraft route is separate from host activation.

The host-side auth database is created on first request at `/var/lib/tmpserver-auth/auth.sqlite3`; the host agent creates its directory with mode `0700` and its database files with mode `0600`. Keep that directory persistent and protected in the host's recovery plan. Do not copy it into Cloud storage or expose its contents.

## 1. Confirm GitHub Pages build settings

In GitHub, open **Settings → Secrets and variables → Actions**. Confirm the existing repository secrets are present and correct by name only: `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, and `VITE_SUPABASE_OWNER_EMAIL`. The owner email secret must match `OWNER_EMAIL` on the Linux host. The deployment workflow already sets `VITE_HOST_API_URL` to `https://api.tmpserver.com`; it does not need to be added as a secret. Do not paste or print any secret values.

Supabase email OTP is used only for the one-time owner bootstrap/recovery identity check. It is not the routine sign-in mechanism and its access token is not a TMP application session. The host agent issues the application session as a Secure, HttpOnly cookie after password sign-in.

## 2. Deploy the static site

After the approved repository update reaches `main`, GitHub Actions runs **Deploy TMP Server to GitHub Pages**. Check that run's result in the Actions tab. The panel is selected by hostname in the shared Pages build. The repository change does not itself create or modify Cloudflare DNS or Worker routes.

For `minecraft.tmpserver.com`, verify separately in Cloudflare that a proxied DNS record and Worker route deliver that hostname to the same Pages origin used by `tmpserver.com` and `mail.tmpserver.com`. Reuse the current proxy only after confirming its upstream and route behavior. No Cloudflare record or Worker is modified by these Git commands.

## 3. Update the Linux host agent

Run on the Linux server. These commands perform a fast-forward-only update, validate the Python source without writing bytecode, restart only the host-agent service, and check its health and Minecraft-origin CORS response. Review `git status --short` first; if it shows local modifications, stop and preserve/review them rather than using `reset --hard`, `clean`, or a blind stash.

```bash
cd /opt/tmpserver/app || exit 1
git status --short
git fetch origin
git pull --ff-only origin main
python3 - <<'PY'
from pathlib import Path
for name in ("host-agent.py", "ops/tmpserver_auth.py"):
    compile(Path(name).read_text(), name, "exec")
print("Host agent and auth store syntax OK")
PY
sudo systemctl restart tmpserver-host-agent
sleep 2
sudo systemctl is-active tmpserver-host-agent
curl -fsS --max-time 5 \
  -H 'Origin: https://minecraft.tmpserver.com' \
  http://127.0.0.1:8787/api/health
printf '\nAuth status (non-secret fields only):\n'
curl -fsS --max-time 5 \
  -H 'Origin: https://minecraft.tmpserver.com' \
  http://127.0.0.1:8787/api/auth/status
```

If the service is not `active`, or either request fails, stop and inspect only relevant service status/journal messages; do not print `/etc/tmpserver/host-agent.env`. Do not change Minecraft Compose, plugin/world ownership, Cloud data, the HDD, or the private digest sender as part of this rollout.

After installing the diagnostic update, if sign-in still fails, reproduce it once and inspect only the sanitized auth markers:

```bash
sudo journalctl -u tmpserver-host-agent --since "5 minutes ago" --no-pager -o cat \
  | grep 'tmpserver-auth: failure' | tail -20
```

These markers contain only a fixed auth route and exception class; they do not include the exception message, request body, email, password, or verification code. If no marker appears, the running host agent has not installed this diagnostic revision or the request did not reach its auth handler.

## 4. Optional email 2FA

Email 2FA is optional for the owner account only. Collaborators cannot manage account-security settings, so their sign-ins use their individual passwords without email 2FA. To make owner 2FA available, configure the host agent's private systemd environment with the already-approved secure SMTP provider and these variable names: `TMP_AUTH_SMTP_HOST`, `TMP_AUTH_SMTP_PORT`, `TMP_AUTH_SMTP_SECURITY` (`starttls` or `ssl`), `TMP_AUTH_SMTP_USER`, `TMP_AUTH_SMTP_PASSWORD`, and optionally `TMP_AUTH_SMTP_FROM`. Keep values only in the private host environment, never in GitHub Actions, the browser build, source control, or chat. Do not print the environment file. The UI reports whether the required settings are present; owner 2FA changes to enabled only after delivery and code verification succeed.

## 5. First owner sign-in and collaborator access

After both the Pages build and host-agent update are live, visit a TMP hostname. If the owner password database is not initialized, the shared gate offers one-time owner email verification and password creation. Use the configured owner address and a password of at least 12 characters. Routine sign-in then uses that password; the third consecutive failed account verification starts a one-hour lockout.

From the owner's Account security settings, send an invitation as Viewer or Admin. Invitees set their own password through the one-time invitation link. Each invited user sets their own password during first invitation acceptance; collaborator sign-in uses that password, while optional email 2FA is owner-account-only. Any account holder can use the self-service email-verified password reset; a completed reset revokes existing sessions. Viewer can read dashboard/status, Minecraft overview/redacted settings and bounded logs with player names redacted, Gmail mailbox content, and Cloud listings/previews/downloads; player identities in the player inventory and plugin inventory are Admin-only. Admin can use approved operational writes across the sites, including host-panel actions, Minecraft controls, supported Gmail send/star actions, and Cloud upload/delete. Neither role can manage collaborators, account security, OAuth credentials, or access the host OS/shell. These permissions are enforced by the host agent even if a caller bypasses the UI.

## Operational boundary

This guide documents source-level rollout steps, not proof of production installation. The repository tests and build do not verify the Linux service, database permissions under the actual service user, SMTP delivery, live cookie/CORS behavior, the Cloudflare route, or Minecraft connectivity. Confirm those separately after rollout. Never claim host activation based on a successful GitHub Pages build alone.
