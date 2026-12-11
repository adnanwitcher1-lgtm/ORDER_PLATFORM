import threading
import time

from django.db import close_old_connections, connection

from . import chromeattach
from .models import SubscriberAccount

_lock = threading.Lock()
_states = {}
SESSION = ("SID", "SAPISID", "__Secure-1PSID", "__Secure-3PSID", "HSID", "SSID")
WAIT = 600


def state(account_id):
    return _states.get(account_id)


def states():
    return dict(_states)


def start(account_id, base_dir):
    with _lock:
        if _states.get(account_id) in ("starting", "waiting"):
            return False
        _states[account_id] = "starting"
    threading.Thread(target=_run, args=(account_id, base_dir), daemon=True).start()
    return True


def _run(account_id, base_dir):
    close_old_connections()
    account = SubscriberAccount.objects.select_related("proxy").get(pk=account_id)
    port = 9222 + (account_id % 200)
    profile = f"{base_dir}/acc-{account_id}"
    proc = None
    ok = False

    try:
        if not chromeattach.port_open(port):
            proc = chromeattach.launch(profile, port, proxy=account.proxy)
        if not chromeattach.wait_port(port):
            _states[account_id] = "failed"
            SubscriberAccount.objects.filter(pk=account_id).update(
                status="needs_human", last_error="chrome login: port nahi khula")
            return

        _states[account_id] = "waiting"

        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            context = browser.contexts[0]
            deadline = time.time() + WAIT
            while time.time() < deadline:
                try:
                    names = {cookie["name"] for cookie in context.cookies()}
                except Exception:
                    break
                if any(name in names for name in SESSION):
                    ok = True
                    break
                time.sleep(2)
            browser.close()

        if ok:
            SubscriberAccount.objects.filter(pk=account_id).update(status="active", last_error="")
            _states[account_id] = "done"
        else:
            SubscriberAccount.objects.filter(pk=account_id).update(
                status="needs_human", last_error="chrome login: timeout")
            _states[account_id] = "failed"
    except Exception as exc:
        SubscriberAccount.objects.filter(pk=account_id).update(
            status="needs_human", last_error=f"chrome login: {str(exc)[:150]}")
        _states[account_id] = "failed"
    finally:
        chromeattach.kill(proc)
        time.sleep(1.5)
        try:
            chromeattach._clear_locks(profile)
        except Exception:
            pass
        connection.close()
