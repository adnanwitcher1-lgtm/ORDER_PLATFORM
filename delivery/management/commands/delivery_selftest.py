"""Ek account ka proxy IP, login aur (agar channel diya ho) subscribe test karta hai."""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from delivery import login, youtube
from delivery.browser import BrowserSession
from delivery.models import SubscriberAccount
from delivery.net import read_ip


class Command(BaseCommand):
    help = "delivery_selftest ACCOUNT_ID [--channel URL] [--headful]"

    def add_arguments(self, parser):
        parser.add_argument("account_id", type=int)
        parser.add_argument("--channel", default="", help="YouTube channel URL to test a subscribe on.")
        parser.add_argument("--headful", action="store_true", help="Show the browser window.")

    def handle(self, *args, **options):
        account_id = options["account_id"]
        try:
            account = SubscriberAccount.objects.select_related("proxy").get(pk=account_id)
        except SubscriberAccount.DoesNotExist:
            raise CommandError(f"Account {account_id} not found. Use delivery_add_account first.")
        if account.proxy is None:
            raise CommandError("This account has no proxy. Assign one first.")

        email, password, totp = account.email, account.get_password(), account.get_totp()
        state, shot = "browser_error", None

        try:
            with BrowserSession(account_id, account.proxy, headless=not options["headful"]) as session:
                page = session.page
                self.stdout.write(self.style.SUCCESS(f"Proxy IP: {read_ip(page)}"))

                state = login.sign_in(page, email, password, totp)
                self.stdout.write(f"Login: {state}")

                if state == "ok" and options["channel"]:
                    page.goto(options["channel"], wait_until="domcontentloaded", timeout=45000)
                    youtube.dismiss_consent(page)
                    try:
                        self.stdout.write(self.style.SUCCESS(f"Subscribe: {youtube.subscribe(page)}"))
                    except Exception as exc:
                        shot = Path(settings.DELIVERY_PROFILES_DIR) / f"acc-{account_id}-subscribe.png"
                        page.screenshot(path=str(shot))
                        self.stdout.write(self.style.ERROR(f"Subscribe failed: {exc}"))
                        self.stdout.write(self.style.WARNING(f"URL: {page.url}"))
                        input("Window dekhein, phir ENTER dabayein...")

                elif state != "ok":
                    shot = Path(settings.DELIVERY_PROFILES_DIR) / f"acc-{account_id}-login-{state}.png"
                    page.screenshot(path=str(shot))
                    self.stdout.write(self.style.WARNING(f"URL: {page.url}"))
                    try:
                        body = page.inner_text("body")[:600].replace("\n", " | ")
                    except Exception:
                        body = "(body nahi parh saka)"
                    self.stdout.write(self.style.WARNING(f"Body: {body}"))
                    input("Window dekhein, phir ENTER dabayein...")
        finally:
            if state == "ok":
                account.status = "active"
                account.last_error = ""
                account.save(update_fields=["status", "last_error"])
            elif state in ("bad_credentials", "needs_human"):
                account.status = "needs_human"
                account.last_error = f"selftest login: {state}"
                account.save(update_fields=["status", "last_error"])
            if shot:
                self.stdout.write(self.style.WARNING(f"Screenshot: {shot}"))