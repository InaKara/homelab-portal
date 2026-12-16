"""Entry points for the local web interface."""

from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from dashboard.views import apps, overview, services


urlpatterns = [
    path("", overview, name="overview"),
    path("services/", services, name="services"),
    path("apps/", apps, name="apps"),
    path("login/", LoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
]
