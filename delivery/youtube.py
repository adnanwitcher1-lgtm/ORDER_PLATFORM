from playwright.sync_api import TimeoutError as PWTimeout

from .human import jiggle, pause, scroll

SUBSCRIBE_SELECTORS = (
    "#subscribe-button button",
    "yt-subscribe-button-view-model button",
    "ytd-subscribe-button-renderer button",
    "button[aria-label^='Subscribe']",
    "button[aria-label*='Subscribe to']",
    "button[aria-label^='Subscribed']",
    "tp-yt-paper-button[aria-label*='Subscribe']",
    "button:has-text('Subscribe')",
)

SUBSCRIBE_BUTTON = ", ".join(SUBSCRIBE_SELECTORS)

CONSENT_SELECTORS = (
    "button:has-text('Accept all')",
    "button[aria-label*='Accept all']",
    "tp-yt-paper-button:has-text('Accept all')",
    "#introAgreeButton",
    "button:has-text('Accept')",
)

SIGNED_OUT = (
    "a[href*='accounts.google.com/ServiceLogin']",
    "ytd-button-renderer a[href*='ServiceLogin']",
)


def dismiss_consent(page):
    for selector in CONSENT_SELECTORS:
        button = page.locator(selector).first
        if not button.count():
            continue
        try:
            button.click(timeout=5_000)
            pause(400, 900)
            return True
        except Exception:
            continue
    return False


def _find_button(page):
    for selector in SUBSCRIBE_SELECTORS:
        button = page.locator(selector).first
        try:
            if button.count() and button.is_visible():
                return button
        except Exception:
            continue
    return None


def _pressed(button):
    try:
        if (button.get_attribute("aria-pressed") or "") == "true":
            return True
        label = (button.get_attribute("aria-label") or "").lower()
        if "unsubscribe" in label:
            return True
        return "subscribed" in (button.inner_text() or "").lower()
    except Exception:
        return False


def is_subscribed(page):
    button = _find_button(page)
    if button is None:
        return False
    return _pressed(button)


def _wait_button(page):
    for attempt in range(3):
        for _ in range(3):
            button = _find_button(page)
            if button is not None:
                return button
            pause(1500, 2500)
        if attempt == 1:
            try:
                page.reload(wait_until="domcontentloaded", timeout=90_000)
                pause(2500, 4000)
                dismiss_consent(page)
            except Exception:
                pass
    return None


def subscribe(page):
    dismiss_consent(page)

    for selector in SIGNED_OUT:
        if page.locator(selector).first.count():
            raise RuntimeError("not signed in")

    button = _wait_button(page)
    if button is None:
        raise RuntimeError("subscribe button missing")

    if _pressed(button):
        return "already"

    button.scroll_into_view_if_needed()
    jiggle(page, 2)

    for _ in range(2):
        try:
            button.click(timeout=10_000)
        except PWTimeout:
            button.evaluate("el => el.click()")
        pause(1500, 2800)
        if is_subscribed(page):
            return "subscribed"

    page.reload(wait_until="domcontentloaded", timeout=90_000)
    pause(2000, 3200)
    dismiss_consent(page)

    for selector in SIGNED_OUT:
        if page.locator(selector).first.count():
            raise RuntimeError("not signed in")

    if is_subscribed(page):
        return "subscribed"

    raise RuntimeError("subscribe did not register")


def warmup(page):
    page.goto("https://www.youtube.com", wait_until="commit", timeout=90_000)
    page.wait_for_load_state("domcontentloaded", timeout=90_000)
    if dismiss_consent(page):
        page.goto("https://www.youtube.com", wait_until="commit", timeout=90_000)
        page.wait_for_load_state("domcontentloaded", timeout=90_000)
    pause(900, 2000)
    scroll(page, 3)
    video = page.locator("a#video-title").first
    if video.count():
        video.click()
        pause(3000, 6000)
        pause(15000, 35000)
        scroll(page, 1)
