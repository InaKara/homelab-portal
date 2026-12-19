"""Read and render a host-generated status snapshot."""

import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from dashboard.sample_data import OVERVIEW


GIB = 1024**3
STALE_AFTER = timedelta(minutes=3)
POWER_SOURCE_LABELS = {"charging": "Charging", "battery": "On battery", "adapter": "On adapter"}
NOTIFICATION_CHANNELS = {"Pushover", "Pushover Emergency", "Email"}


def power_source_label(source):
    return POWER_SOURCE_LABELS.get(source) if isinstance(source, str) else None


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
    battery_temp = number(metrics, "battery_temperature_c", minimum=-50, maximum=150)
    battery_power = number(metrics, "battery_power_w", minimum=-100, maximum=100)
    power_detail = "Net battery power"
    if battery_power:
        power_detail = "Into battery · Charging" if battery_power > 0 else "From battery · Discharging"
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
        ("Battery", f"{battery:.0f}%" if battery is not None else None,
         power_source_label(metrics.get("battery_power_source")) or "Charge level"),
        ("Battery temperature", f"{battery_temp:.1f} °C" if battery_temp is not None else None, "Battery sensor"),
        ("Battery power", f"{abs(battery_power):.2f} W" if battery_power is not None else None, power_detail),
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
        group = item.get("group")
        row["group"] = group if isinstance(group, str) and 0 < len(group) <= 60 else "Other services"
        for flag in ("vault_configured", "ledvance_configured"):
            if type(item.get(flag)) is bool:
                row[flag] = item[flag]
        tunnel = item.get("admin_tunnel")
        if isinstance(tunnel, dict):
            url, command = tunnel.get("url"), tunnel.get("command")
            if (isinstance(url, str) and re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{3,4}/[a-zA-Z0-9_/-]*", url)
                    and isinstance(command, str) and len(command) <= 180
                    and re.fullmatch(r"\.\\[A-Za-z0-9_\\-]+\.ps1(?: [A-Za-z0-9_-]+)+", command)):
                row["admin_tunnel"] = {"url": url, "command": command}
        if isinstance(item.get("detail"), str):
            row["detail"] = item["detail"]
        channels = item.get("notification_channels")
        if isinstance(channels, list):
            row["notification_channels"] = [
                channel for channel in channels if isinstance(channel, str) and channel in NOTIFICATION_CHANNELS
            ]
        revision = item.get("revision")
        if isinstance(revision, str) and re.fullmatch(r"[a-f0-9]{40}", revision):
            row["revision"] = revision[:7]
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


EVENT_LABELS = {
    "boot": "Latest device boot",
    "deployment": "Latest successful portal deployment",
    "update_failed": "Latest recorded portal update failure",
}


JOB_LABELS = {"portal_updater": "Portal update check", "heartbeat": "Heartbeat", "qnap_backup": "QNAP backup"}
JOB_RESULTS = {
    "success": "Succeeded", "failed": "Failed",
    "timeout": "Timed out", "dependency": "Dependency failed",
}


def event_time(raw):
    try:
        at = datetime.fromisoformat(raw)
        return at if at.utcoffset() is not None else None
    except (TypeError, ValueError):
        return None


def job_outcome(raw):
    if not isinstance(raw, dict):
        return None
    result = raw.get("result")
    if not isinstance(result, str) or result not in JOB_RESULTS:
        return None
    at = event_time(raw.get("at"))
    return {"at": at, "result": JOB_RESULTS[result], "succeeded": result == "success"} if at else None


def job_history(raw):
    if not isinstance(raw, list):
        return None
    jobs = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        key = item.get("job")
        if not isinstance(key, str) or key not in JOB_LABELS:
            continue
        job = {"name": JOB_LABELS[key], "key": key}
        for field in ("attempt", "success", "failure"):
            outcome = job_outcome(item.get(field))
            if outcome:
                job[field] = outcome
        history = item.get("history")
        job["history"] = [
            outcome for row in history if (outcome := job_outcome(row))
        ] if isinstance(history, list) else []
        jobs.append(job)
    return jobs


def event_context(raw):
    """Render a fixed set of event types from the host snapshot."""
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        return {"events": (), "update_history_available": False}
    events = []
    for item in raw["items"]:
        if not isinstance(item, dict):
            continue
        kind = item.get("kind")
        if not isinstance(kind, str) or kind not in EVENT_LABELS:
            continue
        try:
            at = datetime.fromisoformat(item["at"])
            if at.utcoffset() is None:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        revision = item.get("revision")
        events.append({
            "label": EVENT_LABELS[kind],
            "kind": kind,
            "at": at,
            "revision": revision[:7] if kind == "deployment" and isinstance(revision, str)
            and re.fullmatch(r"[a-f0-9]{40}", revision) else "",
        })
    events.sort(key=lambda event: event["at"], reverse=True)
    return {
        "events": events,
        "update_history_available": raw.get("update_history_available") is True,
        "update_failure_recorded": any(event["kind"] == "update_failed" for event in events),
        "job_history": job_history(raw.get("jobs")),
        "next_check": event_time(raw.get("next_check")),
    }


def automation_context(snapshot, services, stale, jobs, inventory):
    protection = snapshot.get("battery_protection")
    if not isinstance(protection, dict):
        protection = {}
    monitor = services.get("battery_monitor")
    timer = services.get("qnap_backup")
    sync = services.get("syncthing")
    by_name = {row["name"]: row for row in inventory or ()}

    def scope(service, key, enabled, disabled):
        value = by_name.get(service, {}).get(key)
        if stale or value is None:
            return "Unknown"
        return enabled if value else disabled

    def configuration(key):
        value = protection.get(key)
        if stale or type(value) is not bool:
            return "Unknown"
        return "Armed" if value else "Disarmed"

    return {
        "monitor": {"active": "Monitoring", "inactive": "Stopped", "failed": "Failed"}.get(
            monitor, "Unknown") if not stale and isinstance(monitor, str) else "Unknown",
        "thermal": configuration("thermal_configured"),
        "low_charge": configuration("low_charge_configured"),
        "ledvance": scope("Battery monitor", "ledvance_configured", "Configured", "Not configured"),
        "vault": scope("QNAP backup", "vault_configured", "Included", "Outside required scope"),
        "syncthing": {"active": "Running", "inactive": "Stopped", "failed": "Failed"}.get(
            sync, "Unknown") if not stale and isinstance(sync, str) else "Unknown",
        "has_sync": "syncthing" in services,
        "sync_access": "admin_tunnel" in by_name.get("Syncthing", {}),
        "backup_timer": {"active": "Scheduled", "inactive": "Stopped", "failed": "Failed"}.get(
            timer, "Unknown") if not stale and isinstance(timer, str) else "Unknown",
        "backup": next((job for job in jobs or () if job["key"] == "qnap_backup"), {}),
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
    ssh_command = snapshot.get("ssh_command")
    if not isinstance(ssh_command, str) or len(ssh_command) > 180 or not ssh_command.isprintable():
        ssh_command = ""
    tunnel_command = snapshot.get("home_assistant_tunnel_command")
    if not isinstance(tunnel_command, str) or len(tunnel_command) > 512 or not tunnel_command.isprintable():
        tunnel_command = ""
    events = event_context(snapshot.get("events"))
    inventory = inventory_context(snapshot.get("service_inventory"))
    return {
        "ssh_command": ssh_command,
        "home_assistant_tunnel_command": tunnel_command,
        "source_label": "Stale snapshot" if stale else "Device snapshot",
        "snapshot_stale": stale,
        "collected_at": collected,
        "metrics": display_metrics(metrics),
        "containers": display_containers(snapshot.get("containers")),
        **inventory,
        **events,
        "automation": automation_context(snapshot, services, stale, events.get("job_history"), inventory["service_inventory"]),
    }
