from django.contrib import admin

from .models import WithingsConnection


@admin.register(WithingsConnection)
class WithingsConnectionAdmin(admin.ModelAdmin):
    list_display = ("user", "withings_user_id", "scope", "expires_at", "updated_at")
    # Hide raw tokens from the admin list/detail; they are credentials.
    exclude = ("access_token", "refresh_token")


from .models import WithingsNotification  # noqa: E402


@admin.register(WithingsNotification)
class WithingsNotificationAdmin(admin.ModelAdmin):
    list_display = ("userid", "appli", "startdate", "enddate", "received_at")
