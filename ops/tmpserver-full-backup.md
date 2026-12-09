# Encrypted daily server backup

The new timer runs at midnight in `Europe/London`. It copies local system files, HDD Cloud data, and a recent Minecraft snapshot into three separately encrypted archives on the verified HDD. It never overwrites or prunes backups. This is a file-level recovery set, not a disk image or a guaranteed one-step operating-system restore.

**Privacy limitation:** the existing `/usr/local/bin/tmpserver-minecraft-snapshot` writes its own `minecraft-*.tar.gz` and Compose file in plaintext on the NTFS HDD. That mount's `uid=1001,gid=1001,umask=0027` cannot enforce root-only access. The full-backup job does not create that plaintext copy; it encrypts a recent, checksummed copy already made by the existing snapshot job. Enabling or running the existing snapshot job continues to create plaintext snapshots, which may contain Minecraft or Compose secrets. Encrypting the new recovery set does not protect those existing plaintext files. Do not delete or replace existing snapshots automatically; assess their exposure and arrange a separate secure Minecraft snapshot design before relying on NTFS permissions for secrecy.

## What is captured

Each complete run is a new directory under `/opt/tmpserver/cloud/tmpserver-full-backups`. It has:

- `server.tar.gz.gpg`: the system root and other local block-backed mounts, including `/etc`, `/home`, `/root`, `/opt/tmpserver` except Cloud and live Minecraft data, and `/var/lib` except the exclusions below. It includes application files, host-agent settings, systemd units, Cloudflare/cloudflared configuration, Gmail tokens, network configuration, SSH material, and auth data when those are present in the selected filesystems. A package list, enabled-unit list and mount list are in `tmpserver-full-backup-metadata/` inside this archive. Original ACLs, extended attributes and numeric owners are requested from GNU tar.
- `cloud.tar.gz.gpg`: the existing Cloud files from the pinned HDD directory. It excludes `tmpserver-full-backups`, `minecraft-snapshots`, `minecraft-latest.tar.gz` and `minecraft-latest.tar.gz.sha256` to avoid recursion and redundant Minecraft copies. Other existing Cloud files are not altered.
- `minecraft.tar.gz.gpg`: the latest existing `minecraft-*.tar.gz` snapshot, selected by modification time. It must be at most 26 hours old, have the snapshot tool's SHA-256 file, match that checksum, and pass a tar/gzip read. The snapshot was created separately by `/usr/local/bin/tmpserver-minecraft-snapshot`, which handles live world saves. A stale, missing, corrupt, or incomplete snapshot makes the full backup fail. The full backup does not itself invoke the snapshot tool. Check the separate Minecraft timer and its latest successful run; its normal 09:00 snapshot is used at midnight.
- `SHA256SUMS` and `COMPLETE`: checksums of the ciphertext and a final completion marker. A directory without `COMPLETE` is an incomplete run. Failed partial files are left in place for inspection; nothing is automatically deleted.

Regular SQLite files discovered by their header are copied using SQLite's online backup API, including committed WAL data. Each resulting database passes `PRAGMA quick_check`; raw SQLite databases and their WAL/SHM/journal files are omitted from the tar. The default `/var/lib/tmpserver-auth/auth.sqlite3` must be found. If the service's `TMP_AUTH_DB` points elsewhere, set `TMP_FULL_BACKUP_AUTH_DB` to that absolute regular-file path in a root-owned systemd drop-in before starting the timer. Do not put the auth database on a filesystem excluded below. The key directory is intentionally excluded.

The server archive excludes `/proc`, `/sys`, `/dev`, `/run`, `/tmp`, `/mnt`, `/media`, `/snap`, `/lost+found`, `/opt/tmpserver/cloud`, `/opt/tmpserver/minecraft/data`, `/etc/tmpserver-full-backup`, `/var/lib/docker`, `/var/lib/containerd`, `/var/cache`, and `/var/log`. Virtual filesystems are not archived. Unsupported network filesystems, same-device bind mounts or subvolumes outside those exclusions cause failure rather than silent inclusion. Nested mounts within included Cloud data also cause failure. Docker images, container filesystems and named volumes are not backed up; reinstall or back them up separately. Live Minecraft data is included only through the separate Minecraft snapshot. Back up external databases, remote services and any application data outside this scope separately.

Other live non-SQLite files are collected over time, not as an atomic whole-server snapshot. A file that changes while tar reads it normally causes a failed run. Consistency across different databases, services and files is not guaranteed. `/run` holds temporary root-only plaintext SQLite copies while the job runs; make sure its tmpfs has enough free space and that swap is encrypted or disabled if plaintext swap exposure is unacceptable. Large databases may exhaust tmpfs and cause a safe failure.

The HDD also holds the original Cloud data. A backup on that same physical HDD does not protect Cloud data from HDD failure, theft, or destruction. Copy complete encrypted runs to an independent device or location and keep the key separately from both. Existing plaintext backups are unaffected by this script.

## Install without replacing anything

Run these steps on the server from the checked-out application directory. They do not install packages. `python3` with SQLite, GNU tar, GnuPG, `findmnt`, `blkid`, `dpkg-query`, and systemd are required. First check the utilities and run the isolated tests before enabling the service:

```bash
cd /opt/tmpserver/app || exit 1
command -v python3 tar gpg findmnt blkid dpkg-query systemctl
python3 -c 'import sqlite3; print(sqlite3.sqlite_version)'
sudo python3 ops/tmpserver-full-backup-tests.py
```

Install only if all target paths are absent. The installer uses exclusive creation; if any target exists, it refuses to replace it. If installation is interrupted, inspect the already-created files before deciding how to proceed.

```bash
sudo python3 - <<'PY'
import os, shutil
files = [
    ('ops/tmpserver-full-backup', '/usr/local/bin/tmpserver-full-backup', 0o750),
    ('ops/tmpserver-full-backup.service', '/etc/systemd/system/tmpserver-full-backup.service', 0o644),
    ('ops/tmpserver-full-backup.timer', '/etc/systemd/system/tmpserver-full-backup.timer', 0o644),
]
if any(os.path.lexists(dst) for _, dst, _ in files):
    raise SystemExit('A target already exists. Stop and inspect it; nothing was overwritten.')
for src, dst, mode in files:
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, 'wb') as out, open(src, 'rb') as inp:
        os.fchmod(out.fileno(), mode)
        shutil.copyfileobj(inp, out)
        out.flush()
        os.fsync(out.fileno())
print('Installed new files without replacement.')
PY
```

Create the key once. This creates `/etc/tmpserver-full-backup/backup.key` with 256 bits of randomness, under a root-only directory, and refuses to replace any existing file. Never paste or print the key, including in a support chat.

```bash
sudo /usr/local/bin/tmpserver-full-backup --init-key
```

Before enabling the timer, copy the key to an independent encrypted offline recovery medium. The following example assumes the medium is already unlocked and mounted at `/mnt/recovery-key-vault`, is not the backup HDD or server disk, and has a root-only directory. Choose and verify the destination yourself. The command refuses to replace a file and compares the result without displaying the key:

```bash
sudo python3 - <<'PY'
import os
src = '/etc/tmpserver-full-backup/backup.key'
dst = '/mnt/recovery-key-vault/tmpserver-full-backup.key'  # independent encrypted medium
with open(src, 'rb') as f:
    data = f.read()
fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
with os.fdopen(fd, 'wb') as f:
    f.write(data)
    f.flush()
    os.fsync(f.fileno())
with open(dst, 'rb') as f:
    if f.read() != data:
        raise SystemExit('Key copy comparison failed; investigate privately.')
print('Independent key copy verified; unmount and store the medium securely.')
PY
```

The recovery key must remain recoverable after loss of the server and HDD. Keep it off both, and protect it from other users. Losing it makes these encrypted archives unreadable. Anyone who obtains it can decrypt them.

Make sure the expected UUID is mounted at `/mnt/tmpserver-hdd`, `/opt/tmpserver/cloud` is the exact bind of `/mnt/tmpserver-hdd/tmpserver-cloud`, and a recent successful Minecraft snapshot exists. If the Minecraft snapshot process is not installed or configured, fix that separately first. Then:

```bash
sudo systemd-analyze verify /etc/systemd/system/tmpserver-full-backup.service /etc/systemd/system/tmpserver-full-backup.timer
sudo systemctl daemon-reload
sudo systemctl enable --now tmpserver-full-backup.timer
sudo systemctl list-timers tmpserver-full-backup.timer --no-pager
sudo systemctl start tmpserver-full-backup.service
sudo systemctl status tmpserver-full-backup.service --no-pager --full
sudo journalctl -u tmpserver-full-backup.service -n 80 --no-pager -o cat
```

A manually started service returns after the backup completes. Only consider a run successful when the service succeeds and its directory contains `COMPLETE`. If the machine was off at midnight, `Persistent=true` requests a catch-up run after boot, but the snapshot-age and drive checks still apply. A missing drive causes failure rather than writing to the unmounted system-disk Cloud folder. Check the journal and run the service again manually after fixing the cause. The service timeout is 12 hours. Monitor the timer, failures and free space: a full copy is made every time and no retention or cleanup is automatic.

## Check and recover

Select a completed directory and verify its ciphertext checksums without disclosing the key:

```bash
BACKUP='/opt/tmpserver/cloud/tmpserver-full-backups/REPLACE-WITH-COMPLETE-DIRECTORY'
sudo sh -c 'cd "$1" && test -f COMPLETE && sha256sum -c SHA256SUMS' sh "$BACKUP"
```

The job itself decrypts and reads all three archives before marking a run complete. Periodically also test recovery on an isolated machine or root-only local staging filesystem with enough capacity, using the key recovered from the independent medium. Do not extract over a live system. For example, after placing the recovered key at a root-readable path, list the archive privately:

```bash
KEY='/secure/root-only/path/to/recovered.key'
sudo bash -o pipefail -c 'gpg --batch --pinentry-mode loopback --passphrase-file "$1" --decrypt "$2" | tar -tzf - >/dev/null' bash "$KEY" "$BACKUP/server.tar.gz.gpg"
```

Use the same check for `cloud.tar.gz.gpg` and `minecraft.tar.gz.gpg`, then perform an isolated extraction and application-specific restore test. Restoring the OS still requires suitable installation media, partition and filesystem creation, bootloader and possibly UEFI reconstruction, package and service setup, and careful restoration of selected files. Cloud data, Minecraft, other databases and container volumes need their own recovery steps; validate each before reconnecting services.
