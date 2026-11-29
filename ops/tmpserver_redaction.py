"""Viewer-facing redaction for Minecraft settings and logs."""
from __future__ import annotations

import re
from typing import Iterable, Mapping, Any

_USERNAME = re.compile(r"^[A-Za-z0-9_.]{3,16}$")
_LOG_PLAYER_PATTERNS = (
    re.compile(r"\b[A-Za-z0-9_.]{3,16}(?=\s+(?:joined|left)\s+the game\b)", re.IGNORECASE),
    re.compile(r"\b[A-Za-z0-9_.]{3,16}(?=\s+issued server command:)", re.IGNORECASE),
    re.compile(r"\b[A-Za-z0-9_.]{3,16}(?=\[[^\]\r\n]{1,96}\]\s+logged in with entity id\b)", re.IGNORECASE),
    re.compile(r"(?<=UUID of player )\b[A-Za-z0-9_.]{3,16}\b", re.IGNORECASE),
    re.compile(r"(?<=Saving player data for )\b[A-Za-z0-9_.]{3,16}\b", re.IGNORECASE),
)


def redact_minecraft_settings(settings: Mapping[str, Any]) -> dict[str, Any]:
    """Copy settings while removing player identity lists for Viewer responses."""
    redacted = dict(settings)
    redacted["whitelistedPlayers"] = []
    redacted["ops"] = []
    redacted["playerNamesRedacted"] = True
    return redacted


def redact_minecraft_logs(lines: Iterable[str], known_usernames: Iterable[str] = ()) -> list[str]:
    """Redact known names and common player-event identities from Minecraft logs."""
    names = sorted(
        {name for name in known_usernames if isinstance(name, str) and _USERNAME.fullmatch(name)},
        key=len,
        reverse=True,
    )
    output: list[str] = []
    for raw_line in lines:
        line = str(raw_line)
        for name in names:
            line = re.sub(
                rf"(?<![A-Za-z0-9_.]){re.escape(name)}(?![A-Za-z0-9_.])",
                "[player]",
                line,
                flags=re.IGNORECASE,
            )
        line = re.sub(r"<[A-Za-z0-9_.]{3,16}>", "<[player]>", line)
        for pattern in _LOG_PLAYER_PATTERNS:
            line = pattern.sub("[player]", line)
        output.append(line)
    return output
