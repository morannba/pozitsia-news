"""Tell Bing / Yandex / other IndexNow engines about new pages right after publishing.

    python3 -m pozitsia.indexnow /story/xxx.html ...
"""
import json
import sys
import threading
import time
import urllib.request

from .common import log, settings


def ping(paths, wait=90):
    cfg = settings()
    key = cfg.get("indexnow_key")
    if not key or not paths:
        return
    if wait:
        time.sleep(wait)  # let GitHub Pages deploy the new pages (and the key file) first
    base = cfg["site_url"].rstrip("/")
    host = base.split("//", 1)[1]
    urls = [base + p for p in paths] + [base + "/", base + "/news-sitemap.xml"]
    body = json.dumps({"host": host, "key": key, "keyLocation": f"{base}/{key}.txt", "urlList": urls}).encode()
    req = urllib.request.Request("https://api.indexnow.org/indexnow", data=body,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            log(f"indexnow: {len(urls)} urls -> HTTP {r.status}")
    except Exception as e:  # noqa: BLE001
        log("indexnow: failed:", e)


def ping_later(paths):
    threading.Thread(target=ping, args=(list(paths),), daemon=False).start()


if __name__ == "__main__":
    ping(sys.argv[1:], wait=0)
