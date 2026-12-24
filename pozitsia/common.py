"""Shared helpers: paths, config, HTTP, text cleanup. Standard library only."""
import datetime as dt
import gzip
import hashlib
import html
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
DATA = ROOT / "data"
RAW = DATA / "raw"
DRAFTS = DATA / "drafts"
STORIES = DATA / "stories"
ANALYSES = DATA / "analyses"
INTEL = DATA / "intel"        # short intelligence-style briefs from research institutes
REJECTED = DATA / "rejected"
SITE = ROOT / "docs"          # GitHub Pages serves this folder
TEMPLATES = ROOT / "templates"
LOGS = ROOT / "logs"

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

for d in (RAW, DRAFTS, STORIES, ANALYSES, REJECTED, LOGS):
    d.mkdir(parents=True, exist_ok=True)


def load_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def settings():
    """config/settings.json, with one-off overrides from the POZITSIA_SETTINGS env var (JSON), e.g. a catch-up run."""
    cfg = load_json(CONFIG / "settings.json", {})
    extra = os.environ.get("POZITSIA_SETTINGS")
    if extra:
        cfg.update(json.loads(extra))
    return cfg


def sources_config():
    return load_json(CONFIG / "sources.json", {})


def sources_by_id():
    return {s["id"]: s for s in sources_config().get("sources", [])}


def log(*parts):
    line = f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] " + " ".join(str(p) for p in parts)
    print(line, flush=True)
    with open(LOGS / f"{dt.date.today():%Y-%m}.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def http_get(url, timeout=20, max_bytes=3_000_000):
    """Fetch text. Falls back to the system curl, which handles redirects (308),
    TLS 1.3-only servers and odd gzip better than the old macOS Python."""
    try:
        return _urllib_get(url, timeout, max_bytes)
    except Exception as first:  # noqa: BLE001
        if not shutil.which("curl"):
            raise
        r = subprocess.run(["curl", "-sSL", "--compressed", "--max-time", str(timeout), "-A", UA,
                            "-H", "Accept-Language: he,en;q=0.8", "--fail", url],
                           capture_output=True, timeout=timeout + 5)
        if r.returncode != 0 or not r.stdout:
            raise first
        for enc in ("utf-8", "windows-1255"):
            try:
                return r.stdout.decode(enc)
            except UnicodeDecodeError:
                continue
        return r.stdout.decode("utf-8", "replace")


def _urllib_get(url, timeout, max_bytes):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/rss+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "he,en;q=0.8",
        "Accept-Encoding": "gzip",
    })
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        body = r.read(max_bytes)
        if r.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        charset = r.headers.get_content_charset()
    for enc in filter(None, [charset, "utf-8", "windows-1255"]):
        try:
            return body.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return body.decode("utf-8", "replace")


def http_get_bytes(url, timeout=20, max_bytes=8_000_000):
    url = urllib.parse.quote(url, safe=":/?&=%#+@,;~")  # Hebrew file names in image URLs
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(max_bytes), r.headers.get_content_type()


TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")


def strip_html(s):
    if not s:
        return ""
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s)
    s = TAG_RE.sub(" ", s)
    return WS_RE.sub(" ", html.unescape(s)).strip()


def esc(s):
    return html.escape(s or "", quote=True)


def short_hash(s, n=8):
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:n]


def slugify_en(s, fallback):
    s = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")
    s = "-".join(s.split("-")[:7])
    return s or fallback


HEB_MONTHS = ["ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי",
              "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר"]


def heb_date(d):
    if isinstance(d, str):
        d = dt.date.fromisoformat(d[:10])
    return f"{d.day} ב{HEB_MONTHS[d.month - 1]} {d.year}"


def die(msg):
    log("ERROR:", msg)
    sys.exit(1)
