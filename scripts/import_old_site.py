"""One-time import of the old Pozitsia site (Cloudflare Worker + D1 + R2) into legacy/.

Crawls the still-running workers.dev copy, saves every page, image and the
/api/* JSON the pages load, keeping the same URL paths so old links keep working.

    python3 scripts/import_old_site.py
"""
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pozitsia.common import ROOT, http_get, http_get_bytes  # noqa: E402

BASE = "https://pozitsia.morannba-pozitsia.workers.dev"
OUT = ROOT / "legacy"
SKIP_PAGES = {"/", "/index.html", "/home.html"}  # the new site owns these
HREF_RE = re.compile(r"""(?:href|src)=["']([^"'#]+)["']""", re.I)
API_RE = re.compile(r"""fetch\(\s*['"`](/api/[^'"`?]+)""")
JSON_IMG_RE = re.compile(r'"(/(?:images|img)/[^"]+)"')


def local_path(path):
    path = path.split("?")[0]
    if path.endswith("/"):
        path += "index.html"
    p = Path(path.lstrip("/"))
    if not p.suffix and not path.startswith("/api/"):
        p = p.with_suffix(".html")
    return OUT / p


def main():
    OUT.mkdir(exist_ok=True)
    queue, seen, pages, files = ["/", "/home.html", "/api/stories"], set(), 0, 0
    while queue:
        path = queue.pop(0)
        if path in seen or len(seen) > 3000:
            continue
        seen.add(path)
        url = BASE + path
        is_page = not re.search(r"\.(jpe?g|png|gif|webp|svg|ico|css|js|woff2?)$", path, re.I) and not path.startswith(("/images/", "/img/"))
        try:
            if is_page:
                text = http_get(url, timeout=25)
            else:
                data, _ = http_get_bytes(url, timeout=40)
        except Exception as e:  # noqa: BLE001
            print("  skip", path, type(e).__name__, e)
            continue
        if is_page:
            if path.startswith("/api/"):
                local_path(path).parent.mkdir(parents=True, exist_ok=True)
                local_path(path).write_text(text, encoding="utf-8")
                links = JSON_IMG_RE.findall(text) + re.findall(r'"(/story/[^"]+)"', text)
            else:
                if path not in SKIP_PAGES:
                    lp = local_path(path)
                    lp.parent.mkdir(parents=True, exist_ok=True)
                    lp.write_text(text.replace(BASE, ""), encoding="utf-8")
                    pages += 1
                links = HREF_RE.findall(text) + API_RE.findall(text)
            for link in links:
                full = urljoin(url, link)
                u = urlparse(full)
                if u.netloc and u.netloc != urlparse(BASE).netloc:
                    continue
                if u.path and u.path not in seen:
                    queue.append(u.path)
        else:
            lp = local_path(path)
            lp.parent.mkdir(parents=True, exist_ok=True)
            lp.write_bytes(data)
            files += 1
        if (pages + files) % 25 == 0:
            print(f"  ... {pages} pages, {files} files")
    stories = json.loads((OUT / "api" / "stories").read_text(encoding="utf-8")) if (OUT / "api" / "stories").exists() else []
    print(f"done: {pages} pages, {files} images/files, {len(stories)} stories in the old feed -> legacy/")


if __name__ == "__main__":
    main()
