import time

from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import SiteSettings
from delivery import services
from delivery.models import SubscriberAccount
from orders.models import Order


class Command(BaseCommand):
    help = "Delivery loop without Celery/Redis. Ctrl+C to stop."

    def add_arguments(self, parser):
        parser.add_argument("--every", type=int, default=30, help="Seconds between rounds.")
        parser.add_argument("--once", action="store_true", help="Run one round and exit.")

    def handle(self, *args, **options):
        while True:
            config = SiteSettings.load()
            if config.delivery_enabled:
                services.release_warmup()
                services.assign_missing_proxies()
                for order in Order.objects.filter(status__in=services.LIVE_STATUSES).select_related("channel")[:30]:
                    if services.remaining(order) > 0:
                        services.top_up(order)
                for _ in range(config.delivery_concurrency):
                    assignment = services.claim_assignment()
                    if assignment is None:
                        break
                    self.stdout.write(f"assignment {assignment.id}: {services.deliver(assignment.id)}")
            else:
                self.stdout.write("engine disabled (delivery_enabled is off)")
            if options["once"]:
                break
            time.sleep(options["every"])