"""Render the signed-in, read-only overview."""

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from dashboard.status_snapshot import overview_context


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
    return render(request, "dashboard/services.html", {**snapshot_context(), "page": "services"})


@login_required
def apps(request):
    """Open configured applications from the signed-in portal."""
    return render(request, "dashboard/apps.html", {**snapshot_context(), "page": "apps"})


@login_required
def events(request):
    """Show recent operational events without raw logs."""
    return render(request, "dashboard/events.html", {**snapshot_context(), "page": "events"})
