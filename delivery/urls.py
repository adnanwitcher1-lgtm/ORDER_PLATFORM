from django.urls import path

from . import views

app_name = "delivery"

urlpatterns = [
    path("", views.pool, name="pool"),
    path("accounts/add/", views.account_add, name="account_add"),
    path("accounts/<int:pk>/edit/", views.account_edit, name="account_edit"),
    path("accounts/<int:pk>/delete/", views.account_delete, name="account_delete"),
    path("accounts/<int:pk>/proxy/", views.account_proxy, name="account_proxy"),
    path("accounts/import/", views.import_accounts, name="import_accounts"),
    path("proxies/add/", views.proxy_add, name="proxy_add"),
    path("proxies/<int:pk>/edit/", views.proxy_edit, name="proxy_edit"),
    path("proxies/<int:pk>/toggle/", views.proxy_toggle, name="proxy_toggle"),
    path("proxies/import/", views.import_proxies, name="import_proxies"),
    path("accounts/<int:pk>/status/", views.account_status, name="account_status"),
    path("accounts/<int:pk>/ip/", views.check_ip, name="check_ip"),
    path("accounts/<int:pk>/login/", views.check_login, name="check_login"),
    path("proxies/<int:pk>/delete/", views.proxy_delete, name="proxy_delete"),
    path("quick/", views.quick_page, name="quick"),
    path("quick/start/", views.quick_start, name="quick_start"),
    path("quick/status/", views.quick_status, name="quick_status"),
    path("engine/toggle/", views.toggle_engine, name="toggle_engine"),
    path("engine/dispatch/", views.dispatch_now, name="dispatch_now"),
    path("logs.json", views.logs_json, name="logs_json"),
    path("logins/", views.logins, name="logins"),
    path("accounts/<int:pk>/chrome-login/", views.account_login, name="account_login"),
    path("logins.json", views.login_status, name="login_status"),
    path("comments/", views.comments, name="comments"),
    path("comments/add/", views.comment_add, name="comment_add"),
    path("comments/import/", views.comment_import, name="comment_import"),
    path("comments/<int:pk>/toggle/", views.comment_toggle, name="comment_toggle"),
    path("comments/<int:pk>/delete/", views.comment_delete, name="comment_delete"),
    path("proxies/test/", views.proxy_test, name="proxy_test"),
    path("quick/<int:pk>/cancel/", views.quick_cancel, name="quick_cancel"),
]