"""Small, read-only helpers for host power telemetry."""
from __future__ import annotations

from pathlib import Path


UNAVAILABLE = {"available": False, "percent": None, "status": "unavailable"}
VALID_STATUSES = {"Charging", "Discharging", "Not charging", "Full", "Unknown"}


def _read_int(path: Path) -> int | None:
    try:
        value = int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    return value if value >= 0 else None


def battery_state(root: str | Path = "/sys/class/power_supply") -> dict:
    """Return aggregate battery percentage/status, or explicit unavailable state.

    Linux exposes battery devices under /sys/class/power_supply. If more than one
    battery is present, use energy readings when all devices expose them; otherwise
    average the kernel-reported capacities.
    """
    try:
        devices = sorted(Path(root).iterdir(), key=lambda path: path.name)
    except OSError:
        return dict(UNAVAILABLE)

    batteries: list[tuple[int, str, int | None, int | None]] = []
    for device in devices:
        try:
            supply_type = (device / "type").read_text(encoding="utf-8").strip().casefold()
        except OSError:
            continue
        if supply_type != "battery":
            continue
        capacity = _read_int(device / "capacity")
        if capacity is None or capacity > 100:
            continue
        try:
            raw_status = (device / "status").read_text(encoding="utf-8").strip()
        except OSError:
            raw_status = "Unknown"
        status = raw_status if raw_status in VALID_STATUSES else "Unknown"
        batteries.append((capacity, status, _read_int(device / "energy_now"), _read_int(device / "energy_full")))

    if not batteries:
        return dict(UNAVAILABLE)

    if all(now is not None and full is not None and full > 0 for _, _, now, full in batteries):
        total_now = sum(now for _, _, now, _ in batteries if now is not None)
        total_full = sum(full for _, _, _, full in batteries if full is not None)
        percent = round(100 * total_now / total_full) if total_full else round(sum(item[0] for item in batteries) / len(batteries))
    else:
        percent = round(sum(item[0] for item in batteries) / len(batteries))
    percent = max(0, min(100, percent))

    statuses = {item[1] for item in batteries}
    if "Discharging" in statuses:
        status = "Discharging"
    elif "Charging" in statuses:
        status = "Charging"
    elif statuses == {"Full"}:
        status = "Full"
    elif "Not charging" in statuses:
        status = "Not charging"
    else:
        status = "Unknown"
    return {"available": True, "percent": percent, "status": status}
