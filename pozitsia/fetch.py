"""Pull RSS/Atom feeds from every outlet and save the recent items.

    python3 -m pozitsia.fetch            # news outlets -> data/raw/YYYY-MM-DD.json
    python3 -m pozitsia.fetch --check    # just report which feeds work
"""
import datetime as dt
import email.utils
import re
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

from .common import RAW, http_get, log, save_json, settings, sources_config, strip_html

MEDIA_NS = "{http://search.yahoo.com/mrss/}"
ATOM = "{http://www.w3.org/2005/Atom}"
CONTENT = "{http://purl.org/rss/1.0/modules/content/}"
DC = "{http://purl.org/dc/elements/1.1/}"
RSS1 = "{http://purl.org/rss/1.0/}"
IMG_RE = re.compile(r"""<img[^>]+src=["']([^"']+)["']""", re.I)


def _parse_date(s):
    if not s:
        return None
    s = s.strip()
    try:
        d = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone(dt.timedelta(hours=2)))
    return d.astimezone(dt.timezone.utc)


def _text(el, *names):
    for n in names:
        x = el.find(n)
        if x is not None and (x.text or "").strip():
            return x.text.strip()
    return ""


def _image(item, raw_desc):
    for tag in (MEDIA_NS + "content", MEDIA_NS + "thumbnail", "enclosure"):
        for x in item.iter(tag):
            url = x.get("url")
            typ = x.get("type", "image")
            if url and ("image" in typ or tag != "enclosure"):
                return url
    m = IMG_RE.search(raw_desc or "")
    return m.group(1) if m else ""


def parse_feed(xml_text):
    xml_text = xml_text.lstrip("﻿ \n\r\t")
    xml_text = re.sub(r"&(?!(?:[a-zA-Z]+|#\d+|#x[0-9a-fA-F]+);)", "&amp;", xml_text)
    root = ET.fromstring(xml_text)
    items = []
    for it in list(root.iter("item")) + list(root.iter(RSS1 + "item")):
        raw_desc = _text(it, "description", CONTENT + "encoded", RSS1 + "description")
        items.append({
            "title": strip_html(_text(it, "title", RSS1 + "title")),
            "link": _text(it, "link", "guid", RSS1 + "link"),
            "summary": strip_html(raw_desc)[:800],
            "published": _parse_date(_text(it, "pubDate", DC + "date")),
            "author": strip_html(_text(it, DC + "creator", "author")),
            "image": _image(it, raw_desc),
        })
    for it in root.iter(ATOM + "entry"):
        link = ""
        for l in it.findall(ATOM + "link"):
            if l.get("rel", "alternate") == "alternate":
                link = l.get("href", "")
        raw_desc = _text(it, ATOM + "summary", ATOM + "content")
        items.append({
            "title": strip_html(_text(it, ATOM + "title")),
            "link": link,
            "summary": strip_html(raw_desc)[:800],
            "published": _parse_date(_text(it, ATOM + "updated", ATOM + "published")),
            "author": strip_html(_text(it, ATOM + "author/" + ATOM + "name")),
            "image": _image(it, raw_desc),
        })
    return [i for i in items if i["title"] and i["link"]]


def fetch_source(src):
    out, errors = [], []
    for url in src.get("feeds", []):
        try:
            for it in parse_feed(http_get(url)):
                it["source"] = src["id"]
                out.append(it)
        except Exception as e:  # noqa: BLE001 - one bad feed must not stop the run
            errors.append(f"{url}: {type(e).__name__}: {e}")
    return src, out, errors


def fetch_all(kind="sources", hours_back=None):
    cfg = sources_config()
    srcs = cfg.get(kind, [])
    hours_back = hours_back or settings().get("hours_back", 30)
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours_back)
    items, report = [], []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for src, its, errs in ex.map(fetch_source, srcs):
            fresh = [i for i in its if i["published"] is None or i["published"] >= cutoff]
            report.append((src["id"], len(its), len(fresh), errs))
            items.extend(fresh)
    seen, uniq = set(), []
    for i in items:
        key = i["link"].split("?")[0]
        if key in seen:
            continue
        seen.add(key)
        i["published"] = i["published"].isoformat() if i["published"] else None
        uniq.append(i)
    return uniq, report


def print_report(report):
    log("fetch: " + ", ".join(f"{sid} {fresh}/{total}" for sid, total, fresh, _ in report))
    for sid, total, fresh, errs in report:
        status = "OK " if total else "BAD"
        print(f"  {status} {sid:<12} {total:>3} items, {fresh:>3} recent")
        for e in errs:
            print(f"        ! {e[:160]}")


def main():
    if "--check" in sys.argv:
        for kind in ("sources", "institutes"):
            print(f"== {kind}")
            _, report = fetch_all(kind, hours_back=24 * 14)
            print_report(report)
        return
    items, report = fetch_all("sources")
    print_report(report)
    path = RAW / f"{dt.date.today():%Y-%m-%d}.json"
    save_json(path, items)
    log(f"fetch: {len(items)} recent items -> {path.name}")


if __name__ == "__main__":
    main()
