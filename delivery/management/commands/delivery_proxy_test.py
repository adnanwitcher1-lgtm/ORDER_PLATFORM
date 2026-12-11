import urllib3
import requests
from django.core.management.base import BaseCommand

from delivery.models import Proxy

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class Command(BaseCommand):
    help = "Sab proxies test karta hai (dead bhi). Pass hone par active."

    def handle(self, *args, **options):
        for proxy in Proxy.objects.exclude(status="disabled")[:60]:
            if proxy.username:
                url = (
                    f"{proxy.protocol}://{proxy.username}:{proxy.get_password()}"
                    f"@{proxy.host}:{proxy.port}"
                )
            else:
                url = f"{proxy.protocol}://{proxy.host}:{proxy.port}"
            try:
                res = requests.get(
                    "https://api.ipify.org?format=json",
                    proxies={"http": url, "https": url},
                    timeout=20,
                    verify=False,
                )
                yt = requests.get(
                    "https://www.youtube.com/",
                    proxies={"http": url, "https": url},
                    timeout=25,
                    verify=False,
                )
                if yt.status_code != 200:
                    Proxy.objects.filter(pk=proxy.pk).update(status="dead")
                    self.stdout.write(self.style.ERROR(f"{proxy}: youtube {yt.status_code}"))
                    continue
                Proxy.objects.filter(pk=proxy.pk).update(status="active")
                self.stdout.write(self.style.SUCCESS(f"{proxy}: {res.json().get('ip')} yt OK"))
            except Exception as exc:
                Proxy.objects.filter(pk=proxy.pk).update(status="dead")
                self.stdout.write(self.style.ERROR(f"{proxy}: FAIL {str(exc)[:80]}"))
