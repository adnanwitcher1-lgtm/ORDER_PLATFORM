from django.core.management.base import BaseCommand
from django.utils import timezone

from delivery.models import SubscriberAccount


class Command(BaseCommand):
    help = "Add one subscriber account for testing: email:password[:totp]"

    def add_arguments(self, parser):
        parser.add_argument("spec")
        parser.add_argument("--no-warmup", action="store_true")
        parser.add_argument("--proxy", type=int)

    def handle(self, *args, **options):
        parts = options["spec"].split(":")
        account = SubscriberAccount(
            email=parts[0].lower(),
            status="active" if options["no_warmup"] else "warming",
            warmup_until=None if options["no_warmup"] else timezone.now() + timezone.timedelta(hours=48),
            proxy_id=options["proxy"],
        )
        account.set_password(parts[1])
        account.set_totp(parts[2] if len(parts) > 2 else "")
        account.save()
        self.stdout.write(self.style.SUCCESS(f"Account {account.email} added (id {account.pk})."))