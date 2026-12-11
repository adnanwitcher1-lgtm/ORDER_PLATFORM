import requests


def resolve(proxy, timeout=20):
    """Proxy ke through exit IP ka country/timezone pata karta hai."""
    auth = f"{proxy.username}:{proxy.get_password()}@" if proxy.username else ""
    px = f"{proxy.protocol}://{auth}{proxy.host}:{proxy.port}"
    try:
        r = requests.get(
            "http://ip-api.com/json/?fields=status,countryCode,timezone",
            proxies={"http": px, "https": px},
            timeout=timeout,
        )
        data = r.json()
    except Exception as exc:
        return "", "", str(exc)[:120]
    if data.get("status") != "success":
        return "", "", str(data.get("message", "lookup failed"))[:120]
    return data.get("countryCode", ""), data.get("timezone", ""), ""
