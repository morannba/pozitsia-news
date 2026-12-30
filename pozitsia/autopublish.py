"""Publish drafts automatically when they pass basic quality checks (no human step).

Drafts that fail stay in data/drafts and can still be fixed and published from the
review screen (localhost:8765). Turn off with "auto_publish": false in settings.json.

    python3 -m pozitsia.autopublish
"""
import datetime as dt
import re

from . import build
from .common import ANALYSES, DRAFTS, STORIES, load_json, log, save_json, settings
from .review import git_publish
from .verify import queue
from .names import fix_story_names

HEB = re.compile(r"[֐-׿]")
LAT = re.compile(r"[A-Za-z]")


def problems(d):
    """Return a list of reasons not to auto-publish this draft (empty = OK)."""
    out = []
    if d.get("type", "story") != "story":
        return ["analysis drafts always wait for review"]
    title, summ = d.get("title", ""), d.get("summary_center", "")
    if not (8 <= len(title) <= 160):
        out.append("title length")
    if not (80 <= len(summ) <= 900):
        out.append("summary length")
    text = " ".join(str(d.get(k, "")) for k in ("title", "summary_center", "summary_left", "summary_right",
                                                  "common", "dispute"))
    heb, lat = len(HEB.findall(text)), len(LAT.findall(text))
    if heb < 0.8 * (heb + lat):
        out.append("not mostly Hebrew (translation failed?)")
    th, tl = len(HEB.findall(title)), len(LAT.findall(title))
    if th < 0.8 * (th + tl):
        out.append("headline not in Hebrew")
    if re.search(r"[{}`]|\\n|null|undefined", text):
        out.append("model artefacts in text")
    if len(d.get("sources", [])) < settings().get("min_sources_per_story", 2):
        out.append("too few sources")
    if not d.get("common") or not d.get("dispute"):
        out.append("missing common/dispute")
    # model-free verify failures (place/number/quote not in any source) wait for the daily review;
    # the local model's own flags are only queued until its false-flag rate is known
    hard = [f for f in (d.get("verify") or {}).get("flags", [])
            if not f.get("fixed") and f.get("kind") in ("place", "number", "quote")]
    if hard:
        out.append("verify: " + ", ".join(f"{f['kind']} {f['text']}" for f in hard[:3]))
    return out


def main():
    ok, held = [], []
    for p in sorted(DRAFTS.glob("*.json")):
        d = load_json(p)
        if not d:
            continue
        why = problems(d)
        if why:
            held.append(d["id"])
            log(f"autopublish: held {d['id']}: {', '.join(why)}")
            continue
        fix_story_names(d)  # last pass on spellings/abbreviations, whatever path made the draft
        d["status"] = "published"
        d["published_at"] = dt.datetime.now().isoformat(timespec="minutes")
        d["auto"] = True
        save_json(STORIES / f"{d['id']}.json", d)
        queue(d)
        p.unlink()
        ok.append(d["id"])
    if ok:
        build.main()
        log("autopublish:", git_publish(len(ok)))
        from .indexnow import ping
        ping([f"/story/{i}.html" for i in ok])
    log(f"autopublish: {len(ok)} published, {len(held)} held for review")
    return ok, held


if __name__ == "__main__":
    main()
