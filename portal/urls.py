"""Entry points for the local web interface."""

from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from dashboard.views import apps, events, overview, services
from dashboard.history import history, logs
from dashboard.device_settings import device_settings
from dashboard.user_input import user_input
from dashboard.project import configuration, documentation


urlpatterns = [
    path("", overview, name="overview"),
    path("history/", history, name="history"),
    path("events/logs/", logs, name="logs"),
    path("services/", services, name="services"),
    path("apps/", apps, name="apps"),
    path("docs/", documentation, name="documentation"),
    path("docs/<path:name>", documentation, name="document"),
    path("configuration/", configuration, name="configuration"),
    path("events/", events, name="events"),
    path("requests/<str:identifier>/", user_input, name="user_input"),
    path("settings/", device_settings, name="device_settings"),
    path("settings/screen/", device_settings, {"legacy_section": "screen"}, name="screen_timeout"),
    path("settings/battery/", device_settings, {"legacy_section": "battery"}, name="charge_limits"),
    path("login/", LoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
]
