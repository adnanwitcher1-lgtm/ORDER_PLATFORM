from django.contrib import admin

from .models import Assignment, DeliveryLog, Proxy, SubscriberAccount, Subscription


@admin.register(Proxy)
class ProxyAdmin(admin.ModelAdmin):
    list_display = ("label", "host", "port", "country", "timezone", "protocol", "status", "max_accounts")
    list_filter = ("status", "protocol", "country")


@admin.register(SubscriberAccount)
class SubscriberAccountAdmin(admin.ModelAdmin):
    list_display = ("email", "status", "proxy", "subs_today", "daily_cap", "last_used_at")
    list_filter = ("status",)
    search_fields = ("email",)
    readonly_fields = ("subs_today", "day_key", "last_used_at", "last_error", "created_at")


@admin.register(Assignment)
class AssignmentAdmin(admin.ModelAdmin):
    list_display = ("id", "order", "account", "status", "attempts", "created_at")
    list_filter = ("status",)
    readonly_fields = ("created_at", "finished_at")


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("account", "channel", "order", "created_at")


@admin.register(DeliveryLog)
class DeliveryLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "level", "scope", "message")
    list_filter = ("level",)