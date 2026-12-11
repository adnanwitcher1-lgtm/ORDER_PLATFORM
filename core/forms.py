from django import forms

from .models import SiteSettings

DELIVERY_FIELDS = (
    "delivery_enabled",
    "delivery_daily_cap",
    "delivery_concurrency",
    "delivery_max_attempts",
)


class StyledFormMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "input")


class SiteSettingsForm(StyledFormMixin, forms.ModelForm):
    DELIVERY_FIELDS = DELIVERY_FIELDS

    class Meta:
        model = SiteSettings
        fields = [
            "monitoring_interval_minutes", "retry_base_minutes", "max_failures",
            "review_overdue_hours", "drop_alert_percent", "stalled_alert_hours",
            "audit_retention_days", "notification_retention_days",
            "delivery_enabled", "delivery_daily_cap", "delivery_concurrency", "delivery_max_attempts",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in self.DELIVERY_FIELDS:
            field = self.fields.get(name)
            if field is not None:
                field.required = False

    def clean(self):
        cleaned = super().clean()
        for name in self.DELIVERY_FIELDS:
            if cleaned.get(name) in (None, ""):
                model_field = SiteSettings._meta.get_field(name)
                cleaned[name] = (
                    getattr(self.instance, name) if self.instance.pk else model_field.get_default()
                )
        return cleaned