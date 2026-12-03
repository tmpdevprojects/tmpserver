"""Read the host's TMP x Triumphant OS release label from local release metadata."""

import re
import shlex

PRODUCT_LABEL = "TMP x Triumphant OS"
VERSION_UNAVAILABLE_LABEL = f"{PRODUCT_LABEL} · version unavailable"
_VERSION_RE = re.compile(r"(?<![\w.])v?(\d+(?:\.\d+){1,3})(?![\w.])", re.IGNORECASE)


def _extract_version(value):
    match = _VERSION_RE.search(value)
    return match.group(1) if match else None


def _read_os_release(path):
    metadata = {}
    try:
        with open(path, "r", encoding="utf-8") as release_file:
            lines = release_file.readlines()
    except (OSError, UnicodeError):
        return metadata

    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw_value = line.split("=", 1)
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            continue
        try:
            values = shlex.split(raw_value, posix=True)
        except ValueError:
            continue
        if len(values) == 1:
            metadata[key] = values[0]
    return metadata


def get_tmp_os_label(os_release_paths=None, release_marker_paths=None):
    """Return a TMP-branded label from release metadata, or an explicit fallback.

    The custom marker is intended for TMP OS installers/updaters that maintain a
    version independently of the underlying Debian/Ubuntu release. Otherwise,
    a standard os-release file is used only when it identifies the TMP OS.
    Paths are injectable to keep the detector independently testable.
    """
    if release_marker_paths is None:
        release_marker_paths = ("/etc/tmpxtriumphant-release",)
    if os_release_paths is None:
        os_release_paths = ("/etc/os-release", "/usr/lib/os-release")

    for path in release_marker_paths:
        try:
            with open(path, "r", encoding="utf-8") as marker_file:
                version = _extract_version(marker_file.read())
        except (OSError, UnicodeError):
            continue
        if version:
            return f"{PRODUCT_LABEL} v{version}"

    for path in os_release_paths:
        metadata = _read_os_release(path)
        identity = " ".join(metadata.values()).casefold()
        identifies_tmp_os = (
            "tmp x triumphant os" in identity
            or "tmpxtriumphant" in identity
            or "tmp-x-triumphant" in identity
        )
        if not identifies_tmp_os:
            continue

        for key in ("VERSION_ID", "VERSION", "PRETTY_NAME", "NAME"):
            version = _extract_version(metadata.get(key, ""))
            if version:
                return f"{PRODUCT_LABEL} v{version}"

    return VERSION_UNAVAILABLE_LABEL
