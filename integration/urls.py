from django.urls import path

from . import views

urlpatterns = [
    # Site root: dashboard AND the OAuth redirect target registered with Withings.
    path("", views.home, name="home"),
    path("withings/connect/", views.withings_connect, name="withings_connect"),
    path("withings/refresh/", views.withings_refresh, name="withings_refresh"),
    path("withings/disconnect/", views.withings_disconnect, name="withings_disconnect"),
    path("withings/data/", views.withings_data, name="withings_data"),
    path("withings/subscribe/", views.withings_subscribe, name="withings_subscribe"),
    path("withings/unsubscribe/", views.withings_unsubscribe, name="withings_unsubscribe"),
    path("withings/subscription/update/", views.withings_update_subscription, name="withings_update_subscription"),
    path("withings/intraday/", views.withings_intraday, name="withings_intraday"),
    path("withings/sleep-detail/", views.withings_sleep_detail, name="withings_sleep_detail"),
    path("withings/ecg/", views.withings_heart_signal, name="withings_heart_signal"),
    path("withings/stethoscope/", views.withings_stetho_signal, name="withings_stetho_signal"),
    path("withings/webhook/", views.withings_webhook, name="withings_webhook"),
]
