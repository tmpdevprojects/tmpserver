# Daily backups and laptop screen

The schedules use `Europe/London` time, including daylight-saving changes. The Minecraft snapshot runs at **09:00**. The encrypted server backup runs at **00:00** and includes a recent Minecraft snapshot. Both require the confirmed HDD UUID `4C52C2D352C2C146` and its Cloud bind; they fail rather than write into the unmounted system-disk Cloud folder. Existing backups are not deleted. The machine and HDD must be on and available; the persistent timers can catch up after a missed scheduled time, but a failed backup must be investigated and retried.

These timers do not trigger a backup immediately when AC power is unplugged; that requires a separate power-event setup.

The midnight job copies system files, Cloud files and the recent Minecraft snapshot into encrypted archives. This is **not a bootable image**: Docker images and named volumes, external databases such as Supabase, and some runtime/cache paths are excluded. Live non-SQLite files are not captured atomically. The archive scope, limitations and recovery instructions are in [`tmpserver-full-backup.md`](tmpserver-full-backup.md). Cloud's originals and these backups are on the same HDD, so copy completed backup sets to a separate drive for protection against HDD failure. No automatic cleanup is configured; check free space because full copies will accumulate.

The separate 09:00 Minecraft snapshots are **not encrypted** and contain `compose.yml` as well as the world and plugins. The NTFS mount's permissions do not guarantee those files are root-only. Protect access to the disk; the encrypted midnight set does not secure these existing plaintext snapshots.

## 1. Pull the backup scripts

On the Linux laptop, run:

```bash
cd /opt/tmpserver/app && git status --short && git fetch origin && git pull --ff-only origin main
```

If Git reports a conflict or an untracked file in the way, stop and share the error. Do not reset, clean, or discard files. Verify prerequisites:

```bash
command -v python3 tar gpg findmnt blkid dpkg-query systemctl docker
python3 -c 'import sqlite3; print("SQLite available")'
sudo docker info --format 'Docker daemon reachable: {{.ServerVersion}}'
```

If a command or the Docker check fails, stop and share its error. Do not enable the timers yet. If `gpg` is missing, install `gnupg` with your package manager before continuing.

## 2. Install the scripts without discarding the current Minecraft setup

This block runs in a subshell, so an error ends the block rather than closing your terminal. It saves existing Minecraft script/unit files under a new root-only directory before updating them. New full-backup targets must be absent: if any already exists, it stops without replacing it.

```bash
(
  set -eu
  cd /opt/tmpserver/app
  for f in /usr/local/bin/tmpserver-full-backup \
           /etc/systemd/system/tmpserver-full-backup.service \
           /etc/systemd/system/tmpserver-full-backup.timer; do
    if sudo test -e "$f" || sudo test -L "$f"; then
      echo "STOP: $f already exists; inspect it before installing."
      exit 1
    fi
  done
  saved="$(sudo mktemp -d /root/tmpserver-before-backup-setup.XXXXXX)"
  for f in /usr/local/bin/tmpserver-minecraft-snapshot \
           /etc/systemd/system/tmpserver-minecraft-snapshot.service \
           /etc/systemd/system/tmpserver-minecraft-snapshot.timer; do
    if sudo test -e "$f" || sudo test -L "$f"; then
      sudo mkdir -p -- "$saved$(dirname "$f")"
      sudo cp -a -- "$f" "$saved$f"
    fi
  done
  echo "Previous files preserved under $saved"
  bash -n ops/tmpserver-minecraft-snapshot
  sudo install -m 0750 ops/tmpserver-minecraft-snapshot /usr/local/bin/tmpserver-minecraft-snapshot
  sudo install -m 0644 ops/tmpserver-minecraft-snapshot.service /etc/systemd/system/tmpserver-minecraft-snapshot.service
  sudo install -m 0644 ops/tmpserver-minecraft-snapshot.timer /etc/systemd/system/tmpserver-minecraft-snapshot.timer
  sudo python3 - <<'PY'
import os, shutil
files = [
    ('ops/tmpserver-full-backup', '/usr/local/bin/tmpserver-full-backup', 0o750),
    ('ops/tmpserver-full-backup.service', '/etc/systemd/system/tmpserver-full-backup.service', 0o644),
    ('ops/tmpserver-full-backup.timer', '/etc/systemd/system/tmpserver-full-backup.timer', 0o644),
]
if any(os.path.lexists(dst) for _, dst, _ in files):
    raise SystemExit('STOP: a full-backup target exists; nothing was overwritten.')
for src, dst, mode in files:
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, 'wb') as out, open(src, 'rb') as inp:
        os.fchmod(out.fileno(), mode)
        shutil.copyfileobj(inp, out)
        out.flush()
        os.fsync(out.fileno())
print('Installed full-backup files without replacing existing targets.')
PY
  sudo systemd-analyze verify /etc/systemd/system/tmpserver-minecraft-snapshot.service /etc/systemd/system/tmpserver-minecraft-snapshot.timer /etc/systemd/system/tmpserver-full-backup.service /etc/systemd/system/tmpserver-full-backup.timer
  sudo systemctl daemon-reload
)
```

If this block fails, stop and share the error. Some files may already have been installed; do not rerun it blindly. The preserved files remain under the printed `/root/tmpserver-before-backup-setup.*` directory.

## 3. Create the recovery key and test the backups

Create the encryption key once:

```bash
sudo /usr/local/bin/tmpserver-full-backup --init-key
```

The key is at `/etc/tmpserver-full-backup/backup.key`; do not print it or send it in chat. If it already exists, do **not** replace it. Keep a separate copy on an independent encrypted offline device, not only on the laptop or backup HDD. The detailed guide explains a no-overwrite copy. Losing the key makes the encrypted backups unreadable; anyone with it can decrypt them.

Run the Minecraft snapshot first:

```bash
sudo systemctl start tmpserver-minecraft-snapshot.service
sudo journalctl -u tmpserver-minecraft-snapshot.service -n 40 --no-pager -o cat
```

Wait for `Verified-HDD Minecraft snapshot written` and its checksum path. The job must be able to contact Docker. If Minecraft is running, RCON must confirm that saving was paused, flushed and resumed. If it fails, keep the timers disabled and share the journal output. Never extract an archive over the existing world as a troubleshooting step.

Now test the full backup. It can take a long time and considerable disk space:

```bash
sudo systemctl start tmpserver-full-backup.service
sudo systemctl status tmpserver-full-backup.service --no-pager --full
sudo journalctl -u tmpserver-full-backup.service -n 60 --no-pager -o cat
df -h /mnt/tmpserver-hdd
```

A successful run prints `Completed verified encrypted backup` and writes a `COMPLETE` marker in its timestamped backup directory. If it fails, share the journal output before enabling the timers. The current Minecraft snapshot must be less than 26 hours old, and the local auth database must be present; see the detailed guide if either requirement fails.

## 4. Enable and verify the schedules

Only after both manual tests succeed:

```bash
sudo systemctl enable --now tmpserver-minecraft-snapshot.timer tmpserver-full-backup.timer
sudo systemctl restart tmpserver-minecraft-snapshot.timer
sudo systemctl is-enabled tmpserver-minecraft-snapshot.timer tmpserver-full-backup.timer
sudo systemctl is-active tmpserver-minecraft-snapshot.timer tmpserver-full-backup.timer
sudo systemctl list-timers --all tmpserver-minecraft-snapshot.timer tmpserver-full-backup.timer --no-pager
```

The schedules are 09:00 and midnight in London time; `systemctl list-timers` displays them in the laptop's configured local time zone. Test the files by following the checksum and isolated recovery instructions in `tmpserver-full-backup.md`. Timer activation alone is not proof of successful backups. Neither timer starts or fixes the Minecraft server.

## 5. Keep the laptop awake and turn off the backlight

The following persistent systemd setting blocks normal sleep, suspend, hibernate and hybrid-sleep requests, including manually requested ones, until unmasked. It does not prevent shutdown, battery exhaustion, or every firmware-specific power action. Keep the lid open with ventilation unless your laptop is designed to cool while closed.

```bash
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target suspend-then-hibernate.target
systemctl is-enabled sleep.target suspend.target hibernate.target hybrid-sleep.target suspend-then-hibernate.target
```

To reverse this later:

```bash
sudo systemctl unmask sleep.target suspend.target hibernate.target hybrid-sleep.target suspend-then-hibernate.target
```

To switch off the built-in laptop backlight, first make sure `brightnessctl` is installed:

```bash
command -v brightnessctl || echo 'Install brightnessctl before using the backlight commands.'
```

If missing, use `sudo apt-get update && sudo apt-get install -y brightnessctl`. Know the restore command before turning the backlight off; use the brightness-up key or an SSH session if you cannot see the screen. Some hardware does not fully turn the backlight off at zero.

```bash
# Save the current brightness and set the built-in backlight to zero:
sudo brightnessctl -c backlight -s -n 0 set 0

# To restore the saved brightness later:
sudo brightnessctl -c backlight -r
```

This controls the built-in backlight, not necessarily external monitors. System sleep masking and the brightness setting are separate; the computer still needs power and network connectivity to host the server.
