"""Operator-only settings over the local device socket."""

import json
import socket

from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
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


class ChargeLimitsForm(forms.Form):
    start = forms.IntegerField(min_value=0, max_value=100, label="Start charging (%)")
    stop = forms.IntegerField(min_value=0, max_value=100, label="Stop charging (%)")
    expected_start = forms.IntegerField(min_value=0, max_value=100, widget=forms.HiddenInput)
    expected_stop = forms.IntegerField(min_value=0, max_value=100, widget=forms.HiddenInput)
    saved_start = forms.IntegerField(min_value=0, max_value=100, widget=forms.HiddenInput)
    saved_stop = forms.IntegerField(min_value=0, max_value=100, widget=forms.HiddenInput)

    def __init__(self, *args, bounds, **kwargs):
        super().__init__(*args, **kwargs)
        for field in ("start", "stop"):
            self.fields[field] = forms.IntegerField(
                min_value=bounds[f"{field}_min"], max_value=bounds[f"{field}_max"],
                label=self.fields[field].label,
            )

    def clean(self):
        data = super().clean()
        if "start" in data and "stop" in data and data["start"] >= data["stop"]:
            self.add_error("stop", "Stop charging must be higher than start charging.")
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
        if isinstance(response, dict):
            if "error" in response:
                return response
            if operation in ("charge_read", "charge_set"):
                if valid_charge_reply(response):
                    return response
            elif type(response.get("current")) is int:
                return response
    except (OSError, ValueError):
        pass
    return {"error": "unavailable"}


def valid_charge_reply(response):
    for key in ("current", "saved"):
        pair = response.get(key)
        if not isinstance(pair, dict) or any(type(pair.get(field)) is not int for field in ("start", "stop")):
            return False
    return all(type(response.get(key)) is int for key in ("start_min", "start_max", "stop_min", "stop_max"))


def screen_context(actor, data):
    feedback = None
    changed = False
    current = None
    if data is not None:
        form = ScreenTimeoutForm(data)
        if form.is_valid():
            fields = form.cleaned_data.copy()
            operation = fields.pop("operation")
            if operation in ("screen_on", "screen_off"):
                fields = {}
            current = device_request(actor, operation, **fields)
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
        current = device_request(actor, "read")
    if feedback is None and "error" in current:
        feedback = ERRORS.get(current["error"], ERRORS["unavailable"])
    return {
        "device": current, "feedback": feedback, "changed": changed,
        "max_seconds": MAX_SECONDS,
    }


def power_source(device):
    adapter = device.get("adapter_online")
    current = device.get("battery_current_ua")
    if adapter == 0:
        return "On battery", None
    if adapter == 1 and type(current) is int:
        if current > 0:
            return "Charging", "Adapter connected"
        if current < 0:
            return "Battery in use", "Adapter connected"
        return "On adapter", None
    return "Unavailable", "Adapter connected" if adapter == 1 else None


def battery_context(actor, data):
    device = device_request(actor, "charge_read")
    form = feedback = None
    changed = False
    if valid_charge_reply(device):
        if data is not None:
            form = ChargeLimitsForm(data, bounds=device)
            if form.is_valid():
                result = device_request(actor, "charge_set", **form.cleaned_data)
                if valid_charge_reply(result):
                    device = result
                    changed = True
                    feedback = "Charge limits applied and saved."
                    form = None
                else:
                    key = result.get("error")
                    feedback = {
                        "invalid": "The charger does not support these limits.",
                        "rollback_failed": "The previous limits could not be restored. Check the device.",
                        "unavailable": "Could not verify the change. Check the current limits before trying again.",
                    }.get(key, ERRORS.get(key, "Could not apply the charge limits."))
                    device = device_request(actor, "charge_read")
                    if key == "conflict":
                        form = None
        if form is None and valid_charge_reply(device):
            form = ChargeLimitsForm(bounds=device, initial={
                **device["current"],
                "expected_start": device["current"]["start"], "expected_stop": device["current"]["stop"],
                "saved_start": device["saved"]["start"], "saved_stop": device["saved"]["stop"],
            })
    source, detail = power_source(device)
    return {
        "device": device, "form": form if valid_charge_reply(device) else None,
        "feedback": feedback, "changed": changed,
        "power_source": source, "power_detail": detail,
    }


@login_required
@require_http_methods(["GET", "POST"])
def device_settings(request, legacy_section=None):
    if not request.user.is_superuser:
        raise PermissionDenied
    if request.method == "GET" and legacy_section:
        return redirect(f"{reverse('device_settings')}#{legacy_section}")
    data = request.POST if request.method == "POST" else None
    section = (legacy_section or data.get("section")) if data is not None else None
    if data is not None and section not in ("battery", "screen"):
        return HttpResponseBadRequest("Choose a settings section.")
    actor = request.user.pk
    if section == "screen":
        screen = screen_context(actor, data)
        battery = battery_context(actor, None)
    else:
        battery = battery_context(actor, data)
        screen = screen_context(actor, None)
    return render(request, "dashboard/device_settings.html", {
        "page": "settings", "battery": battery, "screen": screen,
    })
