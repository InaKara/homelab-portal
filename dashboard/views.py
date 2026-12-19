"""Render the signed-in, read-only overview."""

from datetime import datetime, timedelta, timezone

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from dashboard.status_snapshot import JOB_LABELS, overview_context
from dashboard.project import doc_link, load_report


def snapshot_context():
    path = settings.BASE_DIR / settings.STATUS_SNAPSHOT_FILE if settings.STATUS_SNAPSHOT_FILE else None
    return overview_context(path)


@login_required
def overview(request):
    """Show device readings and service states."""
    return render(request, "dashboard/overview.html", {**snapshot_context(), "page": "overview"})


@login_required
def services(request):
    """Show the inventory and the last observed local state."""
    context = snapshot_context()
    notifications_only = request.GET.get("notifications") == "1"
    inventory = context.get("service_inventory")
    if notifications_only and inventory is not None:
        context["service_inventory"] = [row for row in inventory if row.get("notification_channels")]
    grouped = {}
    report = load_report() if request.user.is_superuser else None
    for row in context.get("service_inventory") or ():
        if report:
            row["guide"] = doc_link(row["runbook"], "", report["documents"])
        grouped.setdefault(row["group"], []).append(row)
    return render(request, "dashboard/services.html", {
        **context, "page": "services", "notifications_only": notifications_only,
        "service_groups": grouped.items(),
    })


@login_required
def apps(request):
    """Open configured applications from the signed-in portal."""
    context = snapshot_context()
    if request.user.is_superuser:
        tunnels = [row for row in context.get("service_inventory") or ()
                   if "admin_tunnel" in row and "app_url" not in row]
        context["applications"] = [*context["applications"], *tunnels]
    return render(request, "dashboard/apps.html", {**context, "page": "apps"})


@login_required
def events(request):
    """Show recent operational events without raw logs."""
    context = snapshot_context()
    window = request.GET.get("window", "6")
    if window not in ("1", "6", "24"):
        window = "6"
    service = request.GET.get("service", "")
    if service not in JOB_LABELS:
        service = ""
    failures = request.GET.get("failures") == "1"
    cutoff = datetime.now(timezone.utc) - timedelta(hours=int(window))
    jobs = context.get("job_history") or []
    diagnostics = [
        {**event, "service": job["name"]}
        for job in jobs if not service or job["key"] == service
        for event in job["history"]
        if event["at"] >= cutoff and (not failures or not event["succeeded"])
    ]
    diagnostics.sort(key=lambda event: event["at"], reverse=True)
    portal = next((row for row in context.get("service_inventory") or []
                   if row["name"] == "Homelab Portal"), {})
    context.update({
        "page": "events",
        "running_commit": portal.get("revision"),
        "last_check": next((job.get("attempt") for job in jobs if job["key"] == "portal_updater"), None),
        "diagnostics": diagnostics[:60],
        "diagnostics_truncated": len(diagnostics) > 60,
        "filter_service": service,
        "filter_window": window,
        "filter_failures": failures,
        "job_labels": JOB_LABELS,
    })
    return render(request, "dashboard/events.html", context)
