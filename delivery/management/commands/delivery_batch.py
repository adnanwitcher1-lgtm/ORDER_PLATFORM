"""Ek command, browsers ek ke baad ek. Har account par poora action set."""
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from delivery import login, youtube, youtube_actions
from delivery.browser import BrowserSession
from delivery.models import SubscriberAccount

REAL_RESULTS = ("subscribe:subscribed", "like:liked", "watch:watched", "comment[")


class Command(BaseCommand):
    help = "delivery_batch --channel URL --accounts N [--mode M] [--duration S] [--source videos|shorts|auto]"

    def add_arguments(self, parser):
        parser.add_argument("--channel", action="append", required=True, help="Bar bar diya ja sakta hai")
        parser.add_argument("--accounts", type=int, default=1)
        parser.add_argument("--account", type=int, action="append", default=[])
        parser.add_argument("--mode", choices=["subscribe", "watch_subscribe", "like_subscribe", "full"], default="subscribe")
        parser.add_argument("--duration", type=int, default=30)
        parser.add_argument("--source", choices=["videos", "shorts", "auto"], default="videos")
        parser.add_argument("--videos", type=int, default=1)
        parser.add_argument("--comment", action="store_true")
        parser.add_argument("--headful", action="store_true")
        parser.add_argument("--pause", type=int, default=20, help="Accounts ke darmiyan seconds")
        parser.add_argument("--attach", action="store_true", help="Chal rahi Chrome window se attach")
        parser.add_argument("--allow-partial", action="store_true", help="Subscribe fail hone par bhi aage barho")

    def handle(self, *args, **options):
        if options["account"]:
            accounts = list(SubscriberAccount.objects.select_related("proxy").filter(pk__in=options["account"]))
        else:
            accounts = list(
                SubscriberAccount.objects.select_related("proxy")
                .filter(status__in=["active", "warming"]).exclude(proxy=None)
                .order_by("last_used_at", "id")[: options["accounts"]]
            )
        if not accounts:
            raise CommandError("Koi usable account nahi mila.")

        for index, account in enumerate(accounts, start=1):
            self.stdout.write(f"--- browser {index}/{len(accounts)}: {account.email}")

            for channel in options["channel"]:
                try:
                    attach = 9222 + (account.id % 200) if options["attach"] else None
                    with BrowserSession(account.id, account.proxy, headless=not options["headful"], attach_port=attach) as session:
                        page = session.page
                        state = login.sign_in(page, account.email, account.get_password(), account.get_totp())
                        self.stdout.write("  login: " + state)
                        if state != "ok":
                            account.status = "needs_human"
                            account.last_error = f"login: {state}"
                            account.last_used_at = timezone.now()
                            account.save(update_fields=["status", "last_error", "last_used_at"])
                            break

                        page.goto(channel, wait_until="commit", timeout=90_000)
                        page.wait_for_load_state("domcontentloaded", timeout=90_000)
                        youtube.dismiss_consent(page)

                        results = list(youtube_actions.engage(
                            page, channel, options["mode"], options["duration"],
                            options["source"], max(1, options["videos"]), options["comment"],
                            account=account,
                        ))
                        for line in results:
                            self.stdout.write("  " + line)

                        sub_failed = any(x.startswith("subscribe:fail") for x in results)
                        if sub_failed and not options["allow_partial"]:
                            account.status = "needs_human"
                            account.last_error = next(x for x in results if x.startswith("subscribe:fail"))[:200]
                            account.last_used_at = timezone.now()
                            account.save(update_fields=["status", "last_error", "last_used_at"])
                            shot = Path(settings.DELIVERY_PROFILES_DIR) / f"acc-{account.id}-batch.png"
                            try:
                                page.screenshot(path=str(shot))
                            except Exception:
                                pass
                            self.stdout.write(self.style.WARNING("  aage nahi barha (subscribe fail) — --allow-partial se bypass"))
                            self.stdout.write(self.style.WARNING(f"  shot: {shot}"))
                            continue

                        if any((("fail" in x or "missing" in x or "no videos" in x) and not x.startswith("comment:skip")) for x in results):
                            shot = Path(settings.DELIVERY_PROFILES_DIR) / f"acc-{account.id}-batch.png"
                            page.screenshot(path=str(shot))
                            self.stdout.write(self.style.WARNING(f"  current url: {page.url}"))
                            self.stdout.write(self.style.WARNING(f"  shot: {shot}"))

                        if not any(x.startswith(REAL_RESULTS) for x in results):
                            self.stdout.write(self.style.WARNING("  kuch naya deliver nahi hua (sab already/skip)"))

                    account.last_used_at = timezone.now()
                    account.save(update_fields=["last_used_at"])
                except Exception as exc:
                    self.stdout.write(self.style.ERROR("  fail: " + str(exc)[:120]))

            if index < len(accounts):
                time.sleep(options["pause"])