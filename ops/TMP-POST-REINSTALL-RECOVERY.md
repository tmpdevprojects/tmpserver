# TMP Server post-reinstall recovery

This runbook brings the current Linux installation back using the existing files. It does not format the HDD, merge Cloud folders, extract an archive over Minecraft data, or print credentials. The source repository change for this drive is commit `aa6609e` (`4C52C2D352C2C146`).

## Confirmed state and recovery rules

The latest host output reports Docker, cloudflared, and `tmpserver-host-agent` active; the public API health endpoint returned HTTP 200; and the owner auth database reported initialized. The external NTFS volume labeled `New Volume` is the 931.5 GB Cloud HDD. It contains `/tmpserver-cloud` and is currently mounted by the desktop at `/media/charlie/New Volume`. The system-disk Cloud path still contains `minecraft-latest.tar.gz` (216,903,773 bytes). The Minecraft data tree already has a world at `/opt/tmpserver/minecraft/data/world/level.dat`, but the `tmpserver-minecraft` container is absent. The daily snapshot, update, and hourly digest timers were reported inactive. Gmail's host environment file and OAuth token were reported missing.

Keep `/opt/tmpserver/minecraft/data` as the live world. Keep both system-disk and HDD Cloud contents. Do not extract either backup archive over current files. Do not print `/etc/tmpserver/host-agent.env`, Gmail secrets, OAuth tokens, or a fully rendered Compose configuration.

## 1. Pull the repository update without discarding local files

Run on the Linux host:

```bash
cd /opt/tmpserver/app || exit 1
git status --short
git fetch origin
printf 'Local: '; git rev-parse --short HEAD
printf 'Remote: '; git rev-parse --short origin/main
```

If tracked files show local modifications, stop and preserve them for review. Do not use `reset`, `clean`, or `stash`. If there are no tracked modifications and the branch is behind, fast-forward:

```bash
git pull --ff-only origin main
python3 -B - <<'PY'
from pathlib import Path
compile(Path('host-agent.py').read_text(), 'host-agent.py', 'exec')
print('host-agent.py syntax OK')
PY
sudo systemctl restart tmpserver-host-agent
sudo systemctl is-active tmpserver-host-agent
curl -fsS --max-time 5 http://127.0.0.1:8787/api/health
```

## 2. Preserve the root-disk Cloud backup, then configure the HDD mount

First confirm the drive identity, mount, and existing folders. Do not proceed if the UUID differs or the existing HDD Cloud directory is missing:

```bash
UUID=4C52C2D352C2C146
DRIVE='/media/charlie/New Volume'
DEV="$(sudo blkid -U "$UUID")"
printf 'Device: %s\nUUID: ' "$DEV"
sudo blkid -s UUID -o value "$DEV"
sudo findmnt -rn -S "$DEV" -o TARGET,SOURCE,FSTYPE
sudo test -d "$DRIVE/tmpserver-cloud"
sudo test -f /opt/tmpserver/cloud/minecraft-latest.tar.gz
sudo ls -lah "$DRIVE/tmpserver-cloud" /opt/tmpserver/cloud
```

Create a unique, no-clobber copy of the system-disk Minecraft backup inside the HDD Cloud folder. This leaves the original root-disk file intact and does not replace any HDD file:

```bash
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
PRESERVED="$DRIVE/tmpserver-cloud/minecraft-latest.from-system-disk-$STAMP.tar.gz"
sudo test ! -e "$PRESERVED" || { echo 'Destination exists; stop'; exit 1; }
sudo cp --no-clobber --reflink=never --preserve=mode,timestamps \
  /opt/tmpserver/cloud/minecraft-latest.tar.gz "$PRESERVED"
sudo sync -f "$PRESERVED"
sudo sha256sum /opt/tmpserver/cloud/minecraft-latest.tar.gz "$PRESERVED"
```

The two hashes must match. Keep both copies. Do not copy an entire Cloud tree over the existing HDD tree.

Back up `/etc/fstab` and inspect existing entries before editing. Replace the old HDD and Cloud mount entries if they exist; do not leave duplicate entries. Check `ntfs-3g` and Charlie's numeric IDs first:

```bash
command -v ntfs-3g
id -u charlie
id -g charlie
sudo grep -nE 'tmpserver-hdd|opt/tmpserver/cloud' /etc/fstab || true
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
sudo test ! -e "/etc/fstab.before-tmpserver-$STAMP" || exit 1
sudo cp -a -- /etc/fstab "/etc/fstab.before-tmpserver-$STAMP"
sudoedit /etc/fstab
```

In `sudoedit`, keep unrelated lines. Use these two entries, replacing `<CHARLIE_UID>` and `<CHARLIE_GID>` with the numbers printed by `id`:

```text
UUID=4C52C2D352C2C146 /mnt/tmpserver-hdd ntfs-3g uid=<CHARLIE_UID>,gid=<CHARLIE_GID>,umask=0027,nofail,x-systemd.automount,x-systemd.device-timeout=10 0 0
/mnt/tmpserver-hdd/tmpserver-cloud /opt/tmpserver/cloud none bind,nofail,x-systemd.requires-mounts-for=/mnt/tmpserver-hdd 0 0
```

Save and close the editor. If `ntfs-3g` is not installed, install it with `sudo apt-get update && sudo apt-get install -y ntfs-3g` before mounting. If the HDD is still mounted at `/media/charlie/New Volume`, close file-manager windows and unmount that exact path. If unmounting fails, stop; do not force it.

```bash
if sudo findmnt -rn -M '/media/charlie/New Volume' >/dev/null 2>&1; then
  sudo umount -- '/media/charlie/New Volume' || { echo 'Unmount failed; stop'; exit 1; }
fi
sudo systemctl daemon-reload
HDD_AUTO="$(systemd-escape --path --suffix=automount /mnt/tmpserver-hdd)"
HDD_UNIT="$(systemd-escape --path --suffix=mount /mnt/tmpserver-hdd)"
CLOUD_UNIT="$(systemd-escape --path --suffix=mount /opt/tmpserver/cloud)"
printf 'Units: %s %s %s\n' "$HDD_AUTO" "$HDD_UNIT" "$CLOUD_UNIT"
sudo systemctl start "$HDD_AUTO"
sudo systemctl start "$HDD_UNIT"
sudo test -d /mnt/tmpserver-hdd/tmpserver-cloud
sudo findmnt --verify --verbose
sudo systemctl start "$CLOUD_UNIT"
sudo findmnt -rn -M /mnt/tmpserver-hdd -o TARGET,SOURCE,FSTYPE,MAJ:MIN
sudo findmnt -rn -M /opt/tmpserver/cloud -o TARGET,SOURCE,FSTYPE,MAJ:MIN
sudo stat -Lc '%d:%i %n' /mnt/tmpserver-hdd/tmpserver-cloud /opt/tmpserver/cloud
```

The two `stat` identity values must match. The first mount must be backed by the device whose UUID is `4C52C2D352C2C146`; the second must be an active bind on that same device. If either check fails, stop. Do not upload to Cloud or start backups until the verified bind is active. The `x-systemd.automount` entry makes access to `/mnt/tmpserver-hdd` trigger a mount when the drive is present; the host agent and backup scripts also fail closed rather than using the root-disk folder when it is not mounted.

## 3. Restore Docker Compose and start the existing Minecraft world

The host reports Docker CLI 20.10.24 on `amd64`, while its apt sources have no `docker-compose-plugin` package. Docker 20.10 documentation supports Compose CLI plugins with Docker CLI 18.09 and newer. Install the official Compose v2.39.4 binary as a CLI plugin, checking its published SHA-256 before installation. This leaves Debian's `docker.io`, `dockerd`, and containerd packages unchanged. The manually installed plugin will not auto-update. See the [official Compose plugin instructions](https://docs.docker.com/compose/install/linux/), [Docker 20.10 release notes](https://docs.docker.com/engine/release-notes/20.10/), and [Debian Docker package conflict notes](https://docs.docker.com/engine/install/debian/).

```bash
docker --version
dpkg --print-architecture
sudo docker compose version 2>/dev/null || true
```

Only continue if the architecture is `amd64` and `docker compose version` is unavailable. This installer stops if a Compose plugin already exists at a standard root or system plugin path; it never overwrites one:

```bash
set -eu
VERSION=v2.39.4
PLUGIN=/usr/local/lib/docker/cli-plugins/docker-compose
for dir in /root/.docker/cli-plugins /usr/local/lib/docker/cli-plugins \
           /usr/local/libexec/docker/cli-plugins /usr/lib/docker/cli-plugins \
           /usr/libexec/docker/cli-plugins; do
  if sudo test -e "$dir/docker-compose"; then
    printf 'Existing Compose plugin at %s; stop and inspect it first.\n' "$dir/docker-compose" >&2
    exit 1
  fi
done
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
curl -fL --retry 3 \
  "https://github.com/docker/compose/releases/download/${VERSION}/docker-compose-linux-x86_64" \
  -o "$tmp"
printf '%s  %s\n' \
  7af95166a730b87e172d4fc9aefea8725d3c6c7327d59149267b452114ddb7d4 "$tmp" |
  sha256sum --check --status - || { echo 'Compose checksum mismatch; stop.' >&2; exit 1; }
sudo install -d -o root -g root -m 0755 "$(dirname "$PLUGIN")"
sudo install -o root -g root -m 0755 "$tmp" "$PLUGIN"
sudo docker compose version
```

If `docker compose version` fails, stop before starting Minecraft. Once it reports a version, confirm that the current world and Compose file still exist, and that Compose points to the existing `/data` directory, uses a restart policy, and publishes Bedrock on both TCP and UDP. This parser prints only safe service fields; it never prints environment values:

```bash
sudo test -f /opt/tmpserver/minecraft/data/world/level.dat
sudo test -f /opt/tmpserver/minecraft/compose.yml
sudo docker compose -f /opt/tmpserver/minecraft/compose.yml config --format json |
python3 -c 'import json,sys; c=json.load(sys.stdin); s=c.get("services",{}).get("minecraft");
if not s: raise SystemExit("STOP: Compose service minecraft is missing")
print("container:",s.get("container_name")); print("image:",s.get("image")); print("restart:",s.get("restart"))
for v in s.get("volumes",[]): print("volume:",v.get("source"),"->",v.get("target"))
ports={(int(p.get("target",0)),p.get("protocol","tcp")) for p in s.get("ports",[])}
for p in s.get("ports",[]): print("port:",p.get("published"),"->",str(p.get("target"))+"/"+p.get("protocol","tcp"))
if s.get("container_name")!="tmpserver-minecraft": raise SystemExit("STOP: unexpected container name")
if not any(v.get("type")=="bind" and v.get("target")=="/data" and v.get("source")=="/opt/tmpserver/minecraft/data" for v in s.get("volumes",[])): raise SystemExit("STOP: Compose does not bind the existing world")
if s.get("restart") not in ("unless-stopped","always"): raise SystemExit("STOP: configure a Docker restart policy before starting")
if not {(25565,"tcp"),(19132,"tcp"),(19132,"udp")}.issubset(ports): raise SystemExit("STOP: required Java/Bedrock TCP/UDP mappings are incomplete")'
```

Review the printed image and the local image list. Do not let a missing `latest` image pull a newer server build against the existing world. If the expected image already exists locally and the checks above pass, start using the current data without pulling:

```bash
sudo docker image ls --format '{{.Repository}}:{{.Tag}} {{.ID}}' | grep 'itzg/minecraft-server' || true
sudo docker compose -f /opt/tmpserver/minecraft/compose.yml up -d --pull never minecraft
sudo docker ps --filter name=tmpserver-minecraft
sudo docker inspect --format '{{.HostConfig.RestartPolicy.Name}}' tmpserver-minecraft
sudo docker exec tmpserver-minecraft rcon-cli list
sudo ss -lntup | grep -E ':(25565|19132)\b' || true
```

If the image is not local, or Compose validation stops, do not run `up` without `--pull never` and do not extract either archive. Send the safe image/restart/volume/port output and the error so the image version can be matched to the existing world. The existing Geyser and Floodgate files should remain in the current `data/plugins` directory; no plugin reinstallation is needed unless the server log shows a specific missing-plugin error.

## 4. Enable the 22:00 external-HDD snapshot

After the HDD bind passes verification, install the updated rolling backup and daily snapshot units. These snapshot commands preserve existing snapshots and fail closed if the drive or bind is absent:

```bash
cd /opt/tmpserver/app || exit 1
bash -n ops/tmpserver-minecraft-backup
bash -n ops/tmpserver-minecraft-snapshot
sudo install -m 0750 ops/tmpserver-minecraft-backup /usr/local/bin/tmpserver-minecraft-backup
sudo install -m 0750 ops/tmpserver-minecraft-snapshot /usr/local/bin/tmpserver-minecraft-snapshot
sudo install -m 0644 ops/tmpserver-minecraft-snapshot.service /etc/systemd/system/tmpserver-minecraft-snapshot.service
sudo install -m 0644 ops/tmpserver-minecraft-snapshot.timer /etc/systemd/system/tmpserver-minecraft-snapshot.timer
sudo systemd-analyze verify /etc/systemd/system/tmpserver-minecraft-snapshot.service /etc/systemd/system/tmpserver-minecraft-snapshot.timer
sudo systemctl daemon-reload
sudo systemctl enable --now tmpserver-minecraft-snapshot.timer
sudo systemctl list-timers tmpserver-minecraft-snapshot.timer --no-pager
```

The timer runs daily at 22:00 `Europe/London`. After the world is running, test one snapshot and confirm the archive and checksum paths in the journal:

```bash
sudo systemctl start tmpserver-minecraft-snapshot.service
sudo systemctl --no-pager --full status tmpserver-minecraft-snapshot.service
sudo journalctl -u tmpserver-minecraft-snapshot.service -n 40 --no-pager -o cat
```

Leave the Minecraft update timer disabled until the world is confirmed healthy. Automatic `latest` updates can change the server version and world format.

## 5. Restore Gmail privately

The repository setup guide has the exact OAuth fields and file permissions. On the Linux host, use `sudoedit` to enter the Google Web client ID and client secret locally. Never put either value in chat or a command line:

```bash
sudo install -d -o root -g root -m 0700 /etc/tmpserver
sudoedit /etc/tmpserver/gmail.env
```

The file needs `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, and `GMAIL_TOKEN_PATH=/var/lib/tmpserver-gmail/oauth.json`. Then install the systemd drop-in and restart the agent:

```bash
sudo chown root:root /etc/tmpserver/gmail.env
sudo chmod 0600 /etc/tmpserver/gmail.env
sudo install -d -o root -g root -m 0755 /etc/systemd/system/tmpserver-host-agent.service.d
sudo install -m 0644 /opt/tmpserver/app/ops/tmpserver-host-agent-gmail.conf /etc/systemd/system/tmpserver-host-agent.service.d/20-gmail.conf
sudo install -d -o root -g root -m 0700 /var/lib/tmpserver-gmail
sudo systemctl daemon-reload
sudo systemctl restart tmpserver-host-agent
sudo systemctl is-active tmpserver-host-agent
```

Sign in at `https://mail.tmpserver.com` and select **Connect Google** for the owner mailbox. The token file is created only after successful authorization. Confirm that TMP Mail reports Gmail connected. Do not read or print the token file or host-agent environment files.

## 6. Verify startup after a reboot

The latest report already showed Docker, cloudflared, and the host agent active. Confirm they are enabled, plus the DDNS and Minecraft snapshot timers:

```bash
sudo systemctl enable docker cloudflared tmpserver-host-agent tmpserver-cloudflare-ddns.timer tmpserver-minecraft-snapshot.timer
systemctl is-enabled docker cloudflared tmpserver-host-agent tmpserver-cloudflare-ddns.timer tmpserver-minecraft-snapshot.timer
systemctl is-active docker cloudflared tmpserver-host-agent tmpserver-cloudflare-ddns.timer tmpserver-minecraft-snapshot.timer
```

After Cloud, Minecraft, and Gmail pass their checks, schedule a maintenance reboot. After boot, verify `/api/health`, the HDD bind, the Minecraft container restart policy, and the snapshot timer. For power restoration after an electrical outage, set the computer firmware option named **Restore on AC Power Loss**, **AC Back**, or similar to **Power On**; Linux cannot power the computer on while it is physically off.

The hourly digest timer was reported inactive and its Python script is an untracked host file. Preserve that file. Check `systemctl list-unit-files 'tmpserver-hourly-digest*'` and inspect the service/timer state without printing environment contents. Re-enable it only after its unit files and private SMTP configuration are confirmed present.
