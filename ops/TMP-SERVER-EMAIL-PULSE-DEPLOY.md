# TMP Server email pulse deployment

The repository now includes an hourly pulse renderer/sender and a responsive HTML email with a plain-text alternative. The sender reads SMTP settings only from its process environment, does not open `/etc/tmpserver/host-agent.env`, and excludes raw logs and credentials. It reports CPU, memory, system disk, uptime, host OS/agent, Minecraft, Java/Bedrock listeners, the verified Cloud HDD, snapshot checksum state, service states, and concise alerts.

The v2 timer is intentionally separate from any existing host-only pulse sender or timer. The prior host sender was untracked in Git, so do not overwrite or remove it until it has been compared and the new sender has been tested.

## Install and render-only test

From the server's repository checkout, after fetching the authorized repository update:

```bash
cd /opt/tmpserver/app || exit 1
git fetch origin
git pull --ff-only origin main
python3 -m unittest ops.test_tmpserver_hourly_digest
sudo install -m 0750 ops/tmpserver_hourly_digest.py /usr/local/bin/tmpserver-hourly-digest-v2
sudo install -m 0644 ops/tmpserver-hourly-digest-template.html /usr/local/bin/tmpserver-hourly-digest-template.html
sudo /usr/local/bin/tmpserver-hourly-digest-v2 --check
```

`--check` reads live host status and renders the template, but does not send email or read SMTP values. It should report a render summary and exit successfully; status warnings are data, not render errors.

## Configure private SMTP environment

First inspect only the existing unit/timer names and state (do not print any environment file):

```bash
systemctl list-timers --all 'tmpserver-hourly-digest*' --no-pager
systemctl is-active tmpserver-hourly-digest.timer 2>/dev/null || true
```

Create a dedicated environment file with only the SMTP values needed by the pulse. Use the same approved SMTP provider already used for TMP operational mail; enter values privately in the editor, not in chat or a shell command:

```bash
sudo install -d -m 0750 -o root -g root /etc/tmpserver
sudoedit /etc/tmpserver/hourly-digest.env
sudo chown root:root /etc/tmpserver/hourly-digest.env
sudo chmod 0600 /etc/tmpserver/hourly-digest.env
```

The file needs these keys (fill in privately):

```ini
SMTP_HOST=your-existing-smtp-host
SMTP_PORT=587
SMTP_SECURITY=starttls
SMTP_USER=your-existing-smtp-login
SMTP_PASSWORD=enter-the-existing-smtp-password-here
SMTP_FROM=the-authorized-sender-address
SMTP_TO=the-recipient-address
```

For implicit TLS use `SMTP_PORT=465` and `SMTP_SECURITY=ssl`. `SMTP_FROM` may be omitted to use the SMTP username. Multiple recipients may be comma- or semicolon-separated. The sender also accepts `SMTP_RECIPIENTS` instead of `SMTP_TO`. Do not paste the real values into terminal commands where they enter shell history. If the existing mail sender already has SMTP configuration, copy only the SMTP values privately in `sudoedit`; do not print the existing environment file.

## Install and test the v2 systemd unit

```bash
sudo install -m 0644 ops/tmpserver-hourly-digest-v2.service /etc/systemd/system/tmpserver-hourly-digest-v2.service
sudo install -m 0644 ops/tmpserver-hourly-digest-v2.timer /etc/systemd/system/tmpserver-hourly-digest-v2.timer
sudo systemctl daemon-reload
sudo systemd-analyze verify /etc/systemd/system/tmpserver-hourly-digest-v2.service /etc/systemd/system/tmpserver-hourly-digest-v2.timer
sudo systemctl start tmpserver-hourly-digest-v2.service
sudo systemctl --no-pager --full status tmpserver-hourly-digest-v2.service
sudo journalctl -u tmpserver-hourly-digest-v2.service -n 30 --no-pager -o cat
```

The log should say how many recipients were sent to, or give a redacted configuration/delivery error. It never logs credentials. Check the received email in a mobile and desktop mail client and confirm the HTML and text alternatives look right.

## Switch cadence only after a successful manual test

Avoid two hourly messages. Before enabling the new timer, confirm which existing timer invokes the current untracked sender. Preserve its unit and script as rollback copies; disable only that timer after the v2 manual send succeeds. Then:

```bash
sudo systemctl disable --now tmpserver-hourly-digest.timer
sudo systemctl enable --now tmpserver-hourly-digest-v2.timer
systemctl list-timers --all 'tmpserver-hourly-digest*' --no-pager
```

If the current installation uses a differently named timer, substitute its confirmed unit name rather than disabling a guessed service. To roll back, disable `tmpserver-hourly-digest-v2.timer` and re-enable the previously confirmed timer. This does not touch Gmail OAuth or TMP Mail.
