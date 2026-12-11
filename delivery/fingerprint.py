import hashlib
import re

from django.conf import settings

LOCALE = "en-US"
LANGUAGES = ["en-US", "en"]

COUNTRY_LOCALES = {
    "GB": ("en-GB", ["en-GB", "en"]),
    "DE": ("de-DE", ["de-DE", "de", "en"]),
    "FR": ("fr-FR", ["fr-FR", "fr", "en"]),
    "ES": ("es-ES", ["es-ES", "es", "en"]),
    "NL": ("nl-NL", ["nl-NL", "nl", "en"]),
    "PL": ("pl-PL", ["pl-PL", "pl", "en"]),
    "PK": ("en-PK", ["en-PK", "en", "ur"]),
    "IN": ("en-IN", ["en-IN", "en", "hi"]),
    "AE": ("en-AE", ["en-AE", "en", "ar"]),
}

VIEWPORTS = [
    (1280, 720),
    (1366, 768),
    (1440, 900),
    (1536, 864),
    (1600, 900),
    (1920, 1080),
]

# country -> default timezone (city-level timezone Proxy par set ho to wo jeetta hai)
COUNTRY_TIMEZONES = {
    "US": ["America/New_York", "America/Chicago", "America/Los_Angeles", "America/Denver"],
    "GB": ["Europe/London"],
    "DE": ["Europe/Berlin"],
    "ES": ["Europe/Madrid"],
    "PL": ["Europe/Warsaw"],
    "PK": ["Asia/Karachi"],
    "AE": ["Asia/Dubai"],
    "IN": ["Asia/Kolkata"],
    "NL": ["Europe/Amsterdam"],
    "FR": ["Europe/Paris"],
}

FALLBACK_TIMEZONES = [
    "America/New_York",
    "Europe/London",
    "Asia/Karachi",
    "Asia/Dubai",
    "Asia/Kolkata",
]

GPUS = [
    ("Intel Inc.", "Intel UHD Graphics 620"),
    ("Intel Inc.", "Intel Iris Xe Graphics"),
    ("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, NVIDIA GeForce GTX 1650 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (AMD)", "ANGLE (AMD, AMD Radeon RX 580 Series Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (Intel)", "ANGLE (Intel, Intel(R) UHD Graphics 630 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
]

DEFAULT_MAJOR = 159


def _installed_major() -> int:
    override = getattr(settings, "DELIVERY_UA_MAJOR", None)
    if override:
        return int(override)
    try:
        import winreg
    except ImportError:
        return DEFAULT_MAJOR
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for sub in (
            r"Software\Google\Chrome\BLBeacon",
            r"Software\WOW6432Node\Google\Chrome\BLBeacon",
        ):
            try:
                with winreg.OpenKey(root, sub) as key:
                    version = winreg.QueryValueEx(key, "version")[0]
                match = re.match(r"(\d+)", str(version))
                if match:
                    return int(match.group(1))
            except OSError:
                continue
    return DEFAULT_MAJOR


def user_agent(major: int | None = None) -> str:
    major = major or _installed_major()
    return (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        f"(KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36"
    )


def _timezone(digest: bytes, country: str | None, timezone: str | None) -> str:
    if timezone:
        return timezone
    pool = COUNTRY_TIMEZONES.get((country or "").upper()) or FALLBACK_TIMEZONES
    return pool[digest[1] % len(pool)]


def _locale(country: str | None):
    return COUNTRY_LOCALES.get((country or "").upper(), (LOCALE, LANGUAGES))


def build(seed: str, country: str | None = None, timezone: str | None = None) -> dict:
    digest = hashlib.sha256(seed.encode()).digest()
    width, height = VIEWPORTS[digest[3] % len(VIEWPORTS)]
    return {
        "user_agent": user_agent(),
        "timezone": _timezone(digest, country, timezone),
        "locale": _locale(country)[0],
        "languages": _locale(country)[1],
        "platform": "Win32",
        "viewport": {"width": width, "height": height},
        "cores": [4, 8, 12, 16][digest[5] % 4],
        "scale": [1, 1, 1, 1.25, 1.5][digest[6] % 5],
        "noise": digest[7] % 7 + 1,
        "gpu": GPUS[digest[8] % len(GPUS)],
        "memory": [4, 8, 8, 16][digest[9] % 4],
    }