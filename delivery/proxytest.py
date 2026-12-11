import threading

import requests
from django.db import close_old_connections, connection

from .models import DeliveryLog, Proxy

_running = False
_lock = threading.Lock()


def running():
    return _running


def start():
    global _running
    with _lock:
        if _running:
            return False
        _running = True
    threading.Thread(target=_run, daemon=True).start()
    return True


def _run():
    global _running
    try:
        for proxy in Proxy.objects.filter(status="active")[:60]:
            close_old_connections()
            url = f"{proxy.protocol}://{proxy.host}:{proxy.port}"
            auth = (proxy.username, proxy.get_password()) if proxy.username else None
            try:
                res = requests.get(
                    "https://api.ipify.org?format=json",
                    proxies={"http": url, "https": url}, auth=auth, timeout=15,
                )
                ip = res.json().get("ip", "?")
                DeliveryLog.objects.create(level="info", scope="proxy", message=f"{proxy} OK {ip}")
            except Exception as exc:
                Proxy.objects.filter(pk=proxy.pk).update(status="dead")
                DeliveryLog.objects.create(
                    level="error", scope="proxy", message=f"{proxy} FAIL {str(exc)[:80]}"
                )
    finally:
        _running = False
        connection.close()
