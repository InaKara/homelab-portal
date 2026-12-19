"""Operator-only read views backed by the host's bounded report."""

from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import posixpath
import re
import unicodedata
from urllib.parse import quote, unquote, urlsplit

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from markdown_it import MarkdownIt


def load_report():
    if not settings.STATUS_SNAPSHOT_FILE:
        return None
    path = (settings.BASE_DIR / settings.STATUS_SNAPSHOT_FILE).parent / "project" / "report.json"
    try:
        with path.open("rb") as source:
            raw = source.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            return None
        data = json.loads(raw)
        at = datetime.fromisoformat(data["checked_at"])
        docs, checks = data["documents"], data["checks"]
        if (data.get("schema_version") != 1 or at.utcoffset() is None
                or not re.fullmatch("[a-f0-9]{40}", data["revision"])
                or not isinstance(docs, dict) or not docs or not isinstance(checks, list)):
            return None
        if any(not valid_name(name) or not isinstance(value, str) for name, value in docs.items()):
            return None
        return {"documents": docs, "checks": checks, "revision": data["revision"][:8], "checked_at": at,
                "stale": abs(datetime.now(timezone.utc) - at) > timedelta(minutes=3)}
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return None


def valid_name(name):
    return bool(re.fullmatch(r"(?:[\w.-]+/)*[\w.-]+\.md", name) and not {".", ".."} & set(name.split("/")))


def doc_link(href, current, docs):
    """Only link to published documents. Never open a request-supplied path."""
    try:
        parts = urlsplit(href)
    except ValueError:
        return None
    if parts.scheme or parts.netloc:
        return None
    path = unquote(parts.path)
    name = posixpath.normpath(posixpath.join(posixpath.dirname(current), path)) if path else current
    if name not in docs:
        return None
    url = reverse("document", kwargs={"name": name})
    return url + ("#doc-" + quote(unquote(parts.fragment), safe="-_") if parts.fragment else "")


def markdown(text, current, docs):
    md = MarkdownIt("commonmark", {"html": False}).enable("table").disable("image")
    tokens = md.parse(text)
    headings, seen = [], set()
    for i, token in enumerate(tokens):
        if token.type == "heading_open":
            label = "".join(t.content for t in tokens[i + 1].children if t.type in ("text", "code_inline"))
            base = "".join(c for c in label.lower() if c in " -_" or unicodedata.category(c)[0] in "LMN")
            base = "doc-" + base.replace(" ", "-")
            anchor, n = base, 1
            while anchor in seen:
                anchor = f"{base}-{n}"
                n += 1
            token.attrSet("id", anchor)
            seen.add(anchor)
            if token.tag == "h2":
                headings.append((anchor, label))
        for child in token.children or ():
            if child.type != "link_open":
                continue
            href = child.attrGet("href") or ""
            if href.startswith(("https://", "http://")):
                child.attrSet("rel", "noreferrer noopener")
            else:
                url = doc_link(href, current, docs)
                if url:
                    child.attrSet("href", url)
                else:
                    child.attrs.pop("href", None)
                    child.attrSet("title", "Available in the private workspace")
    return md.renderer.render(tokens, md.options, {}), headings


def project_context(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    return load_report()


@never_cache
@login_required
@require_GET
def documentation(request, name=None):
    data = project_context(request)
    context = {"page": "documentation"}
    if data:
        docs = data["documents"]
        if name is None:
            name = "ROADMAP.md" if "ROADMAP.md" in docs else next(iter(docs))
        if name not in docs:
            raise Http404
        content, headings = markdown(docs[name], name, docs)
        order = ("ROADMAP.md", "STATUS.md", "README.md", "decisions.md", "services/README.md",
                 "procedures/recovery.md", "knowledge/journal.md")
        items = [key for key in order if key in docs] + sorted(set(docs) - set(order))
        titles = {key: (docs[key].strip().split("\n", 1)[0].lstrip("# ").strip() or key)[:90] for key in items}
        context.update(data, document_name=name, document_html=content, headings=headings,
                       doc_title=titles[name], library=titles.items())
    return render(request, "dashboard/documentation.html", context)


STATES = {
    "different": ("Different", "warn"), "missing": ("Missing", "warn"),
    "unchecked": ("Not checked", "warn"), "restricted": ("Access restricted", "warn"),
    "planned": ("Planned", "info"),
    "preference": ("User setting", "info"), "template": ("Template", "info"),
    "artifact": ("Artifact", "info"), "match": ("Match", "good"),
}


@never_cache
@login_required
@require_GET
def configuration(request):
    data = project_context(request)
    context = {"page": "configuration"}
    if data:
        rows = []
        for item in data["checks"]:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                continue
            state = item.get("state")
            if not isinstance(state, str) or state not in STATES:
                state = "unchecked"
            label, tone = STATES[state]
            changes = item.get("changes")
            fields = [k for k in ("content", "mode", "owner", "group") if isinstance(changes, list) and k in changes]
            rows.append({"id": item["id"], "source": item.get("source"), "label": label, "tone": tone,
                         "changes": fields, "state": state})
        rows.sort(key=lambda r: (list(STATES).index(r["state"]), r["id"]))
        counts = Counter(row["tone"] for row in rows)
        selection = request.GET.get("show", "all")
        if selection not in ("warn", "info", "good"):
            selection = "all"
        context.update(data, filters=[("all", "All", len(rows)), ("warn", "Review", counts["warn"]),
                                      ("info", "Special cases", counts["info"]), ("good", "Match", counts["good"])],
                       selection=selection, rows=[r for r in rows if selection in ("all", r["tone"])])
    return render(request, "dashboard/configuration.html", context)
