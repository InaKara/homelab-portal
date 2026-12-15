"""Render the signed-in, read-only overview."""

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from dashboard.status_snapshot import overview_context


@login_required
def overview(request):
    """Show device readings and service states."""
    path = settings.BASE_DIR / settings.STATUS_SNAPSHOT_FILE if settings.STATUS_SNAPSHOT_FILE else None
    return render(request, "dashboard/overview.html", overview_context(path))
