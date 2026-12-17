"""The operator-only screen timeout and its local device connection."""

import json
import socket

from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.views.decorators.http import require_http_methods


MAX_SECONDS = 2**31 - 1
ERRORS = {
    "invalid": "Enter a whole number of seconds or select Unlimited.",
    "conflict": "The setting changed since you opened this page. Review the current value and try again.",
    "busy": "The device is applying another change. Try again shortly.",
    "screen_failed": "The display did not reach the requested state.",
    "unavailable": "The screen timeout is unavailable.",
    "apply_failed": "The change failed and the previous setting was restored.",
    "rollback_failed": "The change failed and the previous setting could not be reapplied. Check the screen button service.",
}


class ScreenTimeoutForm(forms.Form):
    operation = forms.ChoiceField(choices=((key, key) for key in ("set", "undo", "screen_on", "screen_off")))
    expected = forms.IntegerField(min_value=0, max_value=MAX_SECONDS, required=False)
    seconds = forms.IntegerField(min_value=0, max_value=MAX_SECONDS, required=False)

    def clean(self):
        data = super().clean()
        if data.get("operation") in ("set", "undo") and data.get("expected") is None:
            self.add_error("expected", "Refresh the current screen timeout.")
        if data.get("operation") == "set" and data.get("seconds") is None:
            self.add_error("seconds", "Enter a number of seconds.")
        return data


def device_request(actor, operation, **fields):
    """Send only the whitelisted request to the host-owned Unix socket."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(22)
            connection.connect(settings.SCREEN_TIMEOUT_SOCKET)
            connection.sendall(json.dumps({"actor": actor, "operation": operation, **fields}).encode() + b"\n")
            with connection.makefile("rb") as stream:
                response = json.loads(stream.readline(2049))
        if isinstance(response, dict) and ("error" in response or type(response.get("current")) is int):
            return response
    except (OSError, ValueError):
        pass
    return {"error": "unavailable"}


@login_required
@require_http_methods(["GET", "POST"])
def screen_timeout(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    feedback = None
    changed = False
    current = None
    if request.method == "POST":
        form = ScreenTimeoutForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data.copy()
            operation = data.pop("operation")
            fields = {} if operation in ("screen_on", "screen_off") else data
            current = device_request(request.user.pk, operation, **fields)
            if "error" in current:
                feedback = ERRORS.get(current["error"], ERRORS["unavailable"])
                current = None
            else:
                changed = True
                feedback = {
                    "screen_on": "Display turned on.",
                    "screen_off": "Display turned off.",
                }.get(operation, "Screen timeout applied.")
        else:
            feedback = ERRORS["invalid"]

    if current is None:
        current = device_request(request.user.pk, "read")
    if feedback is None and "error" in current:
        feedback = ERRORS.get(current["error"], ERRORS["unavailable"])
    return render(request, "dashboard/screen_timeout.html", {
        "page": "settings", "device": current, "feedback": feedback, "changed": changed,
        "max_seconds": MAX_SECONDS,
    })
