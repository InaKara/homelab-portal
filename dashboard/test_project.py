"""Private document, link and inventory rendering."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse


class ProjectTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        settings = override_settings(STATUS_SNAPSHOT_FILE=str(root / "status.json"))
        settings.enable()
        self.addCleanup(settings.disable)
        self.path = root / "project" / "report.json"
        self.path.parent.mkdir()
        self.now = datetime.now(timezone.utc)
        self.report = {
            "schema_version": 1, "revision": "a" * 40, "checked_at": self.now.isoformat(),
            "documents": {
                "ROADMAP.md": "# Plan\n\n## First step\n\n[Guide](manual/use.md#lookup)\n\n"
                              "<script>alert(1)</script>\n\n[secret](../../private)\n\n"
                              "[bad](javascript:bad)\n\n![tracker](https://example.org/image.png)",
                "manual/use.md": "# Guide\n\n## Lookup\n\n[Plan](../ROADMAP.md)\n\n## Lookup",
            },
            "checks": [{"id": "test-unit", "source": "units/example", "state": "match"},
                       {"id": "test-setting", "source": "demo.conf", "state": "different",
                        "changes": ["mode", "content", "not-for-display"]},
                       {"id": "secret-data", "state": "restricted"}],
        }
        self.save()
        (root / "status.json").write_text(json.dumps({
            "schema_version": 1, "collected_at": self.now.isoformat(), "metrics": {}, "services": {},
            "service_inventory": [{"name": "Example", "purpose": "Example", "location": "Host",
                                   "state": "active", "runbook": "manual/use.md#lookup"}],
        }), encoding="utf-8")
        self.admin = get_user_model().objects.create_superuser(username="operator")

    def save(self):
        self.path.write_text(json.dumps(self.report), encoding="utf-8")

    def test_authentication_and_operator_boundary(self):
        urls = [reverse("documentation"), reverse("document", args=["manual/use.md"]), reverse("configuration")]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(get_user_model().objects.create_user(username="reader"))
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertNotContains(self.client.get(reverse("services")), "Open runbook")
        self.client.force_login(self.admin)
        for url in urls:
            self.assertEqual(self.client.post(url).status_code, 405)

    def test_safe_document_navigation(self):
        self.client.force_login(self.admin)
        plan = self.client.get(reverse("documentation"))
        self.assertIn("no-store", plan["Cache-Control"])
        self.assertContains(plan, 'id="doc-first-step"')
        self.assertContains(plan, 'href="/docs/manual/use.md#doc-lookup"')
        self.assertNotContains(plan, "<script>")
        self.assertNotContains(plan, "<img")
        self.assertNotContains(plan, 'href="javascript:')
        self.assertNotContains(plan, 'href="../../private"')
        guide = self.client.get(reverse("document", args=["manual/use.md"]))
        self.assertContains(guide, 'href="/docs/ROADMAP.md"')
        self.assertContains(guide, 'id="doc-lookup-1"')
        self.assertContains(self.client.get(reverse("services")), 'href="/docs/manual/use.md#doc-lookup"')
        for name in ["private.md", "../private.md", "manual/../../private", ".git/config"]:
            self.assertEqual(self.client.get("/docs/" + name).status_code, 404)

    def test_metadata_filter_and_staleness(self):
        self.client.force_login(self.admin)
        self.report["checked_at"] = (self.now - timedelta(minutes=10)).isoformat()
        self.save()
        page = self.client.get(reverse("configuration"), {"show": "warn"})
        for text in ("Stale", "Review · 2", "test-setting", "content, mode", "Access restricted"):
            self.assertContains(page, text)
        self.assertNotContains(page, "test-unit")
        self.assertNotContains(page, "not-for-display")

    def test_invalid_reports_are_not_served(self):
        self.client.force_login(self.admin)
        self.report["documents"]["../file.md"] = "private"
        self.save()
        self.assertContains(self.client.get(reverse("documentation")), "report is unavailable")
        self.path.write_text("bad", encoding="utf-8")
        self.assertContains(self.client.get(reverse("configuration")), "report is unavailable")
