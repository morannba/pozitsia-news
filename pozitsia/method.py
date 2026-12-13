"""Pozitsia methodology v1 (draft): article types, feed health, coverage base rates and blindspots.

Everything here is plain counting over data/ files, so every label can be explained and
re-computed. The local model is not asked about leanings or blindspots.

    python3 -m pozitsia.method            # print the blindspot evaluation of recent stories
"""
import datetime as dt
import math
import re
from collections import Counter, defaultdict

from .common import DATA, load_json, log, save_json, sources_by_id

HEALTH = DATA / "health"
IL = dt.timezone(dt.timedelta(hours=2))  # Israel standard time; good enough for Shabbat windows in winter

# ---------- article type ----------
OPINION_URL = re.compile(r"/(opinion|opinions|op-ed|columns?|commentisfree|blogs?|articles-and-opinions|"
                         r"journalists/opinions|personal-column)/|ty-article-opinion", re.I)
OPINION_HOST = re.compile(r"^https?://(blogs\.|opinion\.)", re.I)
OPINION_TITLE = re.compile(r"[|/]\s*(טור|טור דעה|דעה|פרשנות|מאמר|ניתוח)\s*$|^(opinion|analysis|editorial)\s*[:|]", re.I)
LIVE_URL = re.compile(r"/live/|/liveblog|/live-", re.I)
LIVE_TITLE = re.compile(r"עדכונים שוטפים|כל העדכונים|^live\b|\blive updates\b", re.I)
# outlets whose whole feed is opinion: none today; set "kind": "opinion" on a source in sources.json to add one


def article_kind(link, title, source=None):
    """news | opinion | live. Rules only (URL section, labelled headline), never the model."""
    src = (sources_by_id().get(source) or {}) if source else {}
    if src.get("kind") == "opinion":
        return "opinion"
    link, title = link or "", title or ""
    if OPINION_HOST.search(link) or OPINION_URL.search(link) or OPINION_TITLE.search(title):
        return "opinion"
    if LIVE_URL.search(link) or LIVE_TITLE.search(title):
        return "live"
    return "news"


# ---------- outlet sides ----------
SIDE = {"left": "left", "center-left": "left", "center": "center", "center-right": "right", "right": "right"}


def lean5(src):
    return src.get("lean5") or src.get("lean", "center")


def side(src):
    """left | center | right for blindspot counting. A low-confidence 'center-left/right' counts as center,
    so a guess about a leaning can never by itself make a story look one-sided."""
    l5 = lean5(src)
    if src.get("confidence") == "low" and l5 in ("center-left", "center-right"):
        return "center"
    return SIDE.get(l5, "center")


def israeli(src):
    """Israeli outlets in Hebrew count for blindspots; international outlets are a separate lane."""
    return src.get("lang", "he") == "he" and src.get("sector", "general") != "international"


# ---------- feed health ----------
def save_health(report):
    """report: [(source_id, total, fresh, errors)] from fetch_all. One row per run in data/health/<day>.json."""
    path = HEALTH / f"{dt.date.today():%Y-%m-%d}.json"
    rows = load_json(path, []) or []
    rows.append({"time": dt.datetime.now().isoformat(timespec="minutes"),
                 "sources": {sid: {"total": total, "fresh": fresh, "errors": len(errs),
                                   **({"error": "; ".join(e[:160] for e in errs[:2])} if errs else {})}
                             for sid, total, fresh, errs in report}})
    save_json(path, rows)
    bad = [sid for sid, total, _, _ in report if not total]
    if bad:
        log("health: feeds returned nothing:", ", ".join(bad))


def active_by_day(min_items=5):
    """{day: set(outlet ids)} that published at least min_items in the coverage archive that day
    (the archive covers every day since 2026-11-29, so this also works for old stories)."""
    from .archive import COVERAGE
    out = {}
    for f in COVERAGE.glob("*.json"):
        c = Counter(r.get("source") for r in load_json(f, []) or [])
        out[f.stem] = {s for s, n in c.items() if n >= min_items}
    for f in HEALTH.glob("*.json"):  # a feed that failed every run that day is not active
        rows = load_json(f, []) or []
        if rows:
            dead = {sid for sid in rows[0]["sources"] if all(not r["sources"].get(sid, {}).get("total") for r in rows)}
            out[f.stem] = out.get(f.stem, set()) - dead
    return out


# ---------- Shabbat ----------
def in_shabbat(when):
    """Friday 16:00 to Saturday 19:00 Israel time (covers candle lighting and havdala all year, roughly)."""
    if not when:
        return False
    try:
        t = dt.datetime.fromisoformat(str(when).replace("Z", "+00:00"))
    except ValueError:
        return False
    if t.tzinfo is None:
        t = t.replace(tzinfo=IL)
    t = t.astimezone(IL)
    return (t.weekday() == 4 and t.hour >= 16) or (t.weekday() == 5 and t.hour < 19)


def first_report(s):
    times = sorted(x.get("published") for x in s.get("sources", []) if x.get("published"))
    return times[0] if times else None


# ---------- base rates and blindspots ----------
SETTINGS = {
    "window_days": 30,      # base rates from the stories of the last 30 days
    "min_israeli": 4,       # at least 4 Israeli (Hebrew) outlets reported the event, news pieces only
    "min_heavy_side": 3,    # at least 3 of them on the side that covered it
    "min_quiet_active": 2,  # at least 2 outlets of the quiet side were active that day
    "p_absence": 0.05,      # chance that the quiet side missed it by accident must be below 5%
    "volume_ratio": 0.4,    # volume gap: quiet side covered at under 40% of its expected rate...
    "settle_hours": 24,     # labels are final 24 hours after the first report
}


GAP_KINDS = ("absence", "volume", "one_sided")


def news_sources(s):
    """Sources that count as coverage: opinion pieces are an angle, not a report."""
    return [x for x in s.get("sources", [])
            if (x.get("kind") or article_kind(x.get("link"), x.get("title_orig") or x.get("title"), x.get("source"))) != "opinion"]


def base_rates(stories, active=None, today=None):
    """p_o = share of recent stories that outlet o reported, among stories on days o was active.
    Laplace-smoothed ((k+1)/(n+2)) so a new outlet starts near 0.5, not 0 or 1."""
    srcs = sources_by_id()
    active = active if active is not None else active_by_day()
    today = today or dt.date.today()
    cutoff = (today - dt.timedelta(days=SETTINGS["window_days"])).isoformat()
    k, n = Counter(), Counter()
    for s in stories:
        if s.get("type", "story") != "story" or s["date"] < cutoff:
            continue
        have = {x["source"] for x in news_sources(s)}
        for o in active.get(s["date"], set()) | have:
            if o in srcs:
                n[o] += 1
                k[o] += o in have
    return {o: (k[o] + 1) / (n[o] + 2) for o in srcs}


def evaluate(s, rates, active, now=None):
    """Blindspot evaluation of one story. Returns a dict that is saved with the story and shown
    to readers: kind = absence | volume | none | pending | too_small, plus every number used."""
    srcs = sources_by_id()
    now = now or dt.datetime.now(IL)
    day = s["date"]
    have = {x["source"] for x in news_sources(s) if x["source"] in srcs and israeli(srcs[x["source"]])}
    shabbat = in_shabbat(first_report(s))
    pool = (active.get(day, set()) | have)
    pool = {o for o in pool if o in srcs and israeli(srcs[o])
            and not (shabbat and srcs[o].get("shabbat") is False and o not in have)}
    by_side = defaultdict(lambda: {"covered": [], "silent": [], "expected": 0.0, "p0": 1.0})
    for o in sorted(pool):
        sd = side(srcs[o])
        b = by_side[sd]
        p = rates.get(o, 0.5)
        b["expected"] += p
        if o in have:
            b["covered"].append(o)
        else:
            b["silent"].append(o)
            b["p0"] *= (1 - p)
    out = {"kind": "none", "shabbat": shabbat, "sides": {}}
    for sd in ("left", "center", "right"):
        b = by_side[sd]
        obs = len(b["covered"])
        out["sides"][sd] = {"covered": b["covered"], "silent": b["silent"], "expected": round(b["expected"], 2),
                            "ratio": round(obs / b["expected"], 2) if b["expected"] else None}
    L, R = out["sides"]["left"], out["sides"]["right"]
    if len(have) < SETTINGS["min_israeli"]:
        out["kind"] = "too_small"
        return out
    for quiet, heavy, name in ((L, R, "left"), (R, L, "right")):
        if len(heavy["covered"]) < SETTINGS["min_heavy_side"]:
            continue
        if len(quiet["covered"]) + len(quiet["silent"]) < SETTINGS["min_quiet_active"]:
            continue
        if not quiet["covered"]:
            p0 = math.prod(1 - rates.get(o, 0.5) for o in quiet["silent"])
            # absence = silence that is unlikely by chance; one_sided = silence we report as a plain fact,
            # without calling it a blindspot, because with few outlets on that side it can easily be chance
            out.update(kind="absence" if p0 < SETTINGS["p_absence"] else "one_sided", missing=name, p_chance=round(p0, 4))
        elif (quiet["ratio"] or 0) < SETTINGS["volume_ratio"] and (heavy["ratio"] or 0) >= 1:
            out.update(kind="volume", missing=name)
    first = first_report(s)
    if out["kind"] in GAP_KINDS and first:
        try:
            t = dt.datetime.fromisoformat(first.replace("Z", "+00:00"))
            if t.tzinfo is None:
                t = t.replace(tzinfo=IL)
            settle = SETTINGS["settle_hours"] + (24 if shabbat else 0)
            if now - t < dt.timedelta(hours=settle):
                out["pending_kind"], out["kind"] = out["kind"], "pending"
        except ValueError:
            pass
    return out


def evaluate_all(stories, now=None):
    active = active_by_day()
    rates = base_rates(stories, active)
    for s in stories:
        if s.get("type", "story") == "story":
            s["_bs"] = evaluate(s, rates, active, now)
    return rates


def main():
    from .common import STORIES
    stories = [load_json(p) for p in sorted(STORIES.glob("*.json"))]
    stories = [s for s in stories if s and s.get("status") == "published"]
    rates = evaluate_all(stories)
    srcs = sources_by_id()
    print("base rates:", ", ".join(f"{o} {p:.2f}" for o, p in sorted(rates.items(), key=lambda x: -x[1]) if israeli(srcs[o])))
    c = Counter(s["_bs"]["kind"] for s in stories)
    print("kinds:", dict(c))
    for s in sorted(stories, key=lambda s: s["date"], reverse=True):
        b = s["_bs"]
        if b["kind"] in GAP_KINDS + ("pending",):
            print(f"{s['date']} {b['kind']:<8} missing={b.get('missing', b.get('pending_kind'))} "
                  f"p={b.get('p_chance', '-')} {s['title'][:60]}")


if __name__ == "__main__":
    main()
