#!/usr/bin/env python3
"""Render and send the TMP Server hourly status pulse.

SMTP credentials are read only from the process environment; this module never
opens or prints the host-agent environment file or raw service logs.
"""
from __future__ import annotations

import datetime as dt
import email.message
import html
import os
import platform
import re
import shutil
import smtplib
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TEMPLATE_PATH = ROOT / "tmpserver-hourly-digest-template.html"
EXPECTED_HDD_UUID = "4C52C2D352C2C146"
HDD_MOUNT = Path("/mnt/tmpserver-hdd")
CLOUD_ROOT = Path("/opt/tmpserver/cloud")
MINECRAFT_DATA = Path("/opt/tmpserver/minecraft/data")
SERVICE_NAMES = (
    ("Docker", "docker.service"),
    ("Cloudflared tunnel", "cloudflared.service"),
    ("TMP host agent", "tmpserver-host-agent.service"),
    ("Minecraft update schedule", "tmpserver-minecraft-update.timer"),
    ("Minecraft backup schedule", "tmpserver-minecraft-snapshot.timer"),
    ("Full-server backup schedule", "tmpserver-full-backup.timer"),
    ("Cloudflare DNS updater", "tmpserver-cloudflare-ddns.timer"),
)
TOKEN_RE = re.compile(r"{{([A-Z][A-Z0-9_]*)}}")


def command(args: list[str], timeout: int = 8) -> tuple[int, str]:
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        return result.returncode, result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return 127, ""


def read_cpu() -> tuple[int, int] | None:
    try:
        values = [int(value) for value in Path("/proc/stat").read_text().splitlines()[0].split()[1:]]
        idle = values[3] + (values[4] if len(values) > 4 else 0)
        return sum(values), idle
    except (OSError, ValueError, IndexError):
        return None


def cpu_percent() -> int | None:
    first = read_cpu()
    if not first:
        return None
    time.sleep(0.15)
    second = read_cpu()
    if not second or second[0] <= first[0]:
        return None
    total = second[0] - first[0]
    idle = second[1] - first[1]
    return max(0, min(100, round(100 * (total - idle) / total)))


def memory_stats() -> tuple[int, int, int] | None:
    try:
        data = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, raw = line.split(":", 1)
            data[key] = int(raw.strip().split()[0]) * 1024
        total = data["MemTotal"]
        available = data.get("MemAvailable", data.get("MemFree", 0))
        used = max(0, total - available)
        return used, total, round(100 * used / total) if total else 0
    except (OSError, ValueError, KeyError):
        return None


def service_state(unit: str) -> str:
    code, output = command(["systemctl", "is-active", unit], timeout=5)
    return output if output else ("inactive" if code else "unknown")


def os_label() -> str:
    try:
        values = {}
        for line in Path("/etc/os-release").read_text().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                values[key] = value.strip().strip('"')
        return values.get("PRETTY_NAME", platform.platform())
    except OSError:
        return platform.platform()


def minecraft_status() -> dict:
    code, state = command(["docker", "inspect", "--format", "{{.State.Status}}", "tmpserver-minecraft"])
    if code:
        return {"status": "not running", "version": "unknown", "players": "unavailable", "bedrock": "unavailable"}
    _, version = command(["docker", "inspect", "--format", "{{.Config.Image}}", "tmpserver-minecraft"])
    _, rcon = command(["docker", "exec", "tmpserver-minecraft", "rcon-cli", "list"], timeout=6)
    match = re.search(r"There are\s+(\d+)\s+of a max of\s+(\d+)\s+players online", rcon, re.I)
    players = f"{match.group(1)} / {match.group(2)}" if match else "unavailable"
    tcp_code, tcp = command(["ss", "-lnt", "sport = :19132"])
    udp_code, udp = command(["ss", "-lnu", "sport = :19132"])
    bedrock = "ready" if tcp_code == 0 and udp_code == 0 and ":19132" in tcp and ":19132" in udp else "check listener"
    return {"status": state or "unknown", "version": version.rsplit(":", 1)[-1] if version else "unknown", "players": players, "bedrock": bedrock}


def verified_hdd() -> bool:
    code, output = command(["findmnt", "-rn", "-M", str(HDD_MOUNT), "-o", "SOURCE,FSTYPE"])
    if code or not output:
        return False
    fields = output.split()
    if len(fields) < 2 or fields[1] == "autofs":
        return False
    source = fields[0].split("[", 1)[0]
    code, uuid = command(["blkid", "-s", "UUID", "-o", "value", source], timeout=5)
    return code == 0 and uuid.upper() == EXPECTED_HDD_UUID


def latest_snapshot() -> tuple[str, str]:
    snapshots = sorted(CLOUD_ROOT.glob("minecraft-snapshots/minecraft-*.tar.gz"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not snapshots:
        return "No snapshot found", "not verified"
    snapshot = snapshots[0]
    age = dt.datetime.fromtimestamp(snapshot.stat().st_mtime, dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    checksum = snapshot.with_name(snapshot.name + ".sha256")
    if not checksum.is_file():
        return age, "checksum missing"
    # Run from the snapshot directory so common sha256sum sidecars work as generated.
    try:
        result = subprocess.run(["sha256sum", "-c", checksum.name], cwd=snapshot.parent, capture_output=True, text=True, timeout=20, check=False)
        code = result.returncode
    except (OSError, subprocess.SubprocessError):
        code = 127
    return age, "verified" if code == 0 else "checksum mismatch"


def latest_full_backup(hdd_ok: bool) -> tuple[str, str]:
    if not hdd_ok:
        return "HDD unavailable", "not checked"
    root = CLOUD_ROOT / "tmpserver-full-backups"
    try:
        runs = sorted((path for path in root.iterdir() if path.is_dir() and (path / "COMPLETE").is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return "No completed backup found", "not verified"
    if not runs:
        return "No completed backup found", "not verified"
    latest = runs[0]
    stamp = dt.datetime.fromtimestamp(latest.stat().st_mtime, dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    required = ("server.tar.gz.gpg", "cloud.tar.gz.gpg", "minecraft.tar.gz.gpg", "SHA256SUMS")
    if not all((latest / name).is_file() for name in required):
        return stamp, "archive set incomplete"
    try:
        result = subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=latest, capture_output=True, text=True, timeout=30, check=False)
        return stamp, "verified encrypted archives" if result.returncode == 0 else "archive checksum mismatch"
    except (OSError, subprocess.SubprocessError):
        return stamp, "checksum check unavailable"


def collect_status() -> dict:
    now = dt.datetime.now().astimezone().strftime("%a %d %b %Y, %H:%M %Z")
    alerts: list[str] = []
    cpu = cpu_percent()
    memory = memory_stats()
    disk = shutil.disk_usage("/")
    uptime_seconds = 0
    try:
        uptime_seconds = int(float(Path("/proc/uptime").read_text().split()[0]))
    except (OSError, ValueError, IndexError):
        pass
    uptime = f"{uptime_seconds // 86400}d {(uptime_seconds % 86400) // 3600}h {(uptime_seconds % 3600) // 60}m"
    mc = minecraft_status()
    services = []
    for label, unit in SERVICE_NAMES:
        state = service_state(unit)
        services.append({"name": label, "state": state, "detail": unit})
        if state not in {"active", "activating", "reloading"}:
            alerts.append(f"{label}: {state}.")
    if mc["status"] not in {"running", "healthy"}:
        alerts.append(f"Minecraft server is {mc['status']}.")
    hdd_ok = verified_hdd()
    if not hdd_ok:
        alerts.append("The confirmed external Cloud HDD is not mounted at the expected path.")
    snapshot_time, snapshot_check = latest_snapshot()
    if snapshot_check != "verified":
        alerts.append(f"Minecraft snapshot: {snapshot_check}.")
    full_backup_time, full_backup_check = latest_full_backup(hdd_ok)
    if full_backup_check != "verified encrypted archives":
        alerts.append(f"Encrypted full-server backup: {full_backup_check}.")
    cloud = "unavailable"
    if hdd_ok:
        try:
            usage = shutil.disk_usage(CLOUD_ROOT)
            cloud = f"{usage.free / 1024**3:.1f} GiB free / {usage.total / 1024**3:.1f} GiB"
        except OSError:
            alerts.append("Cloud storage capacity could not be read.")
    if cpu is None:
        cpu_text = "unavailable"
    else:
        cpu_text = f"{cpu}% used"
        if cpu >= 90:
            alerts.append(f"CPU usage is high ({cpu}%).")
    if memory:
        memory_text = f"{memory[2]}% used ({memory[0] / 1024**3:.1f} / {memory[1] / 1024**3:.1f} GiB)"
        if memory[2] >= 90:
            alerts.append(f"Memory usage is high ({memory[2]}%).")
    else:
        memory_text = "unavailable"
    disk_percent = round(100 * disk.used / disk.total) if disk.total else 0
    disk_text = f"{disk_percent}% used ({disk.free / 1024**3:.1f} GiB free)"
    if disk_percent >= 90:
        alerts.append(f"System disk usage is high ({disk_percent}%).")
    status = "ATTENTION REQUIRED" if alerts else "ALL SYSTEMS OPERATIONAL"
    summary = "All monitored services, Minecraft, and the verified external Cloud HDD are reporting normally." if not alerts else f"{len(alerts)} item(s) need attention. See the sections below for service, storage, and backup detail."
    return {
        "generated_at": now,
        "hostname": socket.gethostname(),
        "os": os_label(),
        "architecture": platform.machine(),
        "host_agent": service_state("tmpserver-host-agent.service"),
        "cpu": cpu_text,
        "memory": memory_text,
        "root_disk": disk_text,
        "uptime": uptime,
        "minecraft": mc,
        "hdd": "verified external HDD mounted" if hdd_ok else "not verified / unavailable",
        "cloud": cloud,
        "snapshot_time": snapshot_time,
        "snapshot_check": snapshot_check,
        "full_backup_time": full_backup_time,
        "full_backup_check": full_backup_check,
        "services": services,
        "alerts": alerts,
        "overall_status": status,
        "summary": summary,
    }


def render_report(data: dict, template: str | None = None) -> tuple[str, str]:
    template = template if template is not None else TEMPLATE_PATH.read_text(encoding="utf-8")
    mc = data["minecraft"]
    values = {
        "GENERATED_AT": data["generated_at"], "HOSTNAME": data["hostname"],
        "OVERALL_STATUS": data["overall_status"], "STATUS_SUMMARY": data["summary"],
        "CPU_STATUS": data["cpu"], "MEMORY_STATUS": data["memory"],
        "ROOT_DISK_STATUS": data["root_disk"], "UPTIME": data["uptime"],
        "HOST_OS": data["os"], "HOST_AGENT_STATUS": data["host_agent"],
        "ARCHITECTURE": data["architecture"], "MINECRAFT_STATUS": mc["status"],
        "PAPER_VERSION": mc["version"], "PLAYER_COUNT": mc["players"],
        "JAVA_ENDPOINT": "play.tmpserver.com · TCP 25565", "BEDROCK_PORT_STATUS": mc["bedrock"],
        "HDD_MOUNT_STATUS": data["hdd"], "CLOUD_CAPACITY": data["cloud"],
        "LATEST_BACKUP": data["snapshot_time"], "BACKUP_VERIFICATION": data["snapshot_check"],
        "LATEST_FULL_BACKUP": data["full_backup_time"], "FULL_BACKUP_VERIFICATION": data["full_backup_check"],
    }
    if data["alerts"]:
        values.update({"STATUS_BADGE_BG": "#fff7ed", "STATUS_BADGE_BORDER": "#f3c48b", "STATUS_BADGE_TEXT": "#9a4f0b"})
    else:
        values.update({"STATUS_BADGE_BG": "#eaf7f0", "STATUS_BADGE_BORDER": "#a9d8bd", "STATUS_BADGE_TEXT": "#176b43"})
    row_markup = []
    for service in data["services"]:
        state = str(service["state"])
        tone = "#18794e" if state == "active" else "#b45309"
        row_markup.append("<tr>" +
            f'<td style="padding:10px 4px;border-bottom:1px solid #edf1f5;color:#26384b;font-size:12px;">{html.escape(str(service["name"]))}</td>' +
            f'<td style="padding:10px 4px;border-bottom:1px solid #edf1f5;color:{tone};font-size:12px;font-weight:700;">{html.escape(state)}</td>' +
            f'<td style="padding:10px 4px;border-bottom:1px solid #edf1f5;color:#68798d;font-size:11px;word-break:break-word;">{html.escape(str(service["detail"]))}</td></tr>')
    values["SERVICE_ROWS_HTML"] = "".join(row_markup) or '<tr><td colspan="3">No service data available.</td></tr>'
    values["ALERTS_HTML"] = "".join(f'<div style="padding:5px 0;">• {html.escape(str(alert))}</div>' for alert in data["alerts"]) or '<div style="color:#18794e;font-weight:700;">No active alerts.</div>'
    unknown = sorted(set(TOKEN_RE.findall(template)) - set(values))
    if unknown:
        raise ValueError("Unknown pulse template token(s): " + ", ".join(unknown))
    rendered = TOKEN_RE.sub(lambda match: values[match.group(1)] if match.group(1).endswith("_HTML") else html.escape(str(values[match.group(1)])), template)
    unresolved = TOKEN_RE.findall(rendered)
    if unresolved:
        raise ValueError("Unresolved pulse template token(s): " + ", ".join(sorted(set(unresolved))))
    text = "\n".join([
        "TMP SERVER STATUS PULSE", f"Generated: {data['generated_at']} · {data['hostname']}",
        data["overall_status"], data["summary"], "", f"CPU: {data['cpu']}", f"Memory: {data['memory']}",
        f"System disk: {data['root_disk']}", f"Uptime: {data['uptime']}",
        f"Minecraft: {mc['status']} · Paper {mc['version']} · Players {mc['players']}",
        f"Bedrock TCP/UDP 19132: {mc['bedrock']}", f"External HDD: {data['hdd']}",
        f"Cloud capacity: {data['cloud']}", f"Latest Minecraft snapshot: {data['snapshot_time']} ({data['snapshot_check']})",
        f"Latest encrypted full-server backup: {data['full_backup_time']} ({data['full_backup_check']})",
        "", "Services:", *[f"- {item['name']}: {item['state']} ({item['detail']})" for item in data["services"]],
        "", "Alerts:", *([f"- {item}" for item in data["alerts"]] or ["- None"]),
        "", "Automated private TMP Server report. Raw logs and credentials are not included.",
    ])
    return rendered, text


def send_report(html_body: str, text_body: str, now: dt.datetime | None = None) -> int:
    host = os.environ.get("SMTP_HOST", "").strip()
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "")
    port = int(os.environ.get("SMTP_PORT", "465" if os.environ.get("SMTP_SECURITY", "").lower() == "ssl" else "587"))
    security = os.environ.get("SMTP_SECURITY", "ssl" if port == 465 else "starttls").lower()
    recipients_raw = next((os.environ.get(key, "").strip() for key in ("SMTP_TO", "SMTP_RECIPIENTS", "TMP_DIGEST_TO") if os.environ.get(key, "").strip()), "")
    recipients = [item.strip() for item in re.split(r"[,;\s]+", recipients_raw) if item.strip()]
    sender = os.environ.get("SMTP_FROM", user).strip()
    if not host or not user or not password or not recipients or not sender:
        raise RuntimeError("SMTP configuration is incomplete; set SMTP_HOST, SMTP_USER, SMTP_PASSWORD, SMTP_FROM (optional), and SMTP_TO (or SMTP_RECIPIENTS).")
    if security not in {"ssl", "starttls"}:
        raise RuntimeError("SMTP_SECURITY must be either ssl or starttls.")
    message = email.message.EmailMessage()
    stamp = (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%d %H:%M UTC")
    message["Subject"] = f"TMP Server pulse · {stamp}"
    message["From"] = sender
    message["To"] = ", ".join(recipients)
    message.set_content(text_body)
    message.add_alternative(html_body, subtype="html")
    context = ssl.create_default_context()
    if security == "ssl":
        with smtplib.SMTP_SSL(host, port, timeout=30, context=context) as smtp:
            smtp.login(user, password)
            smtp.send_message(message, to_addrs=recipients)
    else:
        with smtplib.SMTP(host, port, timeout=30) as smtp:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
            smtp.login(user, password)
            smtp.send_message(message, to_addrs=recipients)
    return len(recipients)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    check_only = argv == ["--check"]
    if argv and not check_only:
        print("Usage: tmpserver-hourly-digest [--check]", file=sys.stderr)
        return 2
    try:
        data = collect_status()
        html_body, text_body = render_report(data)
        if check_only:
            print(f"Pulse rendered: {data['overall_status']}; {len(data['services'])} services; {len(data['alerts'])} alert(s). No email sent.")
            return 0
        count = send_report(html_body, text_body)
        print(f"Hourly status pulse sent to {count} configured recipient(s).")
        return 0
    except (OSError, ValueError, RuntimeError, smtplib.SMTPException) as error:
        print(f"TMP hourly pulse failed: {type(error).__name__}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
