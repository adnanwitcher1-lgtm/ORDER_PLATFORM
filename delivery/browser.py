import json
import time
from pathlib import Path
import os
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")
from django.conf import settings
from playwright.sync_api import sync_playwright
from . import chromeattach, fingerprint

STEALTH = """
Object.defineProperty(navigator, 'webdriver', { get: () => false });
Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
window.chrome = window.chrome || { runtime: {} };
"""

WEBRTC_BLOCK = """
(() => {
  const Original = window.RTCPeerConnection;
  function Patched(...args) {
    const pc = new Original(...args);
    pc.addEventListener('icecandidate', (event) => {
      if (!event.candidate) return;
      const c = event.candidate;
      const stripped = c.candidate
        .replace(/\\s(udp|tcp)\\s/i, ' udp ')
        .replace(/(\\s(?:[0-9]{1,3}\\.){3}[0-9]{1,3}\\s)[0-9]+/, ' 9 ');
      try { Object.defineProperty(c, 'candidate', { value: stripped }); } catch (e) {}
      try { Object.defineProperty(c, 'address', { value: null }); } catch (e) {}
    });
    return pc;
  }
  Patched.prototype = Original.prototype;
  Object.assign(Patched, Original);
  window.RTCPeerConnection = Patched;
})();
"""

ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--no-first-run",
    "--no-default-browser-check",
    "--no-service-autorun",
    "--disable-infobars",
    "--disable-notifications",
    "--mute-audio",
    "--disable-background-networking",
    "--disable-quic",
    "--disable-http2",
    "--disable-features=DnsOverHttps,OptimizationHints,Translate",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--password-store=basic",
    "--disable-session-crashed-bubble",
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
]


def proxy_config(proxy):
    if proxy is None:
        return None
    config = {"server": f"{proxy.protocol}://{proxy.host}:{proxy.port}"}
    if proxy.username:
        config["username"] = proxy.username
        config["password"] = proxy.get_password()
    return config


def _clear_locks(profile_dir: Path):
    """Windows par pichla crashed run Singleton* files chhod deta hai — naya launch hang karta hai."""
    for name in ("SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"):
        p = profile_dir / name
        try:
            if p.exists() or p.is_symlink():
                p.unlink()
        except OSError:
            pass


class BrowserSession:
    """Ek account ka isolated Chromium profile. `with` ke saath use karein."""

    def __init__(self, account_id, proxy=None, headless=None, nav_timeout=45000, attach_port=None):
        self.account_id = account_id
        self.proxy = proxy
        self.headless = settings.DELIVERY_HEADLESS if headless is None else headless
        self.nav_timeout = nav_timeout
        self.attach_port = attach_port

    def __enter__(self):
        self._playwright = sync_playwright().start()

        if self.attach_port:
            self._browser = self._playwright.chromium.connect_over_cdp(
                f"http://127.0.0.1:{self.attach_port}"
            )
            self.context = self._browser.contexts[0]
            self.context.set_default_timeout(20000)
            self.context.set_default_navigation_timeout(self.nav_timeout)
            pages = self.context.pages
            self.page = next(
                (x for x in pages if "youtube.com" in x.url),
                pages[0] if pages else self.context.new_page(),
            )
            return self
        if self.proxy is not None and not getattr(self.proxy, "country", ""):
            try:
                from . import geo

                cc, tz, _err = geo.resolve(self.proxy)
                if cc:
                    self.proxy.country = cc
                    self.proxy.timezone = tz or ""
                    self.proxy.save(update_fields=["country", "timezone"])
            except Exception:
                pass

        data = fingerprint.build(
            f"acc-{self.account_id}",
            getattr(self.proxy, "country", ""),
            getattr(self.proxy, "timezone", ""),
        )
        profile_dir = Path(settings.DELIVERY_PROFILES_DIR) / f"acc-{self.account_id}"
        profile_dir.mkdir(parents=True, exist_ok=True)
        _clear_locks(profile_dir)

        w, h = data["viewport"]["width"], data["viewport"]["height"]
        if not self.headless:
            data["scale"] = 1
            try:
                import ctypes
                user32 = ctypes.windll.user32
                sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
                w = min(w, max(900, sw - 40))
                h = min(h, max(600, sh - 140))
            except Exception:
                w, h = min(w, 1366), min(h, 720)
            data["viewport"] = {"width": w, "height": h}

        kwargs = dict(
            headless=self.headless,
            proxy=proxy_config(self.proxy),
            user_agent=data["user_agent"],
            locale=data["locale"],
            timezone_id=data["timezone"],
            viewport=data["viewport"],
            screen=data["viewport"],
            device_scale_factor=data["scale"],
            color_scheme="light",
            service_workers="allow",
            permissions=[],
            ignore_https_errors=True,
            ignore_default_args=["--enable-automation"],
            extra_http_headers={
                "Accept-Language": ", ".join(data["languages"]) + ";q=0.9",
            },
            args=ARGS + [
                f"--lang={data['locale']}",
                f"--window-size={w},{h}",
                "--window-position=0,0",
            ],
        )

        self.context = self._launch(profile_dir, kwargs)
        self.context.set_default_timeout(20000)
        self.context.set_default_navigation_timeout(self.nav_timeout)

        self.context.add_init_script(WEBRTC_BLOCK)
        self.context.add_init_script(STEALTH)
        self.context.add_init_script(
            f"Object.defineProperty(navigator, 'languages', {{ get: () => {json.dumps(list(data['languages']))} }});"
        )
        self.context.add_init_script(
            f"Object.defineProperty(navigator, 'hardwareConcurrency', {{ get: () => {data['cores']} }});"
        )
        self.context.add_init_script(
            f"""
            (() => {{
              const N = {data['noise']};
              const orig = HTMLCanvasElement.prototype.toDataURL;
              HTMLCanvasElement.prototype.toDataURL = function (...args) {{
                const ctx = this.getContext('2d');
                if (ctx && this.width && this.height && !this.__noised) {{
                  this.__noised = true;
                  ctx.save();
                  ctx.globalAlpha = 0.004;
                  ctx.fillStyle = 'rgb(' + N + ',' + N + ',' + N + ')';
                  ctx.fillRect(0, 0, this.width, this.height);
                  ctx.restore();
                }}
                return orig.apply(this, args);
              }};
            }})();
            """
        )

        vendor, renderer = data["gpu"]
        self.context.add_init_script(f"""
        (() => {{
          const V = {vendor!r}, R = {renderer!r};
          const patch = (proto) => {{
            if (!proto) return;
            const orig = proto.getParameter;
            proto.getParameter = function (p) {{
              if (p === 37445) return V;
              if (p === 37446) return R;
              return orig.call(this, p);
            }};
          }};
          patch(window.WebGLRenderingContext && WebGLRenderingContext.prototype);
          patch(window.WebGL2RenderingContext && WebGL2RenderingContext.prototype);
        }})();
        """)
        self.context.add_init_script(
            f"Object.defineProperty(navigator, 'deviceMemory', {{ get: () => {data['memory']} }});"
        )

        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        return self

    def _launch(self, profile_dir, kwargs):
        try:
            chromeattach.kill_profile(profile_dir)
        except Exception:
            pass
        channel = getattr(settings, "DELIVERY_CHANNEL", "chrome")
        if channel:
            try:
                return self._playwright.chromium.launch_persistent_context(
                    str(profile_dir), channel=channel, **kwargs
                )
            except Exception as exc:
                msg = str(exc).lower()
                if "channel" not in msg and "executable" not in msg:
                    raise
                _clear_locks(profile_dir)
                time.sleep(1)
        return self._playwright.chromium.launch_persistent_context(
            str(profile_dir), **kwargs
        )

    def __exit__(self, *exc_info):
        if self.attach_port:
            try:
                self._browser.close()
            finally:
                try:
                    self._playwright.stop()
                except Exception:
                    pass
            return
        try:
            for page in list(self.context.pages):
                try:
                    page.close(run_before_unload=False)
                except Exception:
                    pass
            self.context.close()
        except Exception:
            pass
        finally:
            try:
                self._playwright.stop()
            except Exception:
                pass