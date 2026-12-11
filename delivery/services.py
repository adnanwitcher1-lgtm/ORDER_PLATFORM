from django.db import transaction
from django.utils import timezone
from django.db.models import F
from audit.services import log_audit
from core.models import SiteSettings
from orders.models import Order, OrderEvent

from . import login, youtube
from .browser import BrowserSession
from .models import Assignment, DeliveryLog, Proxy, SubscriberAccount, Subscription

# Sirf ye do. TARGET_OBSERVED orders.observations khud set karta hai.
LIVE_STATUSES = (Order.Status.ASSIGNED, Order.Status.MONITORING)


def log(level, scope, message):
    DeliveryLog.objects.create(level=level, scope=scope, message=message[:4000])


def free_proxy():
    for proxy in Proxy.objects.filter(status="active").order_by("?")[:25]:
        if proxy.has_room:
            return proxy
    return None


def remaining(order):
    """Kitne subscribers abhi baqi hain (progress property use karti hai)."""
    progress = order.progress
    return progress.remaining_gap if progress.has_observation else order.requested_increase


def top_up(order):
    """Order ke liye itne queued assignments banao jitne baqi hain."""
    open_slots = remaining(order) - order.delivery_assignments.exclude(status__in=["failed", "skipped"]).count()
    if open_slots <= 0:
        return 0

    used = set(order.delivery_assignments.values_list("account_id", flat=True))
    candidates = (
        SubscriberAccount.objects.filter(status__in=["active", "warming"], subs_today__lt=F("daily_cap"))
        .exclude(id__in=used)
        .exclude(subscriptions__channel=order.channel)
        .order_by("last_used_at", "id")
    )
    created = 0
    for account in candidates[:open_slots]:
        Assignment.objects.create(order=order, account=account)
        created += 1
    return created


def claim_assignment():
    with transaction.atomic():
        assignment = (
            Assignment.objects.select_for_update(skip_locked=True)
            .filter(status="queued", order__status__in=LIVE_STATUSES)
            .order_by("id")
            .first()
        )
        if assignment is None:
            return None
        assignment.status = "running"
        assignment.attempts += 1
        assignment.save(update_fields=["status", "attempts"])
        return assignment


def deliver(assignment_id):
    assignment = Assignment.objects.select_related("order__channel", "account").get(id=assignment_id)
    account = assignment.account
    order = assignment.order

    if order.status not in LIVE_STATUSES:
        assignment.status = "skipped"
        assignment.save(update_fields=["status"])
        return "skipped"

    if account.status in ("suspended", "disabled", "needs_human") or not account.can_work():
        assignment.status = "skipped"
        assignment.save(update_fields=["status"])
        return "skipped"

    if account.proxy is None:
        account.proxy = free_proxy()
        account.save(update_fields=["proxy"])
        if account.proxy is None:
            assignment.status = "skipped"
            assignment.last_error = "no proxy available"
            assignment.save(update_fields=["status", "last_error"])
            return "skipped"

    if account.is_warming:
        with BrowserSession(account.id, account.proxy) as session:
            youtube.warmup(session.page)
        account.last_used_at = timezone.now()
        account.save(update_fields=["last_used_at"])
        assignment.status = "queued"
        assignment.save(update_fields=["status"])
        return "warming"

    try:
        with BrowserSession(account.id, account.proxy) as session:
            state = login.sign_in(session.page, account.email, account.get_password(), account.get_totp())
            if state == "bad_credentials":
                account.status = "needs_human"
                account.save(update_fields=["status"])
                raise RuntimeError("bad credentials")
            if state == "needs_human":
                account.status = "needs_human"
                account.save(update_fields=["status"])
                raise RuntimeError("verification needed (challenge page)")

            session.page.goto(order.channel.url, wait_until="domcontentloaded", timeout=45000)
            youtube.dismiss_consent(session.page)
            result = youtube.subscribe(session.page)

        Subscription.objects.get_or_create(account=account, channel=order.channel)
        account.subs_today += 1
        account.last_used_at = timezone.now()
        account.save(update_fields=["subs_today", "last_used_at"])

        assignment.status = "done"
        assignment.finished_at = timezone.now()
        assignment.save(update_fields=["status", "finished_at"])

        OrderEvent.objects.create(
            order=order, actor=None, action="Subscriber delivered",
            from_status=str(order.status), to_status=str(order.status), note=account.email,
        )
        # aapka monitoring foran naya count le
        Order.objects.filter(pk=order.pk).update(next_check_at=timezone.now())
        log("info", "deliver", f"{account.email} -> {order.order_number} ({result})")
        return "done"

    except Exception as exc:  # noqa: BLE001
        message = str(exc)[:500]
        assignment.last_error = message
        assignment.status = (
            "failed" if assignment.attempts >= SiteSettings.load().delivery_max_attempts else "queued"
        )
        assignment.save(update_fields=["status", "last_error"])

        lowered = message.lower()
        if "bad credentials" in lowered:
            account.status = "needs_human"
        elif "suspended" in lowered or "sign in" in lowered:
            account.status = "suspended"
        account.last_error = message
        account.save(update_fields=["status", "last_error"])

        log("error", "deliver", f"{account.email}: {message}")
        return "failed"


def assign_missing_proxies(limit=50):
    """Bina proxy wale accounts ko free proxy do."""
    fixed = 0
    for account in SubscriberAccount.objects.filter(proxy__isnull=True, status__in=["active", "warming"])[:limit]:
        proxy = free_proxy()
        if proxy is None:
            break
        account.proxy = proxy
        account.save(update_fields=["proxy"])
        fixed += 1
    return fixed


def release_warmup():
    """Warm-up mukammal hone par account ko active kar do."""
    count = SubscriberAccount.objects.filter(
        status="warming", warmup_until__lte=timezone.now()
    ).update(status="active", warmup_until=None)
    return count


def log_action(request, message):
    log_audit(request, message, entity_type="Delivery", entity_label=message[:200])