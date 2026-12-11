IP_URLS = (
    "https://icanhazip.com",
    "https://api.ipify.org?format=json",
    "https://ifconfig.me/ip",
    "https://ipinfo.io/ip",
)


def read_ip(page, timeout=25000):
    """Page se egress IP parho. Ek endpoint fail ho to agla try karo."""
    last = ""
    for url in IP_URLS:
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=timeout)
            last = (page.inner_text("body") or "").strip()
            if last:
                return last[:80]
        except Exception:
            continue
    return last[:80] or "unknown"

def goto(page, url, tries=4, timeout=90_000):
    """Proxy 429/502 deta hai to dobara koshish."""
    last = None
    for _ in range(tries):
        try:
            page.goto(url, wait_until="commit", timeout=timeout)
            page.wait_for_load_state("domcontentloaded", timeout=timeout)
            return True
        except Exception as exc:
            last = exc
            try:
                page.wait_for_timeout(2500)
            except Exception:
                pass
    raise last
