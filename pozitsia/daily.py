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
                titles.append(s.get("title", "") + " | " + " ".join(x["title"] for x in s.get("sources", [])))
                paths.append(p)
    return titles, paths


def used_links(exclude=None):
    """Links already attached to a story: an article belongs to one story only."""
    out = set()
    for folder in (STORIES, DRAFTS):
        for p in folder.glob("*.json"):
            if exclude is not None and p == exclude:
                continue
            for x in (load_json(p, {}) or {}).get("sources", []):
                out.add(x.get("link", "").split("?")[0])
    return out


def update_story(path, cluster, regen_left, verified=False):
    """An outlet reported an already-published story later: add it.
    If it brings a side (left/right/center) the story had no outlet from, regenerate the
    summaries so that side's framing appears; otherwise just add the source.
    verified=False: the articles come from an unverified cluster, so the model confirms each one
    reports the same event (same action, people, time) before it is added."""
    s = load_json(path, {})
    have = {x["source"] for x in s.get("sources", [])}
    taken = used_links(exclude=path)
    srcs = sources_by_id()
    new, seen = [], set()
    for a in cluster:
        if a["source"] in have or a["source"] in seen or a["source"] not in srcs:
            continue
        if a.get("link", "").split("?")[0] in taken:
            continue
        seen.add(a["source"])
        new.append(a)
    if new and not verified:
        from .cluster import cos, same_event, vectorize
        story_text = s["title"] + " " + " ".join(x["title"] for x in s["sources"])
        vecs = vectorize([{"title": story_text}] + [{"title": a["title"], "summary": a.get("summary", "")} for a in new])
        new = [a for a, v in zip(new, vecs[1:]) if cos(vecs[0], v) > 0.12]
        if new:
            hit = same_event(s["title"] + " | " + s.get("summary_center", "")[:200], [a["title"] for a in new])
            dropped = [a["title"][:50] for i, a in enumerate(new) if i not in hit]
            if dropped:
                log(f"daily: not the same event as {s['id']}, left out: {dropped}")
            new = [a for i, a in enumerate(new) if i in hit]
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
    from .method import article_kind
    for a in new:
        s["sources"].append({"source": a["source"], "title": a["title"], "title_orig": a.get("title_orig", ""),
                             "lang": a.get("lang", "he"), "link": a["link"], "author": a.get("author", ""),
                             "published": a.get("published"), "angle": "",
                             "kind": article_kind(a["link"], a.get("title_orig") or a["title"], a["source"])})
    s["bias"] = bias(s["sources"])
    s["updated_at"] = dt.datetime.now().isoformat(timespec="minutes")
    save_json(path, s)
    log(f"daily: updated {s['id']} with {names} (sources added)")
    return True


def backfill(limit=15, regen_left=0):
    """Add outlets that reported a published story but were missed when it was made.
    Uses the coverage archive (every fetched headline, by day). Each run checks the stories of
    the last 2 days plus up to `limit` older stories that were never checked, so the whole
    archive gets filled in over a few runs."""
    from .archive import COVERAGE
    from .cluster import cos, same_event, vectorize
    srcs = sources_by_id()
    recent = (dt.date.today() - dt.timedelta(days=2)).isoformat()
    paths = sorted(STORIES.glob("*.json"), reverse=True)
    todo, old = [], 0
    for p in paths:
        s = load_json(p, {})
        if s.get("type", "story") != "story":
            continue
        if s.get("date", "") >= recent:
            todo.append(p)
        elif not s.get("backfilled_at") and old < limit:
            todo.append(p)
            old += 1
    added = 0
    for p in todo:
        s = load_json(p, {})
        d = dt.date.fromisoformat(s["date"])
        pool = []
        for k in (d - dt.timedelta(days=1), d, d + dt.timedelta(days=1)):
            pool += load_json(COVERAGE / f"{k.isoformat()}.json", []) or []
        have = {x["source"] for x in s["sources"]}
        taken = used_links(exclude=p)
        pool = [a for a in pool if a.get("source") in srcs and a["source"] not in have
                and a.get("link", "").split("?")[0] not in taken and a.get("kind", "news") != "opinion"]
        cands = []
        if pool:
            text = s["title"] + " " + " ".join(x["title"] for x in s["sources"])
            vecs = vectorize([{"title": text}] + [{"title": a["title"]} for a in pool])
            best = {}
            for a, v in zip(pool, vecs[1:]):
                c = cos(vecs[0], v)
                if c > 0.15 and (a["source"] not in best or c > best[a["source"]][0]):
                    best[a["source"]] = (c, a)
            cands = [a for _, a in sorted(best.values(), key=lambda x: -x[0])][:12]
        if cands:
            hit = same_event(s["title"] + " | " + s.get("summary_center", "")[:200], [a["title"] for a in cands])
            new = [a for i, a in enumerate(cands) if i in hit]
            if new:
                try:
                    before = regen_left
                    if update_story(p, new, regen_left, verified=True):
                        added += 1
                        regen_left = before - 1 if before else 0
                except Exception as e:  # noqa: BLE001
                    log("backfill: failed:", e)
        s = load_json(p, {})
        s["backfilled_at"] = dt.datetime.now().isoformat(timespec="minutes")
        save_json(p, s)
    log(f"backfill: checked {len(todo)} stories, added outlets to {added}")
    return added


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
    try:
        from .method import save_health
        save_health(report)
    except Exception as e:  # noqa: BLE001
        log("health: failed:", e)
    items = translate_items(items)
    try:
        save_coverage(items)
    except Exception as e:  # noqa: BLE001 - the archive must never stop the morning run
        log("archive: failed:", e)
    log(f"daily: {len(items)} recent articles")
    titles, paths = recent_stories()
    updates = []
    taken = used_links()
    fresh = [i for i in items if i.get("link", "").split("?")[0] not in taken]
    log(f"daily: {len(items) - len(fresh)} articles already belong to a story, left out of clustering")
    clusters = pick_stories(fresh, cfg.get("stories_per_day", 5), cfg.get("min_sources_per_story", 3),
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
    try:
        updated += backfill(cfg.get("backfill_per_run", 15), regen_left)
    except Exception as e:  # noqa: BLE001
        log("daily: backfill failed:", e)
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
