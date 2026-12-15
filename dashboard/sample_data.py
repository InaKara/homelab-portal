"""Fictional readings for the local preview."""

OVERVIEW = {
    "metrics": (
        {"label": "CPU load", "value": "0.24", "detail": "1-minute average"},
        {"label": "Memory", "value": "2.1 / 8 GB", "detail": "Used / total"},
        {"label": "CPU temperature", "value": "41 °C", "detail": "Current reading"},
        {"label": "Battery", "value": "68%", "detail": "AC power connected"},
        {"label": "Uptime", "value": "2d 14h", "detail": "Since last boot"},
        {"label": "Disk free", "value": "43 GB", "detail": "Local storage"},
    ),
    "containers": (
        {"name": "sample-web", "cpu": "0.12%", "memory_used": "26 MiB", "memory_limit": "256 MiB"},
    ),
    "services": (
        {"name": "Web proxy", "kind": "Container", "state": "Running", "tone": "good"},
        {"name": "Secure shell", "kind": "System service", "state": "Running", "tone": "good"},
        {"name": "Heartbeat", "kind": "Scheduled job", "state": "Scheduled", "tone": "info"},
        {"name": "Network storage", "kind": "External dependency", "state": "Unavailable", "tone": "warn"},
    ),
}
