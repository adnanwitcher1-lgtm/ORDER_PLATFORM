from django.conf import settings
from django.db import models
from django.utils import timezone

from googleaccounts.crypto import decrypt_token, encrypt_token


class Proxy(models.Model):
    PROTOCOLS = [("http", "HTTP"), ("https", "HTTPS"), ("socks5", "SOCKS5")]
    STATUSES = [("active", "Active"), ("dead", "Dead"), ("disabled", "Disabled")]

    label = models.CharField(max_length=120, blank=True)
    protocol = models.CharField(max_length=10, choices=PROTOCOLS, default="http")
    host = models.CharField(max_length=190)
    port = models.PositiveIntegerField()
    country = models.CharField(max_length=2, blank=True, db_index=True)
    timezone = models.CharField(max_length=40, blank=True)
    username = models.CharField(max_length=190, blank=True)
    password_enc = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=STATUSES, default="active", db_index=True)
    max_accounts = models.PositiveSmallIntegerField(default=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        verbose_name_plural = "Proxies"

    def __str__(self):
        return f"{self.host}:{self.port}" + (f" [{self.country}]" if self.country else "")

    def set_password(self, value):
        self.password_enc = encrypt_token(value) if value else ""

    def get_password(self):
        return decrypt_token(self.password_enc) if self.password_enc else ""

    @property
    def used(self):
        return self.accounts.filter(status__in=["active", "warming"]).count()

    @property
    def has_room(self):
        return self.used < self.max_accounts


class SubscriberAccount(models.Model):
    """YouTube par subscribe karne wala Gmail account (GoogleAccountConnection = OAuth, alag cheez)."""

    STATUSES = [
        ("active", "Active"),
        ("warming", "Warming up"),
        ("needs_human", "Needs human"),
        ("suspended", "Suspended"),
        ("disabled", "Disabled"),
    ]

    email = models.EmailField(unique=True)
    password_enc = models.TextField()
    totp_seed_enc = models.TextField(blank=True)
    proxy = models.ForeignKey(Proxy, null=True, blank=True, on_delete=models.SET_NULL, related_name="accounts")
    status = models.CharField(max_length=12, choices=STATUSES, default="warming", db_index=True)
    warmup_until = models.DateTimeField(null=True, blank=True)
    daily_cap = models.PositiveSmallIntegerField(default=60)
    subs_today = models.PositiveSmallIntegerField(default=0)
    day_key = models.CharField(max_length=10, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        verbose_name = "Subscriber account"

    def __str__(self):
        return self.email

    def set_password(self, value):
        self.password_enc = encrypt_token(value)

    def get_password(self):
        return decrypt_token(self.password_enc)

    def set_totp(self, value):
        self.totp_seed_enc = encrypt_token(value) if value else ""

    def get_totp(self):
        return decrypt_token(self.totp_seed_enc) if self.totp_seed_enc else ""

    def roll_day(self):
        today = timezone.localdate().isoformat()
        if self.day_key != today:
            self.subs_today = 0
            self.day_key = today
            self.save(update_fields=["subs_today", "day_key"])

    def can_work(self):
        self.roll_day()
        return self.status in ("active", "warming") and self.subs_today < self.daily_cap

    @property
    def is_warming(self):
        return bool(self.warmup_until and self.warmup_until > timezone.now())


class Assignment(models.Model):
    STATUSES = [
        ("queued", "Queued"),
        ("running", "Running"),
        ("done", "Done"),
        ("failed", "Failed"),
        ("skipped", "Skipped"),
    ]

    order = models.ForeignKey("orders.Order", on_delete=models.CASCADE, related_name="delivery_assignments")
    account = models.ForeignKey(SubscriberAccount, on_delete=models.CASCADE, related_name="assignments")
    status = models.CharField(max_length=10, choices=STATUSES, default="queued", db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [("order", "account")]
        indexes = [models.Index(fields=["status", "id"])]

    def __str__(self):
        return f"{self.order_id} / {self.account_id} / {self.status}"


class Subscription(models.Model):
    account = models.ForeignKey(SubscriberAccount, on_delete=models.CASCADE, related_name="subscriptions")
    channel = models.ForeignKey("ytchannels.Channel", on_delete=models.CASCADE, related_name="deliveries")
    order = models.ForeignKey("orders.Order", null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("account", "channel")]


class DeliveryLog(models.Model):
    LEVELS = [("info", "Info"), ("warn", "Warning"), ("error", "Error")]

    level = models.CharField(max_length=8, choices=LEVELS, default="info")
    scope = models.CharField(max_length=40, blank=True)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"{self.level}: {self.message[:60]}"
class QuickCampaign(models.Model):
    STATUSES = [("running", "Running"), ("done", "Done"), ("cancelled", "Cancelled")]

    channel_url = models.URLField(max_length=300)
    channel_title = models.CharField(max_length=200, blank=True)
    channel_id = models.CharField(max_length=40, blank=True)
    baseline_subs = models.PositiveIntegerField(default=0)
    target_count = models.PositiveSmallIntegerField()
    do_like = models.BooleanField(default=True)
    do_watch = models.BooleanField(default=True)
    video_limit = models.PositiveSmallIntegerField(default=3)
    mode = models.CharField(max_length=20, default="subscribe")
    duration_seconds = models.PositiveSmallIntegerField(default=30)
    source = models.CharField(max_length=10, default="videos")
    do_comment = models.BooleanField(default=False)
    sequential = models.BooleanField(default=True)
    done_count = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(max_length=10, choices=STATUSES, default="running", db_index=True)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]

    @property
    def expected_subs(self):
        return self.baseline_subs + self.done_count


class QuickJob(models.Model):
    STATUSES = [("queued", "Queued"), ("running", "Running"), ("done", "Done"), ("failed", "Failed")]

    account = models.ForeignKey(SubscriberAccount, on_delete=models.CASCADE, related_name="quick_jobs")
    campaign = models.ForeignKey("QuickCampaign", null=True, blank=True, on_delete=models.CASCADE, related_name="jobs")
    channel_url = models.URLField(max_length=300)
    status = models.CharField(max_length=10, choices=STATUSES, default="queued", db_index=True)
    result = models.CharField(max_length=600, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]

class CommentTemplate(models.Model):
    text = models.CharField(max_length=300, unique=True)
    language = models.CharField(max_length=5, default="ur")
    active = models.BooleanField(default=True)
    used_count = models.PositiveIntegerField(default=0)
    last_used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["used_count", "-id"]

    def __str__(self):
        return self.text[:60]
class PostedComment(models.Model):
    account = models.ForeignKey(SubscriberAccount, on_delete=models.CASCADE, related_name="posted_comments")
    video_id = models.CharField(max_length=20, db_index=True)
    channel_url = models.URLField(max_length=300, blank=True)
    text = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("account", "video_id")]
        ordering = ["-id"]

    def __str__(self):
        return f"{self.account_id} / {self.video_id}"