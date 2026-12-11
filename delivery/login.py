import re
import time

import pyotp
from playwright.sync_api import TimeoutError as PWTimeout

from . import audio_captcha, captcha
from .human import pause

NAV_TIMEOUT = 45_000
ATTEMPTS = 2
CAPTCHA_WAIT = 180

SIGNIN_URL = "https://accounts.google.com/"

SELECTORS = {
    "email": 'input[type="email"], #identifierId',
    "email_next": "#identifierNext",
    "password": 'input[type="password"]',
    "password_next": "#passwordNext",
    "totp": "#totpPin",
    "totp_next": "#totpNext",
}

CAPTCHA_INPUT = 'input#ca, #captcha-form input[type="text"], img#captcha-img'

BAD_EMAIL = ("Couldn't find your Google Account", "Enter a valid email", "Enter an email or phone number")
BAD_PASSWORD = ("Wrong password",)
HUMAN_MARKS = (
    "challenge/ootp", "challenge/sk", "challenge/dp", "challenge/iap",
    "speedbump", "verify", "rejected",
)


def _open(page, url):
    page.set_default_timeout(30_000)
    for attempt in range(ATTEMPTS):
        try:
            page.goto(url, wait_until="commit", timeout=NAV_TIMEOUT)
            page.wait_for_load_state("domcontentloaded", timeout=NAV_TIMEOUT)
            return
        except PWTimeout:
            if attempt + 1 == ATTEMPTS:
                raise
            time.sleep(3)


def _settle(page):
    try:
        page.wait_for_load_state("domcontentloaded", timeout=10_000)
    except Exception:
        pass


def _content(page, tries=6):
    """Navigating page par content() fail hota hai — settle hone tak retry."""
    for _ in range(tries):
        _settle(page)
        try:
            return page.content()
        except Exception:
            page.wait_for_timeout(1500)
    return ""


def _visible(page, selector, timeout=25_000):
    loc = page.locator(selector).first
    try:
        loc.wait_for(state="visible", timeout=timeout)
        return loc
    except PWTimeout:
        return None


def _click(page, selector):
    loc = page.locator(selector).first
    try:
        if not loc.count():
            return False
    except Exception:
        return False
    try:
        loc.click(timeout=8_000)
        return True
    except PWTimeout:
        try:
            loc.click(timeout=5_000, force=True)
            return True
        except PWTimeout:
            return False


def _submit_field(page, locator, value, delay=60):
    locator.click()
    locator.fill("")
    page.keyboard.type(value, delay=delay)
    pause(350, 900)
    typed = (locator.input_value() or "").strip()
    page.keyboard.press("Enter")
    return bool(typed)


def _solve_captcha_if_present(page):
    try:
        frame = page.locator('iframe[src*="captcha"]').first
        if not frame.count():
            return
        source = frame.get_attribute("src") or ""
    except Exception:
        return
    sitekey = ""
    if "sitekey=" in source:
        sitekey = source.split("sitekey=")[-1].split("&")[0]
    if not sitekey:
        sitekey = frame.get_attribute("data-sitekey") or ""
    if not sitekey:
        return
    kind = "hcaptcha" if "hcaptcha" in source else "recaptcha"
    try:
        token = captcha.solve(sitekey, page.url, kind)
    except Exception:
        return
    page.evaluate(
        """token => {
            const input = document.querySelector('#g-recaptcha-response, textarea[name="h-captcha-response"]');
            if (input) { input.value = token; }
        }""",
        token,
    )


def _already_signed_in(page):
    if "myaccount.google.com" in page.url:
        return True
    try:
        if page.locator(SELECTORS["email"]).count():
            return False
        return bool(page.locator('a[aria-label*="Google Account"], img[alt*="Profile"]').count())
    except Exception:
        return False


def _clear_interstitials(page):
    for _ in range(3):
        button = page.locator(
            'button:has-text("Continue"), button:has-text("Accept"), '
            'button:has-text("I agree"), button:has-text("Confirm")'
        ).first
        try:
            if not button.count():
                break
            button.click(timeout=5_000)
        except PWTimeout:
            break
        pause(900, 1600)


def _needs_human(page):
    return any(mark in page.url for mark in HUMAN_MARKS)


def _image_captcha(page):
    for selector in ('input#ca', '#captcha-form input[type="text"]', 'img#captcha-img'):
        try:
            loc = page.locator(selector).first
            if loc.count() and loc.is_visible():
                return True
        except Exception:
            continue
    return False


def _left_identifier(page, timeout=20_000):
    try:
        page.wait_for_function("() => !location.href.includes('identifier')", timeout=timeout)
        return True
    except PWTimeout:
        return False


def _wait_captcha_gone(page, timeout=CAPTCHA_WAIT):
    """Insaan captcha solve karta hai; page navigate karta rehta hai isliye locator poll karte hain."""
    print("  >> CAPTCHA aa gaya: window mein characters type kar ke Next dabayein...")
    deadline = time.time() + timeout
    gone = 0
    while time.time() < deadline:
        if _already_signed_in(page):
            return True
        try:
            if page.locator(CAPTCHA_INPUT).count() == 0:
                gone += 1
                if gone >= 2:
                    _settle(page)
                    return True
            else:
                gone = 0
        except Exception:
            gone = 0
        page.wait_for_timeout(1200)
    return False



def _recaptcha_sitekey(page):
    for frame in page.frames:
        match = re.search(r"[?&]k=([\w-]{20,})", frame.url)
        if match:
            return match.group(1)
    try:
        el = page.locator("[data-sitekey]").first
        if el.count():
            return el.get_attribute("data-sitekey")
    except Exception:
        pass
    return ""


def _click_recaptcha_box(page):
    """Checkbox par asli mouse click — element click widget dead hone par kaam nahi karta."""
    for selector in ('iframe[src*="recaptcha/api2/anchor"]', 'iframe[title="reCAPTCHA"]'):
        loc = page.locator(selector).first
        try:
            if not loc.count():
                continue
            box = loc.bounding_box()
            if not box:
                continue
            x = box["x"] + 28
            y = box["y"] + box["height"] / 2
            page.mouse.move(x, y, steps=8)
            page.mouse.click(x, y)
            return True
        except Exception:
            continue
    return False


def _try_another_way(page):
    for selector in ('a:has-text("Try another way")', 'button:has-text("Try another way")'):
        loc = page.locator(selector).first
        try:
            if loc.count():
                loc.click(timeout=5_000)
                pause(2_000, 3_000)
                return True
        except Exception:
            continue
    return False


def solve_recaptcha_challenge(page, attempts=3):
    """Checkbox dabao; khule to audio/token; widget dead ho to Try another way."""
    if "challenge/recaptcha" not in page.url:
        return False

    expanded = False
    for _ in range(2):
        if not _click_recaptcha_box(page):
            break
        pause(2_200, 3_200)
        if "challenge/recaptcha" not in page.url:
            return True
        if page.locator('iframe[src*="bframe"]').count():
            expanded = True
            break

    if expanded:
        try:
            if audio_captcha.solve_audio(page):
                return True
        except Exception:
            pass

        sitekey = _recaptcha_sitekey(page)
        if sitekey and getattr(captcha, "api_key", None):
            for _ in range(attempts):
                token = captcha.solve(sitekey, page.url, "recaptcha")
                page.evaluate(
                    """token => {
                        const set = (el) => {
                            if (!el) return;
                            el.value = token;
                            el.dispatchEvent(new Event('input', { bubbles: true }));
                            el.dispatchEvent(new Event('change', { bubbles: true }));
                        };
                        set(document.querySelector('#g-recaptcha-response'));
                        set(document.querySelector('textarea[name="g-recaptcha-response"]'));
                        set(document.querySelector('#recaptcha-token'));
                        try { window.recaptchaCallback && window.recaptchaCallback(token); } catch (e) {}
                    }""",
                    token,
                )
                pause(900, 1500)
                for selector in ("#recaptchaNext", "#identifierNext", "button:has-text('Next')"):
                    loc = page.locator(selector).first
                    if loc.count():
                        try:
                            loc.click(timeout=5_000)
                            break
                        except Exception:
                            continue
                pause(2_500, 4_000)
                _settle(page)
                if "challenge/recaptcha" not in page.url:
                    return True
                pause(1_500, 2_500)

    if "challenge/recaptcha" in page.url:
        _try_another_way(page)

    return "challenge/recaptcha" not in page.url



def _wait_recaptcha_gone(page, timeout=CAPTCHA_WAIT):
    """Auto solve fail ho to insaan ke liye intezar (window khuli hoti hai)."""
    print("  >> CAPTCHA: window mein solve karo ya 'Try another way' dabao...")
    deadline = time.time() + timeout
    while time.time() < deadline:
        if "challenge/recaptcha" not in page.url:
            _settle(page)
            return True
        try:
            page.wait_for_timeout(1500)
        except Exception:
            return False
    return False


def _after_email(page):
    """Email submit ke baad: captcha aaya, verify page aaya, URL badla, ya Next dabana hai."""
    if _image_captcha(page):
        return _wait_captcha_gone(page)

    if "challenge/recaptcha" in page.url:
        try:
            solve_recaptcha_challenge(page)
        except Exception:
            pass
        if "challenge/recaptcha" in page.url:
            _wait_recaptcha_gone(page)
        return "challenge/recaptcha" not in page.url

    if "confirmidentifier" in page.url:
        if not _click(page, SELECTORS["email_next"]):
            return False
        pause(1800, 2800)
        _settle(page)
        if "confirmidentifier" not in page.url:
            return True
        return _left_identifier(page, timeout=15_000)

    if _left_identifier(page, timeout=15_000):
        return True
    if _click(page, SELECTORS["email_next"]):
        if _image_captcha(page):
            return _wait_captcha_gone(page)
        return _left_identifier(page, timeout=10_000)
    return False


def _sign_in_once(page, email, password, totp_seed=""):
    _open(page, SIGNIN_URL)
    pause(1200, 2600)
    _clear_interstitials(page)

    if _already_signed_in(page):
        return "ok"

    email_field = _visible(page, SELECTORS["email"])
    if email_field is None:
        return "needs_human"
    if not _submit_field(page, email_field, email):
        return "needs_human"

    if not _after_email(page):
        return "needs_human"

    if any(mark in _content(page) for mark in BAD_EMAIL):
        return "bad_credentials"

    _solve_captcha_if_present(page)

    password_field = _visible(page, SELECTORS["password"], timeout=20_000)
    if password_field is None:
        return "needs_human"
    if not _submit_field(page, password_field, password):
        return "needs_human"

    _settle(page)
    pause(2500, 4200)

    if not _already_signed_in(page):
        if _image_captcha(page):
            if not _wait_captcha_gone(page):
                return "needs_human"
        if "challenge/recaptcha" in page.url:
            try:
                solve_recaptcha_challenge(page)
            except Exception:
                pass
            if "challenge/recaptcha" in page.url:
                _wait_recaptcha_gone(page)
        if any(mark in _content(page) for mark in BAD_PASSWORD):
            return "bad_credentials"

    totp_field = _visible(page, SELECTORS["totp"], timeout=8_000)
    if totp_field is not None:
        if not totp_seed:
            return "needs_human"
        totp_field.click()
        totp_field.type(pyotp.TOTP(totp_seed).now(), delay=90)
        _click(page, SELECTORS["totp_next"])
        _settle(page)
        pause(2500, 4000)

    _solve_captcha_if_present(page)
    _clear_interstitials(page)

    if "rejected" in page.url or "Couldn't sign you in" in _content(page):
        for selector in (
            'a:has-text("Try again")',
            'button:has-text("Try again")',
            'a:has-text("try again")',
            'a:has-text("Sign in again")',
        ):
            loc = page.locator(selector).first
            try:
                if loc.count():
                    loc.click(timeout=4_000)
                    pause(2_000, 3_000)
                    break
            except Exception:
                continue
        return "needs_human"

    if _needs_human(page):
        return "needs_human"

    if "accounts.google.com" in page.url and _visible(page, SELECTORS["password"], timeout=3_000) is not None:
        return "bad_credentials"

    return "ok"

def sign_in(page, email, password, totp_seed=""):
    """Returns 'ok', 'needs_human' or 'bad_credentials'. Rejected par ek dafa retry."""
    state = "needs_human"
    for attempt in range(2):
        state = _sign_in_once(page, email, password, totp_seed)
        if state != "needs_human":
            return state

        rejected = (
            "rejected" in page.url
            or "challenge/recaptcha" in page.url
            or "Couldn't sign you in" in _content(page)
        )
        if not rejected or attempt == 1:
            return state

        pause(4_000, 7_000)
        try:
            page.goto(SIGNIN_URL, wait_until="commit", timeout=NAV_TIMEOUT)
            page.wait_for_load_state("domcontentloaded", timeout=NAV_TIMEOUT)
        except Exception:
            pass
        pause(2_000, 3_000)
    return state
