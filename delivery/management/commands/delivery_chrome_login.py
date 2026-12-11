"""Asli Chrome kholta hai (bina automation ke), haath se login, phir verify."""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from delivery import chromeattach
from delivery.models import SubscriberAccount

SIGNED_OUT = (
    "a[href*='accounts.google.com/ServiceLogin']",
    "ytd-button-renderer a[href*='ServiceLogin']",
)

class Command(BaseCommand):
    help = "delivery_chrome_login ACCOUNT_ID"

    def add_arguments(self, parser):
        parser.add_argument("account_id", type=int)

    def handle(self, *args, **options):
        try:
            account = SubscriberAccount.objects.select_related("proxy").get(pk=options["account_id"])
        except SubscriberAccount.DoesNotExist:
            raise CommandError("Account nahi mila.")

        port = 9222 + (account.id % 200)
        profile = f"{settings.DELIVERY_PROFILES_DIR}/acc-{account.id}"

        proxy = account.proxy
        if proxy is None:
            self.stdout.write(self.style.WARNING(
                "Is account par proxy nahi hai - ghar ke IP se login hoga."
            ))
        else:
            self.stdout.write(self.style.WARNING(f"Proxy: {proxy}"))
            if proxy.username:
                self.stdout.write(self.style.WARNING(
                    f"Chrome proxy login maange to ye daalo -> user: {proxy.username}  pass: {proxy.get_password()}"
                ))

        self.stdout.write(self.style.WARNING(
            "Chrome khul raha hai. Ismein login karo: email, password, captcha/phone jo bhi aaye."
        ))
        if not chromeattach.port_open(port):
            chromeattach.launch(profile, port, proxy=proxy)

        if not chromeattach.wait_port(port, 35):
            self.stdout.write(self.style.ERROR("Chrome ka debugging port khula hi nahi."))
            detail = chromeattach.log_text(profile)
            if detail:
                self.stdout.write(detail)
            self.stdout.write(self.style.WARNING(
                "Sab Chrome windows band karke dobara chalao."
            ))
            return

        input("Login mukammal kar ke ENTER dabao... ")

        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else context.new_page()
            page.goto("https://www.youtube.com/", wait_until="domcontentloaded", timeout=90_000)
            page.wait_for_timeout(4000)

            signed_out = any(page.locator(x).first.count() for x in SIGNED_OUT)
            browser.close()

        if signed_out:
            self.stdout.write(self.style.ERROR("YouTube par signed out — login poora nahi hua."))
            return

        account.status = "active"
        account.last_error = ""
        account.save(update_fields=["status", "last_error"])
        self.stdout.write(self.style.SUCCESS("Login confirm, profile save ho gaya."))
