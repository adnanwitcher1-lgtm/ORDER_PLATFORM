from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.permissions import GOOGLE_MANAGE_ROLES, GOOGLE_VIEW_ROLES, can_manage_google, role_required
from audit.services import log_audit

from . import channelinfo, chromelogin, proxytest, quick, services
from .browser import BrowserSession
from .models import (
    Assignment, CommentTemplate, DeliveryLog, Proxy, QuickCampaign, QuickJob, SubscriberAccount,
)
from .net import read_ip
from .tasks import dispatch_tick


class AccountForm(forms.ModelForm):
    password = forms.CharField(widget=forms.PasswordInput, required=False)
    totp = forms.CharField(required=False, label="TOTP secret (optional)")

    class Meta:
        model = SubscriberAccount
        fields = ["email", "proxy", "status", "daily_cap"]

    def clean(self):
        data = super().clean()
        if not self.instance.pk and not data.get("password"):
            self.add_error("password", "Password is required for a new account.")
        return data


class ProxyForm(forms.ModelForm):
    password = forms.CharField(widget=forms.PasswordInput, required=False)

    class Meta:
        model = Proxy
        fields = ["label", "protocol", "host", "port", "country", "timezone", "max_accounts", "status"]


@role_required(*GOOGLE_VIEW_ROLES)
def pool(request):
    accounts = SubscriberAccount.objects.select_related("proxy")
    status = request.GET.get("status", "")
    search = request.GET.get("q", "").strip()
    if status in dict(SubscriberAccount.STATUSES) and status:
        accounts = accounts.filter(status=status)
    if search:
        accounts = accounts.filter(Q(email__icontains=search) | Q(proxy__host__icontains=search))

    counts = dict(SubscriberAccount.objects.values_list("status").annotate(n=Count("id")).order_by())
    params = request.GET.copy()
    params.pop("page", None)

    return render(request, "delivery/pool.html", {
        "page_obj": Paginator(accounts.order_by("-id"), 50).get_page(request.GET.get("page")),
        "status": status,
        "q": search,
        "querystring": params.urlencode(),
        "counts": counts,
        "total": sum(counts.values()),
        "proxies": Proxy.objects.order_by("-id")[:100],
        "free_proxies": Proxy.objects.filter(status="active").order_by("-id"),
        "can_manage": can_manage_google(request.user),
        "enabled": services.SiteSettings.load().delivery_enabled,
        "logs": DeliveryLog.objects.all()[:40],
        "assignments": Assignment.objects.select_related("order", "account").order_by("-id")[:30],
        "quick_running": quick.is_running(),
    })


@role_required(*GOOGLE_MANAGE_ROLES)
def account_add(request):
    form = AccountForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        account = form.save(commit=False)
        account.set_password(form.cleaned_data["password"])
        account.set_totp(form.cleaned_data.get("totp") or "")
        if account.status == "warming" and not account.warmup_until:
            account.warmup_until = timezone.now() + timezone.timedelta(hours=48)
        account.save()
        messages.success(request, f"{account.email} added.")
        return redirect("delivery:pool")
    return render(request, "form_page.html", {
        "form": form, "title": "Add subscriber account",
        "submit_label": "Add account", "cancel_url": "/delivery/",
    })


@role_required(*GOOGLE_MANAGE_ROLES)
def account_edit(request, pk):
    account = get_object_or_404(SubscriberAccount, pk=pk)
    form = AccountForm(request.POST or None, instance=account)
    if request.method == "POST" and form.is_valid():
        account = form.save(commit=False)
        if form.cleaned_data.get("password"):
            account.set_password(form.cleaned_data["password"])
        if form.cleaned_data.get("totp"):
            account.set_totp(form.cleaned_data["totp"])
        account.save()
        messages.success(request, f"{account.email} updated.")
        return redirect("delivery:pool")
    return render(request, "form_page.html", {
        "form": form, "title": f"Edit {account.email}",
        "submit_label": "Save", "cancel_url": "/delivery/",
    })


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def account_delete(request, pk):
    account = get_object_or_404(SubscriberAccount, pk=pk)
    email = account.email
    account.delete()
    messages.success(request, f"{email} deleted.")
    return redirect("delivery:pool")


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def account_proxy(request, pk):
    account = get_object_or_404(SubscriberAccount, pk=pk)
    proxy_id = request.POST.get("proxy") or None
    account.proxy = Proxy.objects.filter(pk=proxy_id).first() if proxy_id else None
    account.save(update_fields=["proxy"])
    messages.success(request, "Proxy updated.")
    return redirect(request.POST.get("next") or "delivery:pool")


@role_required(*GOOGLE_MANAGE_ROLES)
def proxy_add(request):
    form = ProxyForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        proxy = form.save(commit=False)
        proxy.set_password(form.cleaned_data.get("password") or "")
        proxy.save()
        services.assign_missing_proxies()
        messages.success(request, f"Proxy {proxy} added.")
        return redirect("delivery:pool")
    return render(request, "form_page.html", {
        "form": form, "title": "Add proxy",
        "submit_label": "Add proxy", "cancel_url": "/delivery/",
    })


@role_required(*GOOGLE_MANAGE_ROLES)
def proxy_edit(request, pk):
    proxy = get_object_or_404(Proxy, pk=pk)
    form = ProxyForm(request.POST or None, instance=proxy)
    if request.method == "POST" and form.is_valid():
        proxy = form.save(commit=False)
        if form.cleaned_data.get("password"):
            proxy.set_password(form.cleaned_data["password"])
        proxy.save()
        messages.success(request, "Proxy updated.")
        return redirect("delivery:pool")
    return render(request, "form_page.html", {
        "form": form, "title": f"Edit {proxy}",
        "submit_label": "Save", "cancel_url": "/delivery/",
    })


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def proxy_toggle(request, pk):
    proxy = get_object_or_404(Proxy, pk=pk)
    proxy.status = "active" if proxy.status != "active" else "disabled"
    proxy.save(update_fields=["status"])
    messages.success(request, f"{proxy}: {proxy.status}.")
    return redirect("delivery:pool")


@role_required(*GOOGLE_VIEW_ROLES)
def quick_page(request):
    return render(request, "delivery/quick.html", {
        "campaigns": QuickCampaign.objects.order_by("-id")[:30],
        "available": SubscriberAccount.objects.filter(status__in=["active", "warming"]).exclude(proxy=None).count(),
        "running": quick.is_running(),
        "can_manage": can_manage_google(request.user),
    })


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def quick_start(request):
    pairs = []
    for url, count in zip(request.POST.getlist("url"), request.POST.getlist("count")):
        url = (url or "").strip()
        if not url:
            continue
        if not url.startswith("http"):
            url = "https://www.youtube.com/" + url.lstrip("/")
        pairs.append((url, max(1, int(count or 1))))

    if not pairs:
        messages.error(request, "Ek bhi channel link nahi diya.")
        return redirect("delivery:quick")

    for url, count in pairs:
        title, channel_id, subs = channelinfo.lookup(url)
        campaign = QuickCampaign.objects.create(
            channel_url=url, channel_title=title, channel_id=channel_id,
            baseline_subs=subs, target_count=count,
            do_like=bool(request.POST.get("do_like")),
            do_watch=bool(request.POST.get("do_watch")),
            video_limit=max(1, int(request.POST.get("video_limit") or 3)),
            mode=request.POST.get("mode") or "subscribe",
            source=request.POST.get("source") or "videos",
            duration_seconds=max(1, int(request.POST.get("duration") or 30)),
            do_comment=bool(request.POST.get("do_comment")),
            sequential=bool(request.POST.get("sequential")),
        )
        for account in (
            SubscriberAccount.objects.filter(status__in=["active", "warming"]).exclude(proxy=None)
            .order_by("last_used_at", "id")[:count]
        ):
            QuickJob.objects.create(campaign=campaign, account=account, channel_url=url)

    if not quick.is_running():
        quick.start()
    log_audit(request, f"quick: {len(pairs)} campaign(s)", entity_type="Delivery", entity_label="quick")
    messages.success(request, f"{len(pairs)} channel queue mein.")
    return redirect("delivery:quick")


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def quick_cancel(request, pk):
    campaign = get_object_or_404(QuickCampaign, pk=pk)
    if campaign.status == "running":
        campaign.status = "cancelled"
        campaign.finished_at = timezone.now()
        campaign.save(update_fields=["status", "finished_at"])
        QuickJob.objects.filter(campaign=campaign, status="queued").update(status="failed", error="cancelled")
    return redirect("delivery:quick")


@role_required(*GOOGLE_VIEW_ROLES)
def quick_status(request):
    return JsonResponse({
        "running": quick.is_running(),
        "rows": [
            {
                "id": c.id, "title": c.channel_title or c.channel_url, "url": c.channel_url,
                "baseline": c.baseline_subs, "now": c.expected_subs,
                "done": c.done_count, "target": c.target_count, "status": c.status,
                "active": c.jobs.filter(status__in=["queued", "running"]).exists(),
                "jobs": [
                    {"email": j.account.email, "status": j.status, "result": j.result, "error": j.error}
                    for j in c.jobs.select_related("account").order_by("id")
                ],
            }
            for c in QuickCampaign.objects.order_by("-id")[:30]
        ],
    })


@role_required(*GOOGLE_VIEW_ROLES)
def logs_json(request):
    return JsonResponse({"rows": [
        {"at": l.created_at.strftime("%d %b %H:%M:%S"), "level": l.level, "message": l.message[:300]}
        for l in DeliveryLog.objects.all()[:60]
    ]})


# ---------- existing import / status / probe views ----------

@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def import_accounts(request):
    raw = request.POST.get("text", "")
    daily_cap = int(request.POST.get("daily_cap") or 60)
    warmup_hours = int(request.POST.get("warmup_hours") or 0)
    warmup_until = timezone.now() + timezone.timedelta(hours=warmup_hours) if warmup_hours else None

    created = skipped = 0
    for line in raw.splitlines():
        parts = [part.strip() for part in line.replace("|", ":").replace(",", ":").split(":")]
        if len(parts) < 2 or "@" not in parts[0]:
            if line.strip():
                skipped += 1
            continue
        if SubscriberAccount.objects.filter(email=parts[0].lower()).exists():
            skipped += 1
            continue
        account = SubscriberAccount(
            email=parts[0].lower(),
            status="warming" if warmup_hours else "active",
            warmup_until=warmup_until,
            daily_cap=daily_cap,
        )
        account.set_password(parts[1])
        account.set_totp(parts[2] if len(parts) > 2 else "")
        account.save()
        created += 1

    services.assign_missing_proxies()
    log_audit(request, f"delivery import: {created} accounts added, {skipped} skipped",
              entity_type="Delivery", entity_label="account import")
    messages.success(request, f"{created} accounts added, {skipped} skipped.")
    return redirect("delivery:pool")


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def import_proxies(request):
    raw = request.POST.get("text", "")
    max_accounts = int(request.POST.get("max_accounts") or 2)
    created = 0
    for line in raw.splitlines():
        parts = line.strip().split(":")
        if len(parts) < 2 or not parts[1].isdigit():
            continue
        proxy = Proxy(
            label=request.POST.get("label", "")[:120],
            protocol=request.POST.get("protocol") or "http",
            host=parts[0], port=int(parts[1]),
            username=parts[2] if len(parts) > 2 else "",
            country=(parts[4].upper() if len(parts) > 4 else ""),
            timezone=(parts[5] if len(parts) > 5 else ""),
            max_accounts=max_accounts,
        )
        proxy.set_password(parts[3] if len(parts) > 3 else "")
        proxy.save()
        created += 1

    services.assign_missing_proxies()
    log_audit(request, f"delivery import: {created} proxies added",
              entity_type="Delivery", entity_label="proxy import")
    messages.success(request, f"{created} proxies added.")
    return redirect("delivery:pool")


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def account_status(request, pk):
    account = get_object_or_404(SubscriberAccount, pk=pk)
    status = request.POST.get("status", "")
    if status in dict(SubscriberAccount.STATUSES):
        account.status = status
        account.last_error = ""
        account.warmup_until = None if status != "warming" else account.warmup_until
        account.save(update_fields=["status", "last_error", "warmup_until"])
        messages.success(request, f"{account.email}: {status}.")
    return redirect(request.POST.get("next") or "delivery:pool")


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def proxy_delete(request, pk):
    proxy = get_object_or_404(Proxy, pk=pk)
    SubscriberAccount.objects.filter(proxy=proxy).update(proxy=None)
    proxy.delete()
    messages.success(request, "Proxy removed.")
    return redirect("delivery:pool")


@role_required(*GOOGLE_VIEW_ROLES)
def check_ip(request, pk):
    account = get_object_or_404(SubscriberAccount.objects.select_related("proxy"), pk=pk)
    with BrowserSession(account.id, account.proxy, headless=True) as session:
        address = read_ip(session.page, timeout=30000)
    return JsonResponse({"account": account.email, "ip": address})


@role_required(*GOOGLE_VIEW_ROLES)
def check_login(request, pk):
    from . import login

    account = get_object_or_404(SubscriberAccount.objects.select_related("proxy"), pk=pk)
    with BrowserSession(account.id, account.proxy, headless=True) as session:
        state = login.sign_in(session.page, account.email, account.get_password(), account.get_totp())
    if state != "ok":
        account.status = "needs_human"
        account.last_error = f"test login: {state}"
        account.save(update_fields=["status", "last_error"])
    return JsonResponse({"account": account.email, "result": state})


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def toggle_engine(request):
    config = services.SiteSettings.load()
    config.delivery_enabled = not config.delivery_enabled
    config.save(update_fields=["delivery_enabled", "updated_at"])
    messages.success(request, "Delivery engine " + ("started." if config.delivery_enabled else "paused."))
    return redirect("delivery:pool")


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def dispatch_now(request):
    result = dispatch_tick()
    messages.info(request, f"Dispatch tick: {result}")
    return redirect("delivery:pool")

# ---------- comment pool ----------

@role_required(*GOOGLE_VIEW_ROLES)
def comments(request):
    q = request.GET.get("q", "").strip()
    rows = CommentTemplate.objects.all()
    if q:
        rows = rows.filter(text__icontains=q)
    return render(request, "delivery/comments.html", {
        "page_obj": Paginator(rows, 100).get_page(request.GET.get("page")),
        "q": q,
        "total": CommentTemplate.objects.count(),
        "active": CommentTemplate.objects.filter(active=True).count(),
        "can_manage": can_manage_google(request.user),
    })


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def comment_add(request):
    text = request.POST.get("text", "").strip()
    if text:
        _, made = CommentTemplate.objects.get_or_create(text=text[:300])
        messages.success(request, "Comment added." if made else "Pehle se maujood hai.")
    return redirect("delivery:comments")


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def comment_import(request):
    created = skipped = 0
    for line in request.POST.get("text", "").splitlines():
        line = line.strip()
        if not line:
            continue
        _, made = CommentTemplate.objects.get_or_create(text=line[:300])
        created += int(made)
        skipped += int(not made)
    messages.success(request, f"{created} added, {skipped} skipped.")
    return redirect("delivery:comments")


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def comment_toggle(request, pk):
    row = get_object_or_404(CommentTemplate, pk=pk)
    row.active = not row.active
    row.save(update_fields=["active"])
    return redirect(request.POST.get("next") or "delivery:comments")


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def comment_delete(request, pk):
    get_object_or_404(CommentTemplate, pk=pk).delete()
    return redirect("delivery:comments")


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def proxy_test(request):
    if proxytest.running():
        messages.warning(request, "Test pehle se chal raha hai.")
    else:
        proxytest.start()
        messages.info(request, "Proxy test shuru — natije log mein aayenge.")
    return redirect("delivery:pool")


# ---------- manual chrome login ----------

@role_required(*GOOGLE_VIEW_ROLES)
def logins(request):
    rows = SubscriberAccount.objects.select_related("proxy").exclude(status="disabled").order_by("-id")[:200]
    return render(request, "delivery/logins.html", {
        "rows": rows,
        "states": chromelogin.states(),
        "can_manage": can_manage_google(request.user),
    })


@role_required(*GOOGLE_MANAGE_ROLES)
@require_POST
def account_login(request, pk):
    account = get_object_or_404(SubscriberAccount, pk=pk)
    if account.proxy is None:
        messages.error(request, "Pehle proxy assign karo.")
        return redirect("delivery:logins")
    if chromelogin.start(account.pk, str(settings.DELIVERY_PROFILES_DIR)):
        messages.info(request, f"{account.email}: Chrome khul raha hai, login karo.")
    else:
        messages.warning(request, "Is account ka login pehle se chal raha hai.")
    return redirect("delivery:logins")


@role_required(*GOOGLE_VIEW_ROLES)
def login_status(request):
    return JsonResponse({"states": chromelogin.states()})
