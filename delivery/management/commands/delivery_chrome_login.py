"""Asli Chrome kholta hai (bina automation ke), haath se login, phir verify."""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from delivery import chromeattach
from delivery.models import SubscriberAccount

LOGIN_URL = "https://accounts.google.com/"
AUTH_COOKIES = {"SID", "SAPISID", "APISID", "HSID", "SSID",
                "__Secure-1PSID", "__Secure-3PSID"}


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

        if not chromeattach.port_open(port):
            self.stdout.write(self.style.WARNING("Chrome khul raha hai."))
            chromeattach.launch(profile, port, proxy=proxy)

        if not chromeattach.wait_port(port, 35):
            self.stdout.write(self.style.ERROR("Chrome ka debugging port khula hi nahi."))
            detail = chromeattach.log_text(profile)
            if detail:
                self.stdout.write(detail)
            self.stdout.write(self.style.WARNING("Sab Chrome windows band karke dobara chalao."))
            return

        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else context.new_page()

            # attach hua ho tab bhi login page par le jao
            if "accounts.google.com" not in page.url:
                try:
                    page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=90_000)
                except Exception as exc:
                    self.stdout.write(self.style.ERROR(f"Login page khula hi nahi: {exc}"))
                    self.stdout.write(chromeattach.log_text(profile))
                    browser.close()
                    return

            self.stdout.write(self.style.WARNING(
                "VNC mein login poora karo (email, password, captcha/phone). "
                "myaccount.google.com khul jaye tab hi ENTER dabao."
            ))
            input("Login mukammal kar ke ENTER dabao... ")

            cookies = context.cookies()
            signed_in = any(
                c["name"] in AUTH_COOKIES and c["domain"].endswith("google.com")
                for c in cookies
            )
            browser.close()

        if not signed_in:
            self.stdout.write(self.style.ERROR("Auth cookie nahi mili - login poora nahi hua."))
            account.status = "needs_human"
            account.last_error = "login incomplete (no auth cookie)"
            account.save(update_fields=["status", "last_error"])
            return

        account.status = "active"
        account.last_error = ""
        account.save(update_fields=["status", "last_error"])
        self.stdout.write(self.style.SUCCESS("Login confirm (auth cookie mil gayi), profile save ho gaya."))
        chromeattach.kill_profile(profile)
