"""Morning run: fetch feeds -> pick hot stories -> local model drafts -> notify.

    python3 -m pozitsia.daily
"""
import datetime as dt
import shutil
import subprocess

from .archive import save_coverage
from .cluster import pick_stories
from .common import DRAFTS, STORIES, die, load_json, log, save_json, settings
from .fetch import fetch_all, print_report
from .llm import ping
from .summarize import make_story
from .translate import translate_items


def recent_titles(days=2):
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    titles = []
    for folder in (STORIES, DRAFTS):
        for p in folder.glob("*.json"):
            s = load_json(p, {})
            if s.get("type") == "story" and s.get("date", "") >= cutoff:
                titles.append(" ".join(x["title"] for x in s.get("sources", [])))
    return titles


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
    clusters = pick_stories(items, cfg.get("stories_per_day", 5), cfg.get("min_sources_per_story", 3),
                            skip_titles=recent_titles())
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
    if intel_new and not made:
        # no new stories, but new briefs: rebuild and push the site anyway
        from . import build
        from .review import git_publish
        build.main()
        log("daily:", git_publish(len(intel_new)))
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
