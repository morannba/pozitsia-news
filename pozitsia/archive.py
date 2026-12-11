"""Coverage archive: every article fetched each morning, kept as data (titles + links only).

This is Pozitsia's raw dataset: who covered what, when, from which side of the map.
Files: data/coverage/YYYY-MM-DD.json (committed to git, unlike data/raw).
"""
import datetime as dt

from .common import DATA, load_json, log, save_json, sources_by_id
from .method import article_kind

COVERAGE = DATA / "coverage"


def save_coverage(items):
    """Merge today's fetched articles into data/coverage/<today>.json (deduped by link)."""
    srcs = sources_by_id()
    path = COVERAGE / f"{dt.date.today():%Y-%m-%d}.json"
    rows = load_json(path, []) or []
    seen = {r["link"] for r in rows}
    added = 0
    for i in items:
        link = i.get("link", "").split("?")[0]
        if not link or link in seen:
            continue
        seen.add(link)
        rows.append({
            "source": i.get("source"),
            "lean": srcs.get(i.get("source"), {}).get("lean", "center"),
            "lang": i.get("lang", "he"),
            "title": i.get("title", ""),
            "title_orig": i.get("title_orig", ""),
            "link": link,
            "published": i.get("published"),
            "kind": article_kind(link, i.get("title_orig") or i.get("title", ""), i.get("source")),
        })
        added += 1
    save_json(path, rows)
    log(f"archive: +{added} articles -> coverage/{path.name} ({len(rows)} today)")
    return added


def load_coverage(days=None):
    files = sorted(COVERAGE.glob("*.json"))
    if days:
        cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
        files = [f for f in files if f.stem >= cutoff]
    rows = []
    for f in files:
        for r in load_json(f, []) or []:
            r["day"] = f.stem
            rows.append(r)
    return rows
