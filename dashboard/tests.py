"""Check that the pilot overview stays behind authentication."""

import json
import re
from base64 import b64encode
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from unittest.mock import call, patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse


class HistoryTests(TestCase):
    @patch("dashboard.history.read_history")
    def test_second_by_second_process_inspection(self, read):
        self.client.force_login(get_user_model().objects.create_superuser(username="process-reader"))
        read.return_value = {"rows": [[1700000000, 5]], "events": [], "step": 1,
                             "processes": [[1700000000, [["tar", 42, 10, 50, None, 0]], 20, 21]]}
        page = self.client.get(reverse("history"), {"window": "10m"})
        query = json.loads(read.call_args.args[0])
        self.assertEqual(query["end"] - query["start"], 600)
        self.assertContains(page, 'id="process-rows"')
        self.assertContains(page, json.dumps(read.return_value["processes"]))
        self.assertContains(page, 'href="?window=10m" aria-current="page"')

    @patch("dashboard.history.read_history")
    def test_transfer_memory_history_keeps_gaps_and_zero_writes(self, read):
        self.client.force_login(get_user_model().objects.create_superuser(username="history-reader"))
        hardware = {"proton_memory_mib": [None, 182.5], "proton_dirty_mib": [None, 0],
                    "proton_writeback_mib": [None, 0.25], "system_dirty_mib": [1, 2]}
        read.return_value = {"rows": [[1700000000, 5], [1700000005, 8]],
                             "events": [], "step": 5, "hardware": hardware}
        page = self.client.get(reverse("history"))
        self.assertContains(page, json.dumps(hardware))

    @patch("dashboard.history.read_history")
    def test_wifi_history_keeps_missing_samples_and_zero(self, read):
        self.client.force_login(get_user_model().objects.create_superuser(username="wifi-reader"))
        wifi = {"wifi_signal_dbm": [None, -53], "wifi_power_save": [None, 0]}
        read.return_value = {"rows": [[1700000000, 5], [1700000005, 8]],
                             "events": [], "step": 5, "wifi": wifi}
        page = self.client.get(reverse("history"))
        self.assertContains(page, json.dumps(wifi))
        script = Path(__file__).parent / "static/dashboard/history.js"
        digest = b64encode(sha256(script.read_bytes().replace(b"\r\n", b"\n")).digest()).decode()
        self.assertContains(page, f'integrity="sha256-{digest}"')

    @patch("dashboard.history.read_history")
    def test_logs_are_admin_only_and_focus_the_selected_service(self, read):
        url = reverse("logs")
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(get_user_model().objects.create_user(username="logs-reader"))
        self.assertEqual(self.client.get(url).status_code, 403)
        read.assert_not_called()
        self.client.force_login(get_user_model().objects.create_superuser(username="logs-admin"))
        read.return_value = {"items": [[1700000000, "Docker", "error", "Timeout", 4, 1699999990]],
                             "sources": ["Docker"], "categories": ["Timeout"]}
        page = self.client.get(url, {"severity": "error", "source": "Docker", "q": "time"})
        self.assertContains(page, "Timeout")
        self.assertContains(page, "start=1699999100&amp;end=1700000900&amp;source=Docker")
        self.assertIn("no-store", page["Cache-Control"])
        self.assertEqual(json.loads(read.call_args.args[0])["severity"], "error")
        self.assertEqual(self.client.get(url, {"start": "1"}).status_code, 400)

    @patch("dashboard.history.read_history")
    def test_only_admin_can_read_bounded_history(self, read):
        url = reverse("history")
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(get_user_model().objects.create_user(username="reader"))
        self.assertEqual(self.client.get(url).status_code, 403)
        read.assert_not_called()
        self.client.force_login(get_user_model().objects.create_superuser(username="operator"))
        read.return_value = {"rows": [[1700000000, 5]], "events": [], "step": 5}
        page = self.client.get(url, {"window": "invalid"})
        read.assert_called_once_with("1")
        read.reset_mock()
        self.assertEqual(self.client.get(url, {"start": "0", "end": "100"}).status_code, 400)
        read.assert_not_called()
        self.assertContains(self.client.get(url, {"start": "1700000000", "end": "1700000500",
                                                  "metric": "cpu0"}), "Time zone")
        self.assertEqual(json.loads(read.call_args.args[0])["metric"], "cpu0")
        self.assertContains(page, "history-grid")
        self.assertIn("no-store", page["Cache-Control"])
        read.side_effect = OSError
        self.assertContains(self.client.get(url), "temporarily unavailable")


class UserInputTests(TestCase):
    @patch("dashboard.user_input.exchange")
    def test_multi_field_request(self, exchange):
        client = Client(enforce_csrf_checks=True)
        client.force_login(get_user_model().objects.create_superuser(username="form-admin"))
        url = reverse("user_input", args=["b" * 32])
        form = {"state": "waiting", "kind": "fields", "title": "Example <script>",
                "message": "Local request", "fields": [
                    {"label": "First", "min": 1, "max": 20},
                    {"label": "Second", "min": 6, "max": 6, "numeric": True}]}
        exchange.return_value = form
        page = client.get(url)
        self.assertContains(page, "Example &lt;script&gt;")
        self.assertContains(page, 'name="answer"', count=2)
        self.assertContains(page, 'class="field"', count=2)
        self.assertContains(page, 'class="login-form"')
        self.assertContains(page, 'inputmode="numeric"')
        self.assertIn("no-store", page["Cache-Control"])
        data = {"answer": ["example&+", "012345"]}
        self.assertEqual(client.post(url, data).status_code, 403)
        data["csrfmiddlewaretoken"] = client.cookies["csrftoken"].value
        exchange.side_effect = [{"state": "invalid"}, form, {"state": "submitted"}]
        retry = client.post(url, data)
        self.assertNotContains(retry, "012345")
        self.assertContains(retry, "Check the format")
        sent = client.post(url, data)
        self.assertContains(sent, "Response sent")
        self.assertNotContains(sent, "012345")
        exchange.assert_called_with("b" * 32, "submit", answers=data["answer"])

    def test_only_an_authorized_csrf_protected_post_forwards_a_response(self):
        client = Client(enforce_csrf_checks=True)
        url = reverse("user_input", args=["a" * 32])
        reader = get_user_model().objects.create_user(username="request-reader")
        admin = get_user_model().objects.create_superuser(username="request-admin")
        self.assertEqual(client.get(url).status_code, 302)
        client.force_login(reader)
        self.assertEqual(client.get(url).status_code, 403)
        client.force_login(admin)
        with patch("dashboard.user_input.exchange") as exchange:
            exchange.return_value = {"state": "waiting", "kind": "code"}
            page = client.get(url)
            self.assertContains(page, "Apple verification code")
            self.assertIn("no-store", page["Cache-Control"])
            self.assertEqual(client.post(url, {"response": "123456"}).status_code, 403)
            exchange.assert_called_once_with("a" * 32, "status")
            exchange.return_value = {"state": "submitted"}
            response = client.post(url, {"response": "123456", "csrfmiddlewaretoken": client.cookies["csrftoken"].value})
            self.assertContains(response, "Response sent")
            self.assertNotContains(response, "123456")
            exchange.assert_called_with("a" * 32, "submit", value="123456")


@override_settings(STATUS_SNAPSHOT_FILE="")
class OverviewTests(TestCase):
    def test_guest_sees_sign_in_without_device_readings(self):
        response = self.client.get(reverse("overview"), follow=True)
        self.assertRedirects(response, "/login/?next=/")
        self.assertContains(response, "Sign in")
        self.assertNotContains(response, "Device measurements")
        self.assertNotContains(response, "Battery protection")

    def test_sign_in_opens_the_sample_overview_and_sign_out_closes_it(self):
        password = token_urlsafe(24)
        account = get_user_model().objects.create_user(
            username="test-account", password=password
        )
        response = self.client.post(
            reverse("login"), {"username": account.username, "password": password}
        )
        self.assertRedirects(response, reverse("overview"))
        overview = self.client.get(reverse("overview"))
        self.assertContains(overview, "Sample data")
        self.assertContains(overview, "Battery")
        self.assertContains(overview, "Services")
        self.assertRedirects(self.client.post(reverse("logout")), reverse("login"))
        self.assertRedirects(self.client.get(reverse("overview")), "/login/?next=/")

    def test_device_snapshot_shows_timestamp_and_selected_service_state(self):
        account = get_user_model().objects.create_user(username="snapshot-reader")
        self.client.force_login(account)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            captured = datetime.now(timezone.utc).replace(microsecond=0)
            path.write_text(json.dumps({
                "schema_version": 1,
                "collected_at": captured.isoformat(),
                "metrics": {
                    "battery_percent": 71, "cpu_temperature_c": 41,
                    "battery_temperature_c": 29.2, "battery_power_w": -1.087,
                },
                "services": {"docker": "active", "heartbeat": "active", "battery_monitor": "active",
                             "qnap_backup": "active"},
                "battery_protection": {"thermal_configured": True, "low_charge_configured": False},
                "events": {"items": [], "jobs": [{
                    "job": "qnap_backup", "attempt": {"at": captured.isoformat(), "result": "failed"},
                    "success": {"at": (captured - timedelta(hours=1)).isoformat(), "result": "success"},
                }]},
                "service_inventory": [{
                    "name": "Heartbeat timer", "purpose": "Sends liveness pings.",
                    "location": "Test host", "runbook": "procedures/heartbeat.md",
                    "state": "inactive",
                }],
                "containers": [{
                    "name": "sample-worker",
                    "cpu": "1.25%",
                    "memory_used": "51 MiB",
                    "memory_limit": "256 MiB",
                }],
            }), encoding="utf-8")
            with override_settings(STATUS_SNAPSHOT_FILE=str(path)):
                response = self.client.get(reverse("overview"))
        self.assertContains(response, "Device snapshot")
        self.assertContains(response, captured.strftime("%Y-%m-%d %H:%M:%S UTC"))
        self.assertContains(response, "71%")
        self.assertContains(response, "29.2 °C")
        self.assertContains(response, "1.09 W")
        self.assertContains(response, "From battery · Discharging")
        self.assertContains(response, "Battery protection")
        self.assertContains(response, "Armed")
        self.assertContains(response, "Disarmed")
        self.assertContains(response, "QNAP backup")
        self.assertContains(response, "Scheduled")
        self.assertContains(response, "Failed")
        self.assertContains(response, (captured - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M UTC"))
        self.assertContains(response, "Heartbeat timer")
        self.assertContains(response, "Inactive")
        self.assertContains(response, "Docker containers")
        self.assertContains(response, "sample-worker")
        self.assertContains(response, "1.25%")
        self.assertContains(response, "51 MiB")
        self.assertContains(response, "256 MiB")
        self.assertNotContains(response, "Sample data")

    def test_old_snapshot_is_visibly_stale_and_keeps_readings(self):
        account = get_user_model().objects.create_user(username="snapshot-reader")
        self.client.force_login(account)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "collected_at": (datetime.now(timezone.utc) - timedelta(minutes=4)).isoformat(),
                "metrics": {"battery_percent": 71},
                "services": {"battery_monitor": "active", "qnap_backup": "active"},
                "battery_protection": {"thermal_configured": True, "low_charge_configured": True},
            }), encoding="utf-8")
            with override_settings(STATUS_SNAPSHOT_FILE=str(path)):
                response = self.client.get(reverse("overview"))
        self.assertContains(response, "Stale snapshot")
        self.assertNotContains(response, "Armed")
        self.assertNotContains(response, "Monitoring")
        self.assertContains(response, "Container readings are unavailable.")
        self.assertContains(response, "71%")

    def test_bad_configured_snapshot_never_falls_back_to_sample_data(self):
        account = get_user_model().objects.create_user(username="snapshot-reader")
        self.client.force_login(account)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            with override_settings(STATUS_SNAPSHOT_FILE=str(path)):
                for contents in (None, "invalid", "{}", '{"schema_version": 2}'):
                    with self.subTest(contents=contents):
                        if contents is not None:
                            path.write_text(contents, encoding="utf-8")
                        response = self.client.get(reverse("overview"))
                        self.assertContains(response, "Snapshot unavailable")
                        self.assertNotContains(response, "Sample data")




@override_settings(STATUS_SNAPSHOT_FILE="")
class ServicesTests(TestCase):
    def setUp(self):
        self.account = get_user_model().objects.create_user(username="service-reader")

    def test_guest_cannot_read_the_service_inventory(self):
        response = self.client.get(reverse("services"))
        self.assertRedirects(response, "/login/?next=/services/")

    def test_grouped_services_automation_and_private_tunnels(self):
        captured = datetime.now(timezone.utc)
        base = {"purpose": "Test", "location": "Host", "state": "active", "runbook": "sample.md"}
        command = r".\tools\ssh-example.ps1 -Transport Tailscale -Syncthing"
        tunnel = {"command": command, "url": "http://127.0.0.1:18384/"}
        rows = [
            {**base, "group": "Data", "name": "Syncthing", "admin_tunnel": tunnel},
            {**base, "group": "Monitoring", "name": "Grafana",
             "admin_tunnel": {"command": r".\tools\ssh-example.ps1 -Grafana", "url": "http://127.0.0.1:13000/d/demo/"}},
            {**base, "group": "Data", "name": "QNAP backup", "vault_configured": True},
            {**base, "group": "Automation", "name": "Battery monitor", "ledvance_configured": True},
            {**base, "group": "Automation", "name": "User input", "notification_channels": ["Pushover"]},
            {**base, "name": "Unsafe link", "admin_tunnel": {**tunnel, "url": "http://127.0.0.1:1234@bad.test/"}},
            {**base, "name": "Unsafe command", "admin_tunnel": {**tunnel, "command": command + "; invalid"}},
        ]
        data = {"schema_version": 1, "collected_at": captured.isoformat(), "metrics": {},
                "services": {"syncthing": "active"}, "service_inventory": rows}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            with override_settings(STATUS_SNAPSHOT_FILE=str(path)):
                self.client.force_login(self.account)
                services = self.client.get(reverse("services"))
                self.assertContains(services, ">Data</h2>", count=1)
                self.assertContains(services, "Other services")
                filtered = self.client.get(reverse("services"), {"notifications": "1"})
                self.assertContains(filtered, "User input")
                self.assertNotContains(filtered, "Monitoring")
                self.assertNotContains(filtered, "Syncthing")
                reader = self.client.get(reverse("apps"))
                self.assertNotContains(reader, command)
                self.assertNotContains(reader, "127.0.0.1")
                self.client.force_login(get_user_model().objects.create_superuser(username="tunnel-operator"))
                apps = self.client.get(reverse("apps"))
                self.assertContains(apps, command)
                self.assertContains(apps, tunnel["url"])
                self.assertContains(apps, "Open Grafana through SSH")
                self.assertNotContains(apps, "Unsafe")
                overview = self.client.get(reverse("overview"))
                for label in ("Obsidian Vault", "Included", "Running", "LEDVANCE", "Configured", "#syncthing"):
                    self.assertContains(overview, label)
                data["collected_at"] = (captured - timedelta(minutes=4)).isoformat()
                path.write_text(json.dumps(data), encoding="utf-8")
                stale = self.client.get(reverse("overview"))
                for label in ("Included", "Running", "Configured"):
                    self.assertNotContains(stale, label)

    def test_stale_snapshot_keeps_stopped_and_missing_entries(self):
        self.client.force_login(self.account)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            row = {
                "purpose": "Runs the sample service.",
                "location": "Test host",
                "runbook": "procedures/sample.md",
            }
            path.write_text(json.dumps({
                "schema_version": 1,
                "collected_at": (datetime.now(timezone.utc) - timedelta(minutes=4)).isoformat(),
                "metrics": {},
                "services": {},
                "service_inventory": [
                    {**row, "name": "Sample stopped service", "state": "exited"},
                    {**row, "name": "Sample missing service", "state": "missing"},
                ],
            }), encoding="utf-8")
            with override_settings(STATUS_SNAPSHOT_FILE=str(path)):
                response = self.client.get(reverse("services"))
                overview = self.client.get(reverse("overview"))
        for label in (
            "Stale snapshot", "Sample stopped service", "Stopped",
            "Sample missing service", "Not found", "procedures/sample.md",
        ):
            self.assertContains(response, label)
        for label in ("2 tracked", "2 need attention", "Sample stopped service", "Sample missing service"):
            self.assertContains(overview, label)
        self.assertNotContains(overview, "procedures/sample.md")

    def test_legacy_snapshot_without_inventory_is_explicit(self):
        self.client.force_login(self.account)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "collected_at": datetime.now(timezone.utc).isoformat(),
                "metrics": {},
                "services": {},
            }), encoding="utf-8")
            with override_settings(STATUS_SNAPSHOT_FILE=str(path)):
                for page in ("overview", "services"):
                    response = self.client.get(reverse(page))
                    self.assertContains(response, "The host service inventory is unavailable.")

    def test_notification_filter_shows_channels_for_configured_services(self):
        self.client.force_login(self.account)
        entry = {"purpose": "Sample service", "location": "Test host", "runbook": "procedures/sample.md", "state": "active"}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "collected_at": datetime.now(timezone.utc).isoformat(),
                "metrics": {"battery_percent": 69, "battery_power_source": "adapter"},
                "services": {},
                "service_inventory": [
                    {**entry, "name": "Battery monitor", "notification_channels": ["Pushover", "Email", "Pushover Emergency"]},
                    {**entry, "name": "Device settings"},
                ],
            }), encoding="utf-8")
            with override_settings(STATUS_SNAPSHOT_FILE=str(path)):
                all_services = self.client.get(reverse("services"))
                filtered = self.client.get(reverse("services"), {"notifications": "1"})
                overview = self.client.get(reverse("overview"))
        self.assertContains(all_services, "Device settings")
        self.assertContains(filtered, "Battery monitor")
        self.assertContains(filtered, "Pushover, Email, Pushover Emergency")
        self.assertNotContains(filtered, "Device settings")
        self.assertContains(overview, "On adapter")



@override_settings(STATUS_SNAPSHOT_FILE="")
class AppsTests(TestCase):
    def test_guest_cannot_read_application_links(self):
        self.assertRedirects(self.client.get(reverse("apps")), "/login/?next=/apps/")

    def test_app_cards_use_valid_links_and_current_inventory_status(self):
        reader = get_user_model().objects.create_user(username="app-reader")
        self.client.force_login(reader)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            row = {
                "location": "Test host",
                "purpose": "Runs the sample application.",
                "runbook": "procedures/sample.md",
                "app_access": "Private network",
            }
            path.write_text(json.dumps({
                "schema_version": 1,
                "collected_at": datetime.now(timezone.utc).isoformat(),
                "metrics": {},
                "services": {},
                "service_inventory": [
                    {**row, "name": "Sample app", "app_url": "http://192.0.2.10:8123/", "state": "exited"},
                    {**row, "name": "Unsafe link", "app_url": "javascript:alert(1)", "state": "running"},
                    {**row, "name": "Embedded credentials", "app_url": "https://user:pass@example.org", "state": "running"},
                ],
            }), encoding="utf-8")
            with override_settings(STATUS_SNAPSHOT_FILE=str(path)):
                response = self.client.get(reverse("apps"))
        self.assertContains(response, 'href="http://192.0.2.10:8123/"')
        self.assertContains(response, "Open Sample app")
        self.assertContains(response, "Private network")
        self.assertContains(response, "Stopped")
        self.assertNotContains(response, "Unsafe link")
        self.assertNotContains(response, "Embedded credentials")

    def test_only_the_operator_sees_the_ssh_command(self):
        users = get_user_model().objects
        reader = users.create_user(username="app-reader")
        operator = users.create_superuser(username="app-operator")
        command = "ssh operator@example.test"
        with TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "collected_at": datetime.now(timezone.utc).isoformat(),
                "metrics": {},
                "services": {},
                "ssh_command": command,
                "home_assistant_tunnel_command": "ssh -L 18123:example.test:8123",
                "service_inventory": [{
                    "name": "Home Assistant", "purpose": "Home automation", "location": "Test host",
                    "state": "running", "app_url": "http://192.0.2.10:8123/", "app_access": "LAN",
                    "runbook": "procedures/home-assistant.md",
                }],
            }), encoding="utf-8")
            with override_settings(STATUS_SNAPSHOT_FILE=str(path)):
                self.assertRedirects(self.client.get(reverse("apps")), "/login/?next=/apps/")
                self.client.force_login(reader)
                reader_page = self.client.get(reverse("apps"))
                self.assertNotContains(reader_page, command)
                self.assertNotContains(reader_page, "copy-ssh-command")
                self.assertNotContains(reader_page, "Open through SSH tunnel")
                self.client.force_login(operator)
                page = self.client.get(reverse("apps"))
                self.assertContains(page, "SSH access")
                self.assertContains(page, command)
                self.assertContains(page, 'id="copy-ssh-command"')
                self.assertContains(page, "ssh -L 18123:example.test:8123")
                self.assertContains(page, 'href="http://127.0.0.1:18123/"')
                script = Path(__file__).with_name("static") / "dashboard" / "copy-ssh.js"
                digest = b64encode(sha256(script.read_bytes().replace(b"\r\n", b"\n")).digest()).decode("ascii")
                self.assertContains(page, f'integrity="sha256-{digest}"')

    def test_legacy_snapshot_without_links_has_an_empty_state(self):
        reader = get_user_model().objects.create_user(username="app-reader")
        self.client.force_login(reader)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "collected_at": datetime.now(timezone.utc).isoformat(),
                "metrics": {},
                "services": {},
            }), encoding="utf-8")
            with override_settings(STATUS_SNAPSHOT_FILE=str(path)):
                response = self.client.get(reverse("apps"))
        self.assertContains(response, "No app links are available from the host snapshot.")



@override_settings(STATUS_SNAPSHOT_FILE="")
class EventsTests(TestCase):
    def test_guest_must_sign_in(self):
        self.assertRedirects(self.client.get(reverse("events")), "/login/?next=/events/")

    def test_event_history_shows_recognized_events_only(self):
        self.client.force_login(get_user_model().objects.create_user(username="events-reader"))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            now = datetime.now(timezone.utc)
            path.write_text(json.dumps({
                "schema_version": 1, "collected_at": now.isoformat(),
                "metrics": {}, "services": {},
                "events": {"update_history_available": True, "jobs": [{
                    "job": "heartbeat", "attempt": {"at": now.isoformat(), "result": "success"},
                    "success": {"at": now.isoformat(), "result": "success"},
                    "failure": {"at": (now - timedelta(hours=1)).isoformat(), "result": "timeout"},
                    "history": [
                        {"at": now.isoformat(), "result": "success"},
                        {"at": (now - timedelta(minutes=10)).isoformat(), "result": "timeout"},
                    ],
                }], "next_check": (now + timedelta(minutes=30)).isoformat(), "items": [
                    {"kind": "boot", "at": (now - timedelta(hours=2)).isoformat()},
                    {"kind": "deployment", "at": now.isoformat(), "revision": "a" * 40},
                    {"kind": "update_failed", "at": (now - timedelta(minutes=5)).isoformat(),
                     "message": "A raw message should never appear"},
                    {"kind": "arbitrary_log", "at": now.isoformat(), "message": "Untrusted event"},
                ]},
            }), encoding="utf-8")
            with override_settings(STATUS_SNAPSHOT_FILE=str(path)):
                response = self.client.get(reverse("events"))
                filtered = self.client.get(reverse("events"), {"service": "heartbeat", "window": "1", "failures": "1"})
        self.assertContains(filtered, "Timed out", count=2)
        self.assertContains(filtered, "Succeeded", count=1)
        self.assertContains(response, "Next scheduled check")
        for label in ("Latest device boot", "Latest successful portal deployment",
                      "Latest recorded portal update failure", "aaaaaaa"):
            self.assertContains(response, label)
        self.assertNotContains(response, "A raw message should never appear")
        self.assertNotContains(response, "Untrusted event")
        for label in ("Scheduled jobs", "Latest completed run", "Succeeded", "Last failure", "Timed out"):
            self.assertContains(response, label)



class ScreenTimeoutTests(TestCase):
    def test_operator_and_csrf_are_required(self):
        url = reverse("device_settings")
        guest = self.client.get(url)
        self.assertRedirects(guest, "/login/?next=/settings/")
        member = get_user_model().objects.create_user(username="ordinary-user")
        self.client.force_login(member)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {"section": "screen", "operation": "screen_off"}).status_code, 403)

        operator = get_user_model().objects.create_superuser(username="screen-operator")
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(operator)
        with patch("dashboard.device_settings.device_request") as device:
            self.assertEqual(strict.post(url, {
                "section": "screen", "operation": "set", "expected": 300, "seconds": 0,
            }).status_code, 403)
            self.assertEqual(strict.post(url, {"section": "screen", "operation": "screen_on"}).status_code, 403)
            device.assert_not_called()

    def test_display_buttons_send_only_explicit_power_requests(self):
        operator = get_user_model().objects.create_superuser(username="screen-operator")
        self.client.force_login(operator)
        for action in ("on", "off"):
            with self.subTest(action=action), patch(
                "dashboard.device_settings.device_request",
                side_effect=[{"current": 300, "previous": None, "screen": action}, {"error": "unavailable"}],
            ) as device:
                page = self.client.post(reverse("device_settings"), {
                    "section": "screen", "operation": f"screen_{action}",
                })
                self.assertEqual(device.call_args_list, [call(operator.pk, f"screen_{action}"), call(operator.pk, "charge_read")])
                self.assertContains(page, f"Display turned {action}.")
                self.assertContains(page, "Turn on")
                self.assertContains(page, "Turn off")
                self.assertContains(page, "300 seconds")

    def test_unlimited_and_undo_call_only_the_device_setting(self):
        operator = get_user_model().objects.create_superuser(username="screen-operator")
        self.client.force_login(operator)
        url = reverse("device_settings")
        unavailable = {"error": "unavailable"}
        with patch("dashboard.device_settings.device_request", side_effect=[{"current": 0, "previous": 300}, unavailable]) as device:
            response = self.client.post(url, {"section": "screen", "operation": "set", "expected": 300, "seconds": 0})
            self.assertEqual(device.call_args_list, [call(operator.pk, "set", expected=300, seconds=0), call(operator.pk, "charge_read")])
            self.assertContains(response, "Undo last change (300 seconds)")
        with patch("dashboard.device_settings.device_request", side_effect=[{"current": 300, "previous": 0}, unavailable]) as device:
            response = self.client.post(url, {"section": "screen", "operation": "undo", "expected": 0})
            self.assertEqual(device.call_args_list, [call(operator.pk, "undo", expected=0, seconds=None), call(operator.pk, "charge_read")])
            self.assertContains(response, "300 seconds")


class ChargeLimitsTests(TestCase):
    current = {
        "current": {"start": 60, "stop": 70}, "saved": {"start": 60, "stop": 70},
        "start_min": 20, "start_max": 95, "stop_min": 40, "stop_max": 100,
        "capacity": 69, "adapter_online": 1, "power_source": "adapter", "charge_enabled": 0,
    }
    expected = {"expected_start": 60, "expected_stop": 70, "saved_start": 60, "saved_stop": 70}

    def test_rendered_settings_forms_pass_csrf_checks(self):
        operator = get_user_model().objects.create_superuser(username="settings-operator")
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(operator)
        url = reverse("device_settings")
        screen = {"current": 300, "previous": None, "screen": "on"}
        replies = {"read": screen, "charge_read": self.current}
        submissions = (
            {**self.expected, "section": "battery", "start": 60, "stop": 70},
            {"section": "screen", "operation": "screen_on"},
            {"section": "screen", "operation": "set", "expected": 300, "seconds": 120},
            {"section": "screen", "operation": "set", "expected": 300, "seconds": 0},
        )
        with patch(
            "dashboard.device_settings.device_request",
            side_effect=lambda actor, operation, **fields: replies.get(
                operation, self.current if operation == "charge_set" else screen,
            ),
        ) as device:
            page = browser.get(url, secure=True)
            settings_html = page.content.split(b"<main", 1)[1]
            tokens = re.findall(rb'name="csrfmiddlewaretoken" value="([^"]+)"', settings_html)
            self.assertEqual(len(tokens), len(submissions))
            for token, data in zip(tokens, submissions, strict=True):
                with self.subTest(data=data):
                    response = browser.post(
                        url, {**data, "csrfmiddlewaretoken": token.decode()},
                        secure=True, headers={"Origin": "https://testserver"},
                    )
                    self.assertEqual(response.status_code, 200)
            self.assertIn(call(operator.pk, "screen_on"), device.call_args_list)
            self.assertIn(call(operator.pk, "set", expected=300, seconds=120), device.call_args_list)
            self.assertIn(call(operator.pk, "charge_set", **self.expected, start=60, stop=70), device.call_args_list)

    def test_operator_and_csrf_are_required(self):
        url = reverse("device_settings")
        data = {**self.expected, "section": "battery", "start": 25, "stop": 40}
        self.assertRedirects(self.client.get(url), "/login/?next=/settings/")
        self.client.force_login(get_user_model().objects.create_user(username="battery-reader"))
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, data).status_code, 403)

        strict = Client(enforce_csrf_checks=True)
        strict.force_login(get_user_model().objects.create_superuser(username="battery-operator"))
        with patch("dashboard.device_settings.device_request") as device:
            self.assertEqual(strict.post(url, data).status_code, 403)
            device.assert_not_called()

    def test_unavailable_backend_and_driver_minimum(self):
        operator = get_user_model().objects.create_superuser(username="battery-operator")
        self.client.force_login(operator)
        url = reverse("device_settings")
        with patch("dashboard.device_settings.device_request", return_value={"error": "unavailable"}):
            self.assertContains(self.client.get(url), "charge limits are unavailable")
        screen = {"current": 300, "screen": "off"}
        with patch("dashboard.device_settings.device_request", side_effect=[self.current, screen]) as device:
            response = self.client.post(url, {**self.expected, "section": "battery", "start": 25, "stop": 30})
            self.assertEqual(device.call_args_list, [call(operator.pk, "charge_read"), call(operator.pk, "read")])
            self.assertContains(response, "greater than or equal to 40")

    def test_apply_sends_live_and_saved_expectations(self):
        operator = get_user_model().objects.create_superuser(username="battery-operator")
        self.client.force_login(operator)
        new = {"start": 25, "stop": 40}
        result = {**self.current, "current": new, "saved": new}
        screen = {"current": 300, "screen": "off"}
        with patch("dashboard.device_settings.device_request", side_effect=[self.current, result, screen]) as device:
            response = self.client.post(reverse("device_settings"), {**self.expected, **new, "section": "battery"})
            self.assertEqual(device.call_args_list, [
                call(operator.pk, "charge_read"), call(operator.pk, "charge_set", **self.expected, **new),
                call(operator.pk, "read"),
            ])
            self.assertContains(response, "Charge limits applied and saved.")
            self.assertContains(response, "25% to 40%")

    def test_one_page_shows_battery_above_screen_and_uses_measured_power(self):
        self.client.force_login(get_user_model().objects.create_superuser(username="settings-operator"))
        screen = {"current": 300, "screen": "off"}
        readings = (
            (0, "battery", "On battery"),
            (1, "adapter", "On adapter"),
            (1, "charging", "Charging"),
            (1, "battery", "On battery"),
            (1, None, "Unavailable"),
        )
        for online, state, source in readings:
            battery = {**self.current, "adapter_online": online, "power_source": state}
            with self.subTest(online=online, state=state), patch(
                "dashboard.device_settings.device_request", side_effect=[battery, screen],
            ):
                page = self.client.get(reverse("device_settings"))
                self.assertContains(page, '<dd class="metric-value">69%</dd>', html=True)
                self.assertContains(page, f'<dd class="metric-value">{source}</dd>', html=True)
                self.assertContains(page, "Automatic timeout")
                self.assertLess(page.content.index(b'id="battery"'), page.content.index(b'id="screen"'))
        self.assertRedirects(self.client.get(reverse("charge_limits")), "/settings/#battery", fetch_redirect_response=False)
        self.assertRedirects(self.client.get(reverse("screen_timeout")), "/settings/#screen", fetch_redirect_response=False)
