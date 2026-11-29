#!/usr/bin/env python3
"""Update only the existing DNS-only A record for play.tmpserver.com."""
from __future__ import annotations

import ipaddress
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API_BASE = "https://api.cloudflare.com/client/v4"
ZONE_NAME = "tmpserver.com"
RECORD_NAME = "play.tmpserver.com"


def external_ipv4() -> str:
    request = Request(
        "https://api.ipify.org",
        headers={"User-Agent": "TMP-Cloudflare-DDNS/1.0"},
    )
    with urlopen(request, timeout=12) as response:
        value = response.read(128).decode("ascii").strip()
    address = ipaddress.ip_address(value)
    if address.version != 4 or address.is_private or address.is_loopback:
        raise RuntimeError("External address check did not return a public IPv4.")
    return str(address)


def cloudflare_request(method: str, path: str, token: str, payload: dict | None = None) -> dict:
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "TMP-Cloudflare-DDNS/1.0",
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(f"{API_BASE}{path}", data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise RuntimeError(f"Cloudflare API returned HTTP {exc.code}.") from None
    except URLError as exc:
        raise RuntimeError("Could not reach the Cloudflare API.") from None
    except (TimeoutError, json.JSONDecodeError, UnicodeDecodeError):
        raise RuntimeError("Cloudflare API response was unavailable or invalid.") from None

    if not result.get("success"):
        errors = result.get("errors") or []
        codes = ",".join(str(item.get("code", "unknown")) for item in errors[:3])
        suffix = f" (error code(s): {codes})" if codes else ""
        raise RuntimeError(f"Cloudflare API rejected the request{suffix}.")
    return result


def _one_exact(items: list[dict], name: str, label: str) -> dict:
    matches = [item for item in items if item.get("name") == name]
    if len(matches) != 1:
        raise RuntimeError(f"Expected exactly one {label} named {name}; found {len(matches)}.")
    return matches[0]


def update_record(token: str, address: str) -> str:
    zone_query = urlencode({"name": ZONE_NAME, "status": "active", "per_page": 50})
    zones = cloudflare_request("GET", f"/zones?{zone_query}", token).get("result", [])
    zone = _one_exact(zones, ZONE_NAME, "active zone")
    zone_id = zone.get("id")
    if not isinstance(zone_id, str) or not zone_id:
        raise RuntimeError("Cloudflare returned no zone ID for tmpserver.com.")

    record_query = urlencode({"type": "A", "name": RECORD_NAME, "per_page": 100})
    records = cloudflare_request(
        "GET", f"/zones/{zone_id}/dns_records?{record_query}", token
    ).get("result", [])
    record = _one_exact(records, RECORD_NAME, "A record")
    if record.get("type") != "A":
        raise RuntimeError("The matching Cloudflare record is not an A record.")
    if record.get("proxied") is not False:
        raise RuntimeError(
            "The play A record is not DNS-only; refusing to alter a potentially proxied record."
        )
    record_id = record.get("id")
    if not isinstance(record_id, str) or not record_id:
        raise RuntimeError("Cloudflare returned no record ID for play.tmpserver.com.")
    if record.get("content") == address:
        return "unchanged"

    updated = cloudflare_request(
        "PATCH",
        f"/zones/{zone_id}/dns_records/{record_id}",
        token,
        {"content": address},
    ).get("result", {})
    if updated.get("content") != address:
        raise RuntimeError("Cloudflare did not confirm the requested A-record address.")
    return "updated"


def main() -> int:
    token = os.environ.get("CF_API_TOKEN", "").strip()
    if not token:
        raise RuntimeError("CF_API_TOKEN is missing from the private service environment.")
    address = external_ipv4()
    outcome = update_record(token, address)
    print(f"play.tmpserver.com A record {outcome}; public IPv4 checked.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"tmpserver-cloudflare-ddns: {exc}", file=sys.stderr)
        raise SystemExit(1)
