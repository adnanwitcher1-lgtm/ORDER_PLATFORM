import re

import requests
from django.conf import settings

API = "https://www.googleapis.com/youtube/v3/channels"


def lookup(url):
    """(title, channel_id, subscribers) — na mile to ("", "", 0)."""
    key = getattr(settings, "YOUTUBE_API_KEY", "")
    if not key:
        return "", "", 0

    params = {"part": "snippet,statistics", "key": key}
    handle = re.search(r"/@([A-Za-z0-9._-]+)", url)
    if handle:
        params["forHandle"] = handle.group(1)
    elif "/channel/" in url:
        params["id"] = url.split("/channel/")[1].split("/")[0].split("?")[0]
    else:
        return "", "", 0

    try:
        data = requests.get(API, params=params, timeout=20).json()
    except requests.RequestException:
        return "", "", 0

    items = data.get("items") or []
    if not items:
        return "", "", 0

    item = items[0]
    subs = int((item.get("statistics") or {}).get("subscriberCount") or 0)
    return item["snippet"]["title"], item["id"], subs