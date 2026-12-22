from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from .withings import client


class WithingsConnection(models.Model):
    """
    One row per Django user who has linked a Withings account.

    We store tokens so we can call the Withings API on the user's behalf later
    without making them log in again.
    NOTE: tokens are plain text here for the prototype. In production, encrypt
    them at rest (e.g. django-fernet-fields / a KMS) - they are credentials.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="withings"
    )
    withings_user_id = models.CharField(max_length=64)
    access_token = models.TextField()
    refresh_token = models.TextField()
    scope = models.CharField(max_length=255, blank=True)
    expires_at = models.DateTimeField()  # when access_token stops working
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user} <-> Withings {self.withings_user_id}"

    @property
    def is_expired(self) -> bool:
        # 60s safety margin so we never send a token that dies in flight
        return timezone.now() >= self.expires_at - timedelta(seconds=60)

    def update_from_token_body(self, body: dict) -> None:
        """Store a token response body from Withings (initial or refreshed)."""
        self.withings_user_id = str(body.get("userid", self.withings_user_id))
        self.access_token = body["access_token"]
        self.refresh_token = body["refresh_token"]  # always replace the old one
        self.scope = body.get("scope", "")
        self.expires_at = timezone.now() + timedelta(seconds=int(body["expires_in"]))
        self.save()

    def get_valid_access_token(self) -> str:
        """Return a usable access token, refreshing (and saving the NEW refresh token) if needed."""
        if self.is_expired:
            self.update_from_token_body(client.refresh_tokens(self.refresh_token))
        return self.access_token


class WithingsNotification(models.Model):
    """A webhook push from Withings: "user X has new data of category `appli`"."""

    userid = models.CharField(max_length=64, db_index=True)
    appli = models.IntegerField()
    startdate = models.BigIntegerField(null=True, blank=True)
    enddate = models.BigIntegerField(null=True, blank=True)
    raw = models.JSONField(default=dict)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at"]
