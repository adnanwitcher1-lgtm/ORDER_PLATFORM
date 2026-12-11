import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from django.db import close_old_connections, connection
from django.db.models import F
from django.utils import timezone

from . import login, youtube, youtube_actions
from .browser import BrowserSession
from . import net
from .human import pause
from .models import DeliveryLog, Proxy, QuickCampaign, QuickJob

SIGNED_OUT = (
    "a[href*='accounts.google.com/ServiceLogin']",
    "ytd-button-renderer a[href*='ServiceLogin']",
)


def _signed_out(page):
    try:
        return any(page.locator(x).first.count() for x in SIGNED_OUT)
    except Exception:
        return False


_lock = threading.Lock()
_running = False
_account_locks = {}
_account_guard = threading.Lock()

LAUNCH_ERRORS = ("target page", "context or browser", "has been closed", "failed to launch")


def is_running():
    return _running


def _account_lock(account_id):
    with _account_guard:
        return _account_locks.setdefault(account_id, threading.Lock())


def start(workers=3):
    global _running
    with _lock:
        if _running:
            return False
        _running = True
    QuickJob.objects.filter(
        status="running", created_at__lt=timezone.now() - timedelta(minutes=30)
    ).update(status="queued")
    threading.Thread(target=_drain, args=(workers,), daemon=True).start()
    return True


def _drain(workers):
    global _running
    try:
        if QuickCampaign.objects.filter(status="running", sequential=True).exists():
            workers = 1
        while True:
            rows = list(
                QuickJob.objects.filter(status="queued").order_by("id").values_list("id", "account_id")[: workers * 5]
            )
            if not rows:
                break

            groups = {}
            for job_id, account_id in rows:
                groups.setdefault(account_id, []).append(job_id)

            picked = list(groups.values())[:workers]
            flat = [job_id for group in picked for job_id in group]
            QuickJob.objects.filter(id__in=flat).update(status="running")

            with ThreadPoolExecutor(max_workers=len(picked)) as pool:
                list(pool.map(_run_group, picked))
    finally:
        _running = False
        connection.close()


def _run_group(job_ids):
    for job_id in job_ids:
        _work(job_id)


def _work(job_id):
    close_old_connections()
    job = QuickJob.objects.select_related("account__proxy", "campaign").get(id=job_id)
    account = job.account
    campaign = job.campaign
    result = error = ""

    try:
        if account.proxy is None:
            raise RuntimeError("no proxy assigned")
        if account.status not in ("active", "warming"):
            raise RuntimeError(f"account is {account.status}")

        with BrowserSession(account.id, account.proxy) as session:
            page = session.page
            address = net.read_ip(page, timeout=20_000)
            if not address or address == "unknown":
                raise RuntimeError(f"proxy dead: {account.proxy}")
            DeliveryLog.objects.create(
                level="info", scope="quick", message=f"{account.email} ip {address}"
            )
            net.goto(page, job.channel_url)
            youtube.dismiss_consent(page)

            if _signed_out(page):
                state = login.sign_in(page, account.email, account.get_password(), account.get_totp())
                if state != "ok":
                    raise RuntimeError(f"login: {state}")
                net.goto(page, job.channel_url)
                youtube.dismiss_consent(page)

            if campaign:
                acts = youtube_actions.engage(
                    page, job.channel_url, campaign.mode or "subscribe",
                    campaign.duration_seconds or 30, campaign.source or "videos",
                    campaign.video_limit or 3, campaign.do_comment,
                )
            else:
                acts = youtube_actions.engage(page, job.channel_url)
            result = ", ".join(acts)
            if "subscribe:fail" in result:
                raise RuntimeError(result[:400])

        account.last_used_at = timezone.now()
        account.last_error = ""
        account.save(update_fields=["last_used_at", "last_error"])
    except Exception as exc:
        error = str(exc)[:400]
        account.last_error = error
        fields = ["last_error"]

        lowered = error.lower()
        DeliveryLog.objects.create(
            level="error", scope="quick",
            message=f"{account.email} [{account.proxy}] {error}"[:500],
        )

        if any(mark in lowered for mark in (
            "err_http_response", "err_tunnel", "err_proxy", "err_failed",
            "err_connection", "err_empty", "err_timed_out", "err_name_not_resolved",
        )):
            if account.proxy_id:
                Proxy.objects.filter(pk=account.proxy_id).update(status="dead")
            job.attempts += 1
            if job.attempts < 2:
                job.status = "queued"
                job.save(update_fields=["attempts", "status"])
                account.save(update_fields=fields)
                guard.release()
                connection.close()
                return
        if "login: needs_human" in error:
            account.status = "needs_human"
            fields.append("status")
        account.save(update_fields=fields)
    finally:
        ok = bool(result) and not error
        job.result = result
        job.error = error

        if not ok and job.attempts < 1:
            job.status = "queued"
            job.attempts += 1
            job.save(update_fields=["status", "attempts", "result", "error"])
        else:
            job.status = "done" if ok else "failed"
            job.finished_at = timezone.now()
            job.save(update_fields=["status", "result", "error", "finished_at"])
            if campaign:
                if ok:
                    QuickCampaign.objects.filter(pk=campaign.pk).update(done_count=F("done_count") + 1)
                _close_if_finished(campaign.pk)
        connection.close()


def _close_if_finished(campaign_id):
    campaign = QuickCampaign.objects.filter(pk=campaign_id).first()
    if campaign is None or campaign.status != "running":
        return
    if QuickJob.objects.filter(campaign_id=campaign_id, status__in=["queued", "running"]).exists():
        return
    status = "done" if campaign.done_count >= campaign.target_count else "cancelled"
    QuickCampaign.objects.filter(pk=campaign_id, status="running").update(
        status=status, finished_at=timezone.now()
    )
