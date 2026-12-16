"""Read and render a host-generated status snapshot."""

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from dashboard.sample_data import OVERVIEW


GIB = 1024**3
STALE_AFTER = timedelta(minutes=3)


def number(metrics, key, *, minimum=0, maximum=10**16):
    value = metrics.get(key)
    if type(value) in (int, float) and minimum <= value <= maximum:
        return value
    return None


def format_uptime(seconds):
    if seconds is None:
        return None
    days, remainder = divmod(int(seconds), 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes = remainder // 60
    return f"{days}d {hours}h" if days else f"{hours}h {minutes}m"


def display_metrics(metrics):
    load = number(metrics, "cpu_load_1m")
    total = number(metrics, "memory_total_bytes", minimum=1)
    used = number(metrics, "memory_used_bytes", maximum=total or 0)
    temp = number(metrics, "cpu_temperature_c", minimum=-50, maximum=200)
    battery = number(metrics, "battery_percent", maximum=100)
    uptime = number(metrics, "uptime_seconds")
    disk = number(metrics, "disk_free_bytes")
    rows = (
        ("CPU load", f"{load:.2f}" if load is not None else None, "1-minute average"),
        (
            "Memory",
            f"{used / GIB:.1f} / {total / GIB:.1f} GiB" if total and used is not None else None,
            "Used / total",
        ),
        ("CPU temperature", f"{temp:.1f} °C" if temp is not None else None, "Hottest CPU sensor"),
        ("Battery", f"{battery:.0f}%" if battery is not None else None, "Charge level"),
        ("Uptime", format_uptime(uptime), "Since last boot"),
        ("Disk free", f"{disk / GIB:.1f} GiB" if disk is not None else None, "System filesystem"),
    )
    return [
        {"label": label, "value": value if value is not None else "Unavailable", "detail": detail}
        for label, value, detail in rows
    ]


def display_containers(containers):
    if not isinstance(containers, list):
        return None
    return [
        {
            "name": item["name"],
            "cpu": item.get("cpu") or "Unavailable",
            "memory_used": item.get("memory_used") or "Unavailable",
            "memory_limit": item.get("memory_limit") or "Unavailable",
        }
        for item in containers
        if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"]
    ]


INVENTORY_STATES = {
    "active": ("Active", "good"),
    "inactive": ("Inactive", "warn"),
    "failed": ("Failed", "warn"),
    "activating": ("Activating", "info"),
    "deactivating": ("Deactivating", "info"),
    "reloading": ("Reloading", "info"),
    "mounted": ("Mounted", "good"),
    "on_demand": ("Ready on demand", "good"),
    "running": ("Running", "good"),
    "healthy": ("Healthy", "good"),
    "unhealthy": ("Unhealthy", "warn"),
    "missing": ("Not found", "warn"),
    "exited": ("Stopped", "warn"),
    "dead": ("Dead", "warn"),
    "paused": ("Paused", "warn"),
    "restarting": ("Restarting", "warn"),
    "created": ("Created", "info"),
    "starting": ("Starting", "info"),
    "mixed": ("Mixed", "warn"),
}


def app_link(item):
    """Allow plain HTTP(S) navigation to a host-configured destination."""
    url = item.get("app_url")
    access = item.get("app_access")
    if not isinstance(url, str) or not isinstance(access, str) or not access:
        return {}
    if any(character.isspace() or ord(character) < 32 for character in url) or "\\" in url:
        return {}
    try:
        parts = urlsplit(url)
        if parts.scheme in {"http", "https"} and parts.hostname and parts.username is None:
            return {"app_url": url, "app_access": access}
    except ValueError:
        pass
    return {}


def display_inventory(inventory):
    """Render the optional host inventory from a version 1 snapshot."""
    if not isinstance(inventory, list):
        return None

    fields = ("name", "purpose", "location", "runbook")
    rows = []
    for item in inventory:
        if not isinstance(item, dict) or not all(
            isinstance(item.get(key), str) and item[key] for key in fields
        ):
            continue
        row = {key: item[key] for key in fields}
        if isinstance(item.get("detail"), str):
            row["detail"] = item["detail"]
        raw = item.get("state")
        state, tone = INVENTORY_STATES.get(
            raw if isinstance(raw, str) else "", ("Unknown", "info"),
        )
        rows.append({**row, "state": state, "tone": tone, **app_link(item)})
    return rows


def inventory_context(raw_inventory):
    """Build the overview and detail views from the same observations."""
    rows = display_inventory(raw_inventory)
    if rows is None:
        return {"service_inventory": None, "service_summary": None, "applications": ()}
    attention = [row for row in rows if row["tone"] == "warn"]
    operational = sum(row["tone"] == "good" for row in rows)
    return {
        "service_inventory": rows,
        "applications": [row for row in rows if "app_url" in row],
        "service_summary": {
            "total": len(rows),
            "operational": operational,
            "attention": len(attention),
            "unconfirmed": len(rows) - operational - len(attention),
            "alerts": attention[:5],
        },
    }


def overview_context(snapshot_path):
    """Use samples for demo mode and show unavailability for a failed snapshot."""
    if snapshot_path is None:
        return {**OVERVIEW, "source_label": "Sample data",
                **inventory_context(OVERVIEW["service_inventory"])}
    try:
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8-sig"))
        if not isinstance(snapshot, dict) or type(snapshot.get("schema_version")) is not int:
            raise ValueError("Invalid snapshot")
        if snapshot["schema_version"] != 1:
            raise ValueError("Unsupported snapshot version")
        collected = datetime.fromisoformat(snapshot["collected_at"])
        if collected.utcoffset() is None:
            raise ValueError("Snapshot timestamp has no timezone")
        metrics = snapshot["metrics"]
        services = snapshot["services"]
        if not isinstance(metrics, dict) or not isinstance(services, dict):
            raise ValueError("Invalid snapshot sections")
    except (OSError, UnicodeError, KeyError, TypeError, ValueError):
        return {
            "source_label": "Snapshot unavailable",
            "source_message": "No valid device snapshot is available.",
            "metrics": (),
            **inventory_context(None),
        }
    collected = collected.astimezone(timezone.utc)
    stale = datetime.now(timezone.utc) - collected > STALE_AFTER
    return {
        "source_label": "Stale snapshot" if stale else "Device snapshot",
        "snapshot_stale": stale,
        "collected_at": collected,
        "metrics": display_metrics(metrics),
        "containers": display_containers(snapshot.get("containers")),
        **inventory_context(snapshot.get("service_inventory")),
    }
