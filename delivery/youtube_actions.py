import random
import time
from .models import PostedComment
from playwright.sync_api import TimeoutError as PWTimeout

from . import comments, net
from .human import pause
from .youtube import dismiss_consent

LIKE_SELECTORS = (
    "#segmented-like-button button",
    "like-button-view-model button",
    "ytd-like-button-renderer button",
    "#like-button button",
    "#top-level-buttons-computed button[aria-label*='ike this video']",
    "button[aria-label*='ike this video']",
    "button[aria-label^='Like']",
    "button[aria-label^='like']",
)

COMMENT_BOX = (
    "ytd-comment-simplebox-renderer #placeholder-area",
    "#simple-box #placeholder-area",
    "ytd-comments #placeholder-area",
    "#placeholder-area",
)

COMMENTS_READY = (
    "ytd-comment-simplebox-renderer, #simple-box, ytd-comments #placeholder-area, "
    "#placeholder-area, #contenteditable-root"
)

COMMENT_ANCHOR = "ytd-comments#comments, #comments, ytd-comments"
COMMENTS_OFF = ("Comments are turned off", "Comments are disabled")

COMMENT_SUBMIT = ("#submit-button button", "ytd-button-renderer#submit-button button")

PLAYER_READY = "video, #movie_player, #above-the-fold"


def _find(page, selectors):
    for selector in selectors:
        loc = page.locator(selector).first
        try:
            if loc.count() and loc.is_visible():
                return loc
        except Exception:
            continue
    return None


def _wait_find(page, selectors, timeout=25_000):
    deadline = time.time() + timeout / 1000
    while time.time() < deadline:
        loc = _find(page, selectors)
        if loc is not None:
            return loc
        page.wait_for_timeout(800)
    return None


def _is_liked(button):
    try:
        if (button.get_attribute("aria-pressed") or "") == "true":
            return True
        return "unlike" in (button.get_attribute("aria-label") or "").lower()
    except Exception:
        return False


def like_current(page):
    button = _wait_find(page, LIKE_SELECTORS, 25_000)
    if button is None:
        return "missing"
    if _is_liked(button):
        return "already"
    try:
        button.click(timeout=8_000)
    except PWTimeout:
        try:
            button.evaluate("el => el.click()")
        except Exception:
            return "missing"
    pause(1200, 2000)
    if _is_liked(button):
        return "liked"
    try:
        button.click(timeout=6_000)
    except Exception:
        pass
    pause(1500, 2500)
    return "liked" if _is_liked(button) else "unknown"


def watch_current(page, max_seconds=900):
    try:
        page.wait_for_selector("video", timeout=25_000)
    except PWTimeout:
        return "no video"
    dismiss_consent(page)
    try:
        page.evaluate("() => { const v = document.querySelector('video'); if (v) { v.muted = true; v.play().catch(() => {}); } }")
    except Exception:
        pass

    started = time.time()
    while time.time() - started < max_seconds:
        try:
            skip = page.locator(".ytp-ad-skip-button, .ytp-skip-ad-button").first
            if skip.count():
                skip.click(timeout=1500)
        except Exception:
            pass

        state = page.evaluate("""() => {
            const v = document.querySelector('video');
            if (!v) return null;
            return { t: v.currentTime, d: v.duration, ended: v.ended, paused: v.paused };
        }""")
        if state is None:
            return "no video"
        if state.get("ended") or (state.get("d") and state["t"] >= state["d"] - 1.5):
            return "watched"
        if state.get("paused"):
            try:
                page.evaluate("() => document.querySelector('video')?.play()")
            except Exception:
                pass
        page.wait_for_timeout(1000)
    return "timeout"


def _first_visible(page, selector):
    loc = page.locator(selector)
    for i in range(loc.count()):
        item = loc.nth(i)
        try:
            if item.is_visible():
                return item
        except Exception:
            continue
    return None


def _comments_off(page):
    loc = page.locator("ytd-comments #message, #comments #message").filter(has_text="turned off").first
    if not loc.count():
        return False
    try:
        return loc.is_visible()
    except Exception:
        return True


def _reach_comments(page, tries=30):
    if _first_visible(page, COMMENTS_READY):
        return True
    if _comments_off(page):
        return False

    anchor = _first_visible(page, COMMENT_ANCHOR)
    if anchor:
        try:
            anchor.scroll_into_view_if_needed(timeout=10_000)
        except Exception:
            pass

    for i in range(tries):
        if _first_visible(page, COMMENTS_READY):
            return True
        if i % 3 == 0 and _comments_off(page):
            return False
        page.mouse.wheel(0, random.randint(350, 850))
        page.wait_for_timeout(650)

    if anchor:
        try:
            anchor.evaluate("el => el.scrollIntoView({block: 'center', behavior: 'smooth'})")
        except Exception:
            pass
    for _ in range(12):
        if _first_visible(page, COMMENTS_READY):
            return True
        page.wait_for_timeout(600)
    return False


def _open_shorts_comments(page):
    for selector in ("#comments-button button", "ytd-shorts #comments-button button", "button[aria-label*='omment']"):
        loc = _first_visible(page, selector)
        if loc is not None:
            try:
                loc.click(timeout=5_000)
                break
            except Exception:
                continue
    panel = "ytd-engagement-panel-section-list[target-id='engagement-panel-comments-section']"
    for _ in range(15):
        if _first_visible(page, panel) or _first_visible(page, "ytd-comment-simplebox-renderer, #contenteditable-root"):
            return True
        page.wait_for_timeout(700)
    return False


def _wait_editor(page, timeout_ms=2000):
    waited = 0
    while waited < timeout_ms:
        field = _first_visible(page, "#contenteditable-root")
        if field:
            return field
        page.wait_for_timeout(300)
        waited += 300
    return None


def _open_editor(page):
    for selector in ("#placeholder-area", "ytd-comment-simplebox-renderer", "#simple-box"):
        loc = _first_visible(page, selector)
        if loc is None:
            continue
        try:
            loc.evaluate("el => el.scrollIntoView({block: 'center'})")
        except Exception:
            pass
        page.wait_for_timeout(600)
        try:
            page.evaluate("window.scrollBy(0, -90)")
        except Exception:
            pass
        page.wait_for_timeout(400)

        try:
            loc.click(timeout=6_000)
        except Exception:
            pass
        field = _wait_editor(page, 2_000)
        if field:
            return field

        try:
            box = loc.bounding_box()
        except Exception:
            box = None
        if box and box.get("width"):
            x = box["x"] + box["width"] / 2
            y = box["y"] + min(max(box["height"] - 6, 6), 16)
            page.mouse.move(x, y, steps=5)
            page.mouse.click(x, y)
            field = _wait_editor(page, 2_000)
            if field:
                return field

        try:
            loc.evaluate("el => el.focus()")
            page.keyboard.press("Enter")
        except Exception:
            pass
        field = _wait_editor(page, 2_000)
        if field:
            return field

    return None



def _live_frame(page):
    for selector in ("#chatframe", "ytd-live-chat-frame iframe"):
        loc = page.locator(selector).first
        try:
            if loc.count():
                return page.frame_locator(selector).first
        except Exception:
            continue
    return None


def comment_live(page, text):
    """Live stream par comment live chat iframe mein jata hai."""
    frame = _live_frame(page)
    if frame is None:
        return None
    try:
        box = frame.locator("#input")
        box.wait_for(state="visible", timeout=15_000)
        box.click()
        pause(500, 900)
        box.fill(text)
        pause(700, 1200)
        frame.locator("#send-button button").click(timeout=8_000)
        pause(1500, 2500)
        return "commented(live)"
    except Exception as exc:
        return "live fail " + str(exc)[:30]


def comment_current(page, text):
    live = comment_live(page, text)
    if live:
        return live

    if "/shorts/" in page.url:
        if not _open_shorts_comments(page):
            return "comments off"
        pause(900, 1500)

    if not _reach_comments(page):
        return "comments off" if _comments_off(page) else "box missing"

    field = _wait_editor(page, 800)
    if not field:
        field = _open_editor(page)
    if not field:
        return "input missing"

    try:
        field.click(timeout=6_000)
    except Exception:
        pass
    pause(300, 700)
    page.keyboard.type(text, delay=random.randint(30, 70))
    pause(900, 1600)

    if not (field.inner_text() or "").strip():
        return "typing failed"

    for _ in range(10):
        loc = page.locator("#submit-button button").first
        if loc.count() and loc.is_enabled():
            break
        page.wait_for_timeout(400)

    for selector in COMMENT_SUBMIT:
        loc = page.locator(selector).first
        if loc.count():
            try:
                loc.click(timeout=8_000)
                pause(2500, 4000)
                return "commented"
            except Exception:
                continue
    try:
        page.keyboard.press("Control+Enter")
        pause(2000, 3000)
        return "commented"
    except Exception:
        return "submit missing"
def _links(page, selector):
    hrefs = page.eval_on_selector_all(
        selector, "els => els.map(e => e.getAttribute('href')).filter(Boolean)"
    )
    out = []
    for href in hrefs:
        if "/shorts/" in href:
            vid = href.split("/shorts/")[1].split("?")[0].split("/")[0]
            if vid:
                out.append("https://www.youtube.com/shorts/" + vid)
        elif "/watch" in href and "v=" in href:
            vid = href.split("v=")[1].split("&")[0]
            if vid:
                out.append("https://www.youtube.com/watch?v=" + vid)
    return out
def _video_id(url):
    if "/shorts/" in url:
        return url.split("/shorts/")[1].split("?")[0].split("/")[0]
    if "v=" in url:
        return url.split("v=")[1].split("&")[0]
    return ""

def collect_videos(page, channel_url, limit=3, source="videos"):
    base = channel_url.rstrip("/")
    video_tab = ("/videos", 'a[href*="/watch?v="]')
    shorts_tab = ("/shorts", 'a[href^="/shorts/"]')

    if source == "shorts":
        tabs = [shorts_tab, video_tab]
    elif source == "videos":
        tabs = [video_tab, shorts_tab]
    else:
        tabs = [video_tab, shorts_tab]

    videos = []
    for tab, selector in tabs:
        try:
            net.goto(page, base + tab)
            dismiss_consent(page)
            pause(1800, 2800)
            page.mouse.wheel(0, 900)
            pause(1200, 2000)
            for full in _links(page, selector):
                if full not in videos:
                    videos.append(full)
        except Exception:
            continue
        if len(videos) >= limit:
            break
    return videos[:limit]


def watch_seconds(page, seconds):
    try:
        page.wait_for_selector("video", timeout=20_000)
        page.evaluate("() => { const v = document.querySelector('video'); if (v) { v.muted = true; v.play().catch(() => {}); } }")
    except Exception:
        pass

    end = time.time() + max(1, seconds)
    while time.time() < end:
        try:
            skip = page.locator(".ytp-ad-skip-button, .ytp-skip-ad-button").first
            if skip.count():
                skip.click(timeout=1500)
        except Exception:
            pass
        try:
            paused = page.evaluate("() => { const v = document.querySelector('video'); return v ? v.paused : false; }")
            if paused:
                page.evaluate("() => document.querySelector('video')?.play()")
        except Exception:
            pass
        page.wait_for_timeout(1000)
    return "watched %ss" % seconds


def engage(page, channel_url, mode="subscribe", duration=30, source="videos", limit=3, comment=False, account=None):
    out = []
    wants_sub = mode in ("subscribe", "like_subscribe", "watch_subscribe", "full")

    if wants_sub:
        try:
            if channel_url.rstrip("/") not in page.url:
                page.goto(channel_url, wait_until="commit", timeout=90_000)
                page.wait_for_load_state("domcontentloaded", timeout=90_000)
                dismiss_consent(page)
            out.append("subscribe:" + __import__("delivery.youtube", fromlist=["subscribe"]).subscribe(page))
        except Exception as exc:
            out.append("subscribe:fail " + str(exc)[:40])

    videos = []
    if mode != "subscribe" or comment:
        videos = collect_videos(page, channel_url, 1 if mode == "subscribe" else limit, source)
        if not videos:
            out.append("no videos @" + page.url)

    for url in videos:
        out.append("url:" + url)
        try:
            net.goto(page, url)
            dismiss_consent(page)
            try:
                page.wait_for_selector("ytd-watch-metadata, #above-the-fold, video", timeout=30_000)
            except Exception:
                pass
            pause(2500, 4200)
            if mode in ("like_subscribe", "full"):
                out.append("like:" + like_current(page))
            if mode in ("watch_subscribe", "full"):
                out.append("watch:" + watch_seconds(page, duration))
            if comment:
                text = __import__("delivery.comments", fromlist=["pick_for"]).pick_for(url)
                out.append("comment[%s]:%s" % (text, comment_current(page, text)))
        except Exception as exc:
            out.append("err:" + str(exc)[:40])
    return out
