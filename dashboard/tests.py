"""Check that the pilot overview stays behind authentication."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from unittest.mock import call, patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse


@override_settings(STATUS_SNAPSHOT_FILE="")
class OverviewTests(TestCase):
    def test_guest_sees_sign_in_without_device_readings(self):
        response = self.client.get(reverse("overview"), follow=True)
        self.assertRedirects(response, "/login/?next=/")
        self.assertContains(response, "Sign in")
        self.assertNotContains(response, "Device status")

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
                "metrics": {"battery_percent": 71, "cpu_temperature_c": 41},
                "services": {"docker": "active", "heartbeat": "active"},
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
                "services": {},
            }), encoding="utf-8")
            with override_settings(STATUS_SNAPSHOT_FILE=str(path)):
                response = self.client.get(reverse("overview"))
        self.assertContains(response, "Stale snapshot")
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
            }), encoding="utf-8")
            with override_settings(STATUS_SNAPSHOT_FILE=str(path)):
                self.assertRedirects(self.client.get(reverse("apps")), "/login/?next=/apps/")
                self.client.force_login(reader)
                self.assertNotContains(self.client.get(reverse("apps")), command)
                self.client.force_login(operator)
                page = self.client.get(reverse("apps"))
                self.assertContains(page, "SSH access")
                self.assertContains(page, command)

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
        guest = self.client.get(reverse("screen_timeout"))
        self.assertRedirects(guest, "/login/?next=/settings/screen/")
        member = get_user_model().objects.create_user(username="ordinary-user")
        self.client.force_login(member)
        self.assertEqual(self.client.get(reverse("screen_timeout")).status_code, 403)
        self.assertEqual(self.client.post(reverse("screen_timeout"), {"operation": "screen_off"}).status_code, 403)

        from django.test import Client
        from unittest.mock import patch
        operator = get_user_model().objects.create_superuser(username="screen-operator")
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(operator)
        with patch("dashboard.device_settings.device_request") as device:
            self.assertEqual(strict.post(reverse("screen_timeout"), {
                "operation": "set", "expected": 300, "seconds": 0,
            }).status_code, 403)
            self.assertEqual(strict.post(reverse("screen_timeout"), {"operation": "screen_on"}).status_code, 403)
            device.assert_not_called()

    def test_display_buttons_send_only_explicit_power_requests(self):
        from unittest.mock import patch
        operator = get_user_model().objects.create_superuser(username="screen-operator")
        self.client.force_login(operator)
        for action in ("on", "off"):
            with self.subTest(action=action), patch(
                "dashboard.device_settings.device_request",
                return_value={"current": 300, "previous": None, "screen": action},
            ) as device:
                page = self.client.post(reverse("screen_timeout"), {"operation": f"screen_{action}"})
                device.assert_called_once_with(operator.pk, f"screen_{action}")
                self.assertContains(page, f"Display turned {action}.")
                self.assertContains(page, "Turn on")
                self.assertContains(page, "Turn off")
                self.assertContains(page, "300 seconds")

    def test_unlimited_and_undo_call_only_the_device_setting(self):
        from unittest.mock import patch
        operator = get_user_model().objects.create_superuser(username="screen-operator")
        self.client.force_login(operator)
        with patch("dashboard.device_settings.device_request", return_value={"current": 0, "previous": 300}) as device:
            response = self.client.post(reverse("screen_timeout"), {"operation": "set", "expected": 300, "seconds": 0})
            device.assert_called_once_with(operator.pk, "set", expected=300, seconds=0)
            self.assertContains(response, "Undo last change (300 seconds)")
        with patch("dashboard.device_settings.device_request", return_value={"current": 300, "previous": 0}) as device:
            response = self.client.post(reverse("screen_timeout"), {"operation": "undo", "expected": 0})
            device.assert_called_once_with(operator.pk, "undo", expected=0, seconds=None)
            self.assertContains(response, "300 seconds")


class ChargeLimitsTests(TestCase):
    current = {
        "current": {"start": 60, "stop": 70}, "saved": {"start": 60, "stop": 70},
        "start_min": 20, "start_max": 95, "stop_min": 40, "stop_max": 100,
        "capacity": 69, "adapter_online": 1, "charge_enabled": 0,
    }
    expected = {"expected_start": 60, "expected_stop": 70, "saved_start": 60, "saved_stop": 70}

    def test_operator_and_csrf_are_required(self):
        url = reverse("charge_limits")
        self.assertRedirects(self.client.get(url), "/login/?next=/settings/battery/")
        self.client.force_login(get_user_model().objects.create_user(username="battery-reader"))
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {**self.expected, "start": 25, "stop": 40}).status_code, 403)

        strict = Client(enforce_csrf_checks=True)
        strict.force_login(get_user_model().objects.create_superuser(username="battery-operator"))
        with patch("dashboard.device_settings.device_request") as device:
            self.assertEqual(strict.post(url, {**self.expected, "start": 25, "stop": 40}).status_code, 403)
            device.assert_not_called()

    def test_unavailable_backend_and_driver_minimum(self):
        operator = get_user_model().objects.create_superuser(username="battery-operator")
        self.client.force_login(operator)
        url = reverse("charge_limits")
        with patch("dashboard.device_settings.device_request", return_value={"error": "unavailable"}):
            self.assertContains(self.client.get(url), "charge limits are unavailable")
        with patch("dashboard.device_settings.device_request", return_value=self.current) as device:
            response = self.client.post(url, {**self.expected, "start": 25, "stop": 30})
            device.assert_called_once_with(operator.pk, "charge_read")
            self.assertContains(response, "greater than or equal to 40")

    def test_apply_sends_live_and_saved_expectations(self):
        operator = get_user_model().objects.create_superuser(username="battery-operator")
        self.client.force_login(operator)
        new = {"start": 25, "stop": 40}
        result = {**self.current, "current": new, "saved": new}
        with patch("dashboard.device_settings.device_request", side_effect=[self.current, result]) as device:
            response = self.client.post(reverse("charge_limits"), {**self.expected, **new})
            self.assertEqual(device.call_args_list, [
                call(operator.pk, "charge_read"), call(operator.pk, "charge_set", **self.expected, **new),
            ])
            self.assertContains(response, "Charge limits applied and saved.")
            self.assertContains(response, "25% to 40%")
