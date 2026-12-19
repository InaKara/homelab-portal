"""Send one authenticated response to the host-owned input socket."""

import json
import re
import socket
from urllib.parse import urlsplit

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods


def exchange(identifier, operation, **values):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(5)
            connection.connect("/status/user-input.sock")
            connection.sendall(json.dumps({"id": identifier, "operation": operation, **values}).encode() + b"\n")
            with connection.makefile("rb") as stream:
                response = json.loads(stream.readline(2049))
            if isinstance(response, dict):
                return response
    except (OSError, ValueError):
        pass
    return {"state": "unavailable"}


@never_cache
@sensitive_post_parameters()
@login_required
@require_http_methods(["GET", "POST"])
def user_input(request, identifier):
    if not request.user.is_superuser:
        raise PermissionDenied
    context = {"state": "unavailable"}
    if re.fullmatch(r"[0-9a-f]{32}", identifier):
        if request.method == "POST":
            if "answer" in request.POST:
                answers = request.POST.getlist("answer")
                if len(answers) > 4 or any(len(v) > 256 for v in answers):
                    raise PermissionDenied
                result = exchange(identifier, "submit", answers=answers)
            else:
                result = exchange(identifier, "submit", value=request.POST.get("response", ""))
            context = {"state": result["state"]} if result.get("state") == "submitted" else exchange(identifier, "status")
            context["invalid"] = result.get("state") == "invalid"
        else:
            context = exchange(identifier, "status")
    if context.get("kind") == "proton_link":
        url = context.get("url")
        try:
            link = urlsplit(url) if isinstance(url, str) else None
            if not link or (link.scheme, link.netloc) != ("https", "account.proton.me"):
                context = {"state": "unavailable"}
        except ValueError:
            context = {"state": "unavailable"}
    return render(request, "dashboard/user_input.html", context)
