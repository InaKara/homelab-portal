"""Read a bounded time window from the host collector."""
import json
import socket
from datetime import datetime, timezone
from urllib.parse import urlencode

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
def logs(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    window = request.GET.get("window", "24")
    if window not in WINDOWS:
        window = "24"
    options = {"operation": "logs", "window": window}
    for field in ("source", "severity", "category", "q"):
        options[field] = request.GET.get(field, "").strip()[:60]
    if request.GET.get("start") or request.GET.get("end"):
        try:
            start = int(request.GET["start"])
            end = int(request.GET["end"])
            if not 0 < start < end <= int(datetime.now(timezone.utc).timestamp()) or end - start > 366 * 86400:
                raise ValueError
            options.update(start=start, end=end)
        except (KeyError, ValueError):
            return render(request, "dashboard/logs.html", {"invalid": True}, status=400)
    context = {"page": "events", "filters": options, "windows": WINDOWS,
               "levels": ["critical", "error", "warning"]}
    if "start" in options:
        context["interval"] = [datetime.fromtimestamp(options[key], timezone.utc) for key in ("start","end")]
    try:
        data = read_history(json.dumps(options))
        context.update(sources=data["sources"], categories=data["categories"])
        items = []
        for last, source, level, category, count, first in data["items"]:
            focus = urlencode({"start": last - 900, "end": last + 900, "source": source})
            items.append({"first": datetime.fromtimestamp(first, timezone.utc),
                          "last": datetime.fromtimestamp(last, timezone.utc), "source": source,
                          "level": level, "category": category, "count": count, "focus": focus})
        context["items"] = items
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        context["unavailable"] = True
    return render(request, "dashboard/logs.html", context)


@never_cache
@login_required
@require_GET
def history(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    window = request.GET.get("window", "1")
    windows = {"10m": "10m", **WINDOWS}
    if window not in windows:
        window = "1"
    context = {"page": "history", "window": window, "windows": windows}
    options = {"window": "1" if window == "10m" else window}
    if window == "10m":
        now = int(datetime.now(timezone.utc).timestamp())
        options.update(start=now - 600, end=now)
    for key in ("container", "metric"):
        if request.GET.get(key):
            options[key] = request.GET[key][:96]
    try:
        if "start" in request.GET or "end" in request.GET:
            start, end = int(request.GET["start"]), int(request.GET["end"])
            end = min(int(datetime.now(timezone.utc).timestamp()), end)
            if not 0 < start < end or end - start > 366 * 86400:
                raise ValueError
            options.update(start=start, end=end)
            context["window"] = ""
    except (KeyError, ValueError):
        return render(request, "dashboard/history.html", {**context, "invalid": True}, status=400)
    try:
        data = read_history(json.dumps(options, ensure_ascii=True) if len(options) > 1 else window)
        context["series"] = data
        context["log_source"] = request.GET.get("source", "")[:60]
        if data.get("storage"):
            at, total, raw, summaries, diagnostics = data["storage"]
            context["storage"] = {"at": datetime.fromtimestamp(at, timezone.utc),
                                  "total": total, "raw": raw, "summaries": summaries,
                                  "diagnostics": diagnostics}
        if data["rows"]:
            last = datetime.fromtimestamp(data["rows"][-1][0], timezone.utc)
            context["last"] = last
            context["stale"] = data.get("end", datetime.now(timezone.utc).timestamp()) - last.timestamp() > data["step"] + 120
        context["events"] = [(datetime.fromtimestamp(ts, timezone.utc), origin, event)
                             for ts, origin, event in data["events"]]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        context["unavailable"] = True
    return render(request, "dashboard/history.html", context)
