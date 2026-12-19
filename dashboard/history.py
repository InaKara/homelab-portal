"""Read a bounded time window from the host collector."""
import json
import socket
from datetime import datetime, timezone

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

WINDOWS = {"1": "1h", "6": "6h", "24": "24h", "168": "7d", "720": "30d", "2160": "90d", "8760": "1y"}


def read_history(window):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(6)
        connection.connect("/status/history.sock")
        connection.sendall((window + "\n").encode("ascii"))
        with connection.makefile("rb") as stream:
            return json.loads(stream.readline(1024 * 1024))


@never_cache
@login_required
@require_GET
def history(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    window = request.GET.get("window", "1")
    if window not in WINDOWS:
        window = "1"
    context = {"page": "history", "window": window, "windows": WINDOWS}
    try:
        data = read_history(window)
        context["series"] = data
        if data["rows"]:
            last = datetime.fromtimestamp(data["rows"][-1][0], timezone.utc)
            context["last"] = last
            context["stale"] = (datetime.now(timezone.utc) - last).total_seconds() > data["step"] + 120
        context["events"] = [(datetime.fromtimestamp(ts, timezone.utc), origin, event)
                             for ts, origin, event in data["events"]]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        context["unavailable"] = True
    return render(request, "dashboard/history.html", context)
