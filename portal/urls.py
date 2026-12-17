"""Entry points for the local web interface."""

from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from dashboard.views import apps, events, overview, services
from dashboard.device_settings import charge_limits, screen_timeout


urlpatterns = [
    path("", overview, name="overview"),
    path("services/", services, name="services"),
    path("apps/", apps, name="apps"),
    path("events/", events, name="events"),
    path("settings/screen/", screen_timeout, name="screen_timeout"),
    path("settings/battery/", charge_limits, name="charge_limits"),
    path("login/", LoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
]
