from celery import shared_task
from django.utils import timezone

from core.models import SiteSettings
from orders.models import Order

from . import services


@shared_task
def dispatch_tick():
    config = SiteSettings.load()
    if not config.delivery_enabled:
        return "disabled"

    services.release_warmup()
    services.assign_missing_proxies()

    live_orders = (
        Order.objects.filter(status__in=services.LIVE_STATUSES)
        .select_related("channel")[:30]
    )
    for order in live_orders:
        if services.remaining(order) > 0:
            services.top_up(order)

    for _ in range(config.delivery_concurrency):
        assignment = services.claim_assignment()
        if assignment is None:
            break
        deliver_one.delay(assignment.id)

    return f"dispatched (concurrency {config.delivery_concurrency})"


@shared_task(bind=True, max_retries=0)
def deliver_one(self, assignment_id):
    return services.deliver(assignment_id)