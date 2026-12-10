# Minecraft Admin-panel update action

The Minecraft panel's **Update** button now starts the same tested updater script used by the weekly schedule, through a dedicated asynchronous systemd oneshot. It avoids the Cloudflare/proxy timeout risk of waiting for a full pull/restart in one web request. The panel polls a role-protected status endpoint and reports success, failure, or a safe deferral. Viewer users are denied lifecycle actions server-side.

The updater keeps its existing safety sequence: shared update/snapshot lock, no update while players are online, verified-HDD world backup, Paper image pull, current Geyser and Floodgate JAR downloads, forced recreation, then up to five minutes waiting for a healthy server. A manual request exits with a clear non-success code if players are online or another update/snapshot holds the lock; the scheduled job retains its existing defer-and-retry behavior.

## Install on the TMP Server host

After the repository update is available in `/opt/tmpserver/app`:

```bash
cd /opt/tmpserver/app || exit 1
git fetch origin
git pull --ff-only origin main
bash -n ops/tmpserver-minecraft-update
python3 -m py_compile host-agent.py
sudo install -m 0750 ops/tmpserver-minecraft-update /usr/local/bin/tmpserver-minecraft-update
sudo install -m 0644 ops/tmpserver-minecraft-update-manual.service /etc/systemd/system/tmpserver-minecraft-update-manual.service
sudo systemctl daemon-reload
sudo systemd-analyze verify /etc/systemd/system/tmpserver-minecraft-update-manual.service
sudo systemctl show tmpserver-minecraft-update-manual.service --property=LoadState,ActiveState,Result --no-pager
sudo systemctl restart tmpserver-host-agent
sudo systemctl is-active tmpserver-host-agent
```

The final `systemctl show` must report `LoadState=loaded`; the manual unit is not enabled at boot because it should run only when an Admin requests an update. The existing weekly updater timer is separate and should remain as configured. The Minecraft container must already be managed by `/opt/tmpserver/minecraft/compose.yml` and the backup script at `/usr/local/bin/tmpserver-minecraft-backup` must be installed.

Do not test by running the update script directly on a live server. Use the panel's **Update** button when no players are online; it will make the backup and show progress/result. If the operation fails, inspect only the service log:

```bash
sudo journalctl -u tmpserver-minecraft-update-manual.service -n 80 --no-pager
sudo systemctl show tmpserver-minecraft-update-manual.service --property=ActiveState,SubState,Result,ExecMainStatus --no-pager
```

An unavailable verified HDD prevents the request from starting. A player-online or lock-busy result is a safe deferral, not a partial update. The update can interrupt server availability while the image/plugins are being replaced and the container is restarting.
