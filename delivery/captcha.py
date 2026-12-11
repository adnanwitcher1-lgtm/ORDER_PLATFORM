import time

import requests
from django.conf import settings


class CaptchaError(Exception):
    """Error safe to show to the user."""


def solve(sitekey, page_url, kind="recaptcha"):
    api_key = getattr(settings, "TWOCAPTCHA_KEY", "")
    if not api_key:
        raise CaptchaError("TWOCAPTCHA_KEY is not set, so the captcha cannot be solved.")
    method = "hcaptcha" if kind == "hcaptcha" else "userrecaptcha"

    try:
        submitted = requests.post(
            "https://2captcha.com/in.php",
            data={
                "key": api_key, "method": method, "googlekey": sitekey,
                "sitekey": sitekey, "pageurl": page_url, "json": 1,
            },
            timeout=30,
        ).json()
    except requests.RequestException:
        raise CaptchaError("Could not reach the captcha service.")

    if submitted.get("status") != 1:
        raise CaptchaError(f"Captcha service refused: {submitted.get('request')}")

    for _ in range(40):
        time.sleep(5)
        try:
            result = requests.get(
                "https://2captcha.com/res.php",
                params={"key": api_key, "action": "get", "id": submitted["request"], "json": 1},
                timeout=30,
            ).json()
        except requests.RequestException:
            continue
        if result.get("status") == 1:
            return result["request"]
        if result.get("request") != "CAPCHA_NOT_READY":
            raise CaptchaError(f"Captcha failed: {result.get('request')}")
    raise CaptchaError("Captcha timed out.")

def balance():
    api_key = getattr(settings, "TWOCAPTCHA_KEY", "")
    if not api_key:
        return None
    try:
        data = requests.get(
            "https://2captcha.com/res.php",
            params={"key": api_key, "action": "getbalance", "json": 1},
            timeout=20,
        ).json()
    except requests.RequestException:
        return None
    return data.get("request") if data.get("status") == 1 else None
