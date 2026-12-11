from django.core.management.base import BaseCommand, CommandError

from delivery.models import Proxy


class Command(BaseCommand):
    help = "Add one proxy: host:port[:username:password]"

    def add_arguments(self, parser):
        parser.add_argument("spec", help="host:port[:username:password]")
        parser.add_argument("--max", type=int, default=2, help="Max accounts on this proxy.")
        parser.add_argument("--country", default="", help="ISO-2, e.g. US")
        parser.add_argument("--timezone", default="", help="IANA, e.g. America/Los_Angeles")

    def handle(self, *args, **options):
        parts = options["spec"].split(":")
        if len(parts) < 2:
            raise CommandError("Format: host:port[:username:password]  e.g. gate.example.com:7000:user:pass")
        if not parts[1].isdigit():
            raise CommandError(f"Port must be a number, got '{parts[1]}'.")

        proxy = Proxy(
            host=parts[0],
            port=int(parts[1]),
            max_accounts=options["max"],
            country=options["country"].upper(),
            timezone=options["timezone"],
        )
        if len(parts) > 2:
            proxy.username = parts[2]
        if len(parts) > 3:
            proxy.set_password(parts[3])
        proxy.save()
        self.stdout.write(self.style.SUCCESS(f"Proxy {proxy} added (id {proxy.pk})."))