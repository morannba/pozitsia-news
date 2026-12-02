"""Morning run: fetch feeds -> pick hot stories -> local model drafts -> notify.

    python3 -m pozitsia.daily
"""
import datetime as dt
import shutil
import subprocess

from .archive import save_coverage
from .cluster import pick_stories
from .common import DRAFTS, STORIES, die, load_json, log, save_json, settings, sources_by_id
from .fetch import fetch_all, print_report
from .llm import ping
from .summarize import bias, make_story
from .translate import translate_items


def recent_stories(days=2):
    """(titles, paths) of recent stories and drafts, for duplicate checks and late-coverage updates."""
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    titles, paths = [], []
    for folder in (STORIES, DRAFTS):
        for p in folder.glob("*.json"):
            s = load_json(p, {})
            if s.get("type") == "story" and s.get("date", "") >= cutoff:
                titles.append(" ".join(x["title"] for x in s.get("sources", [])))
                paths.append(p)
    return titles, paths


def update_story(path, cluster, regen_left):
    """An outlet reported an already-published story later: add it.
    If it brings a side (left/right/center) the story had no outlet from, regenerate the
    summaries so that side's framing appears; otherwise just add the source."""
    s = load_json(path, {})
    have = {x["source"] for x in s.get("sources", [])}
    srcs = sources_by_id()
    new, seen = [], set()
    for a in cluster:
        if a["source"] in have or a["source"] in seen or a["source"] not in srcs:
            continue
        seen.add(a["source"])
        new.append(a)
    if new:
        # the cluster was not verified by the model: keep only articles close to the story itself
        from .cluster import cos, vectorize
        story_text = s["title"] + " " + " ".join(x["title"] for x in s["sources"])
        vecs = vectorize([{"title": story_text}] + [{"title": a["title"], "summary": a.get("summary", "")} for a in new])
        new = [a for a, v in zip(new, vecs[1:]) if cos(vecs[0], v) > 0.12]
    if not new:
        return False
    leans_before = {k for k, v in s["bias"]["count"].items() if v}
    leans_new = {srcs[a["source"]]["lean"] for a in new}
    names = ", ".join(srcs[a["source"]]["name"] for a in new)
    if (leans_new - leans_before) and regen_left > 0:
        old_arts = [{"source": x["source"], "title": x["title"], "title_orig": x.get("title_orig", ""),
                     "lang": x.get("lang", "he"), "link": x["link"], "author": x.get("author", ""),
                     "published": x.get("published"), "summary": x.get("angle", ""), "image": None}
                    for x in s["sources"]]
        try:
            fresh = make_story({"articles": old_arts + new, "event": s["title"], "category": s.get("tag", "")})
        except Exception as e:  # noqa: BLE001
            log("daily: update failed, adding sources only:", e)
            fresh = None
        if fresh:
            from .autopublish import problems
            keep = {k: s[k] for k in ("id", "date", "created", "status", "published_at", "auto") if k in s}
            if s.get("image"):
                keep["image"] = s["image"]
            fresh.update(keep)
            if not problems(fresh):
                fresh["updated_at"] = dt.datetime.now().isoformat(timespec="minutes")
                save_json(path, fresh)
                log(f"daily: updated {s['id']} with {names} (re-summarised, new side)")
                return True
            log("daily: regenerated update failed quality check, adding sources only")
    for a in new:
        s["sources"].append({"source": a["source"], "title": a["title"], "title_orig": a.get("title_orig", ""),
                             "lang": a.get("lang", "he"), "link": a["link"], "author": a.get("author", ""),
                             "published": a.get("published"), "angle": ""})
    s["bias"] = bias(s["sources"])
    s["updated_at"] = dt.datetime.now().isoformat(timespec="minutes")
    save_json(path, s)
    log(f"daily: updated {s['id']} with {names} (sources added)")
    return True


def notify(text):
    if shutil.which("osascript"):
        port = settings().get("review_port", 8765)
        subprocess.run(["osascript", "-e",
                        f'display notification "{text}" with title "פוזיציה" subtitle "localhost:{port}"'],
                       check=False)


def main():
    cfg = settings()
    try:
        ok, names = ping()
    except Exception as e:  # noqa: BLE001
        die(f"Ollama is not running ({e}). Open the Ollama app and try again.")
    if not ok:
        die(f"model {cfg.get('model')} not found in Ollama. Installed: {names}")

    items, report = fetch_all("sources")
    print_report(report)
    items = translate_items(items)
    try:
        save_coverage(items)
    except Exception as e:  # noqa: BLE001 - the archive must never stop the morning run
        log("archive: failed:", e)
    log(f"daily: {len(items)} recent articles")
    titles, paths = recent_stories()
    updates = []
    clusters = pick_stories(items, cfg.get("stories_per_day", 5), cfg.get("min_sources_per_story", 3),
                            skip_titles=titles, updates=updates)
    updated, regen_left, done_paths = 0, cfg.get("story_updates_per_run", 3), set()
    for idx, c in updates:
        if paths[idx] in done_paths:
            continue
        done_paths.add(paths[idx])
        try:
            before = regen_left
            if update_story(paths[idx], c, regen_left):
                updated += 1
                regen_left = before - 1 if before else 0
        except Exception as e:  # noqa: BLE001
            log("daily: update failed:", e)
    made = 0
    for c in clusters:
        try:
            story = make_story(c)
        except Exception as e:  # noqa: BLE001
            log("daily: story failed:", e)
            continue
        if (STORIES / f"{story['id']}.json").exists() or (DRAFTS / f"{story['id']}.json").exists():
            story["id"] += "-" + dt.datetime.now().strftime("%H%M")  # never overwrite an earlier story
        save_json(DRAFTS / f"{story['id']}.json", story)
        made += 1
        log("daily: draft ->", story["id"])
    intel_new = []
    try:
        from .intel import run as intel_run
        intel_new = intel_run(cfg.get("intel_per_run", 2))
    except Exception as e:  # noqa: BLE001
        log("daily: intel failed:", e)
    if (intel_new or updated) and not made:
        # no new stories, but new briefs: rebuild and push the site anyway
        from . import build
        from .review import git_publish
        build.main()
        log("daily:", git_publish(len(intel_new) + updated))
    if cfg.get("auto_publish", True) and made:
        from .autopublish import main as autopublish
        try:
            ok, held = autopublish()
            notify(f"{len(ok)} סיפורים פורסמו" + (f", {len(held)} מחכים לבדיקה" if held else ""))
        except Exception as e:  # noqa: BLE001
            log("daily: autopublish failed:", e)
            notify(f"הפרסום האוטומטי נכשל, {made} טיוטות מחכות לאישור")
    else:
        notify(f"{made} טיוטות מחכות לאישור" if made else "לא נמצאו היום סיפורים מתאימים")
    log(f"daily: done, {made} drafts")


if __name__ == "__main__":
    main()
