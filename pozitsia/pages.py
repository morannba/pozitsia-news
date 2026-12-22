"""Data pages built from the coverage archive (data/coverage) and the analysed stories.

1. Outlet pages  /outlet/<id>.html : what each outlet writes about, how much, and which big stories it skipped.
2. Topic add-on  : a "in the headlines" section appended to the topic pages of the main names,
                   counted over every headline in the archive, not only the analysed stories.

New outlet pages ship with noindex and stay out of the sitemap (rule: open pages to Google in small,
approved batches). To open a batch, list its ids in settings.json -> "outlet_pages_indexed".

Called from build.main() with the build module's globals, so this file has no import cycle with build.py.
"""
import datetime as dt
import re

from .archive import load_coverage
from .common import esc, heb_date, settings

MIN_HEADLINES = 300          # an outlet needs this many archived headlines for a page
BIG_STORY_SOURCES = 6        # "big story" = covered by at least this many outlets
NOINDEX = '<meta name="robots" content="noindex,follow">'

# Topic name (as on /topic/ pages) -> words that find it in a Hebrew headline.
# Matching allows Hebrew prefix letters (ו, ה, ב, ל, מ, ש, כ) and, where given, suffixes.
NAMES = {
    "גדי איזנקוט": ["איזנקוט", "אייזנקוט"],
    "בנימין נתניהו": ["נתניהו", "ביבי"],
    "דונלד טראמפ": ["טראמפ"],
    "נפתלי בנט": ["בנט"],
    "יאיר לפיד": ["לפיד"],
    "אביגדור ליברמן": ["ליברמן"],
    "איתמר בן גביר": ["בן גביר", "בן-גביר"],
    "בצלאל סמוטריץ'": ["סמוטריץ'", "סמוטריץ"],
    "יאיר גולן": ["יאיר גולן"],
    "יצחק הרצוג": ["הרצוג"],
    "חמאס": ["חמאס"],
    "חיזבאללה": ["חיזבאללה", "חזבאללה"],
    "איראן": ["איראן"],
    "שב\"כ": ["שב\"כ", "השב\"כ"],
    "צה\"ל": ["צה\"ל"],
    "יהדות התורה": ["יהדות התורה"],
}
SUFFIX = {"איראן": "(?:י|ית|ים|יות)?"}
HEB = "\u05d0-\u05ea"


def _pattern(name):
    alts = "|".join(re.escape(t) + SUFFIX.get(name, "") for t in NAMES[name])
    return re.compile(rf"(?<![{HEB}])[והבלמשכ]{{0,3}}(?:{alts})(?![{HEB}])")


PATTERNS = {n: _pattern(n) for n in NAMES}


def url_outlet(sid):
    return f"/outlet/{sid}.html"


def _noindex(html):
    return html.replace('<meta name="robots" content="max-image-preview:large">', NOINDEX, 1)


def _tag_rows(rows):
    for r in rows:
        r["_names"] = [n for n, p in PATTERNS.items() if p.search(r.get("title") or "")]
    return rows


def _pct(a, b):
    return round(100 * a / b) if b else 0


def _bar(value, top, cls=""):
    w = max(2, round(100 * value / top)) if top else 0
    return f'<span class="dp-bar {cls}"><i style="width:{w}%"></i></span>'


# ---------- outlet pages ----------

def outlet_profile(sid, src):
    facts = []
    lean5 = {"left": "שמאל", "center-left": "מרכז-שמאל", "center": "מרכז", "center-right": "מרכז-ימין",
             "right": "ימין"}.get(src.get("lean5") or src.get("lean"), "")
    if lean5:
        facts.append(("נטייה כללית", lean5))
    kind = {"news-site": "אתר חדשות", "tv": "חדשות טלוויזיה", "daily": "עיתון יומי", "sector-site": "אתר מגזרי",
            "opinion-activism": "אתר דעות ואקטיביזם", "public-broadcaster": "שידור ציבורי",
            "economic": "עיתון כלכלי"}.get(src.get("type"), "")
    if kind:
        facts.append(("סוג", kind))
    sector = {"general": "כללי", "religious-zionist": "דתי-לאומי", "haredi": "חרדי"}.get(src.get("sector"), "")
    if sector:
        facts.append(("קהל", sector))
    owner = src.get("owner") or ""
    if owner and "verify" not in owner:
        facts.append(("בעלות", owner))
    return facts


def outlet_data(sid, rows, stories, by_day):
    mine = [r for r in rows if r["source"] == sid]
    days = sorted({r["day"] for r in mine})
    lang = "en" if sum(r.get("lang") == "en" for r in mine) > len(mine) / 2 else "he"
    peers = [r for r in rows if (r.get("lang") or "he") == lang]
    # names: share of this outlet's headlines vs share across all outlets in the same language
    names = []
    for n in NAMES:
        k = sum(n in r["_names"] for r in mine)
        if k < 3:
            continue
        share = k / len(mine)
        base = sum(n in r["_names"] for r in peers) / len(peers)
        names.append({"name": n, "count": k, "share": share, "ratio": share / base if base else 0})
    names.sort(key=lambda x: -x["count"])
    active = set(days)
    in_period = [s for s in stories if s["date"] in active]
    covered = [s for s in in_period if sid in {x["source"] for x in s["sources"]}]
    missed = [s for s in in_period if len(s["sources"]) >= BIG_STORY_SOURCES and s not in covered
              and by_day.get((sid, s["date"]), 0) >= 5]
    sat = [r for r in mine if dt.date.fromisoformat(r["day"]).weekday() == 5]
    opinion = sum(r.get("kind") == "opinion" for r in mine)
    typed = sum(bool(r.get("kind")) for r in mine)
    return {"rows": mine, "days": days, "lang": lang, "names": names, "stories": in_period,
            "covered": covered, "missed": missed, "saturday": len(sat), "opinion": opinion, "typed": typed}


def render_outlet(sid, src, d, g):
    name = src["name"]
    n, days = len(d["rows"]), d["days"]
    first, last = days[0], days[-1]
    per_day = round(n / len(days))
    facts = "".join(f"<tr><th>{esc(k)}</th><td>{esc(v)}</td></tr>" for k, v in outlet_profile(sid, src))
    tiles = [(f"{n:,}", "כותרות בארכיון"), (str(per_day), "כותרות ביום, בממוצע"),
             (f"{len(d['covered'])}/{len(d['stories'])}", "סיפורים מנותחים שבהם הופיע")]
    if d["typed"] > n / 2:
        tiles.append((f"{_pct(d['opinion'], d['typed'])}%", "מהכותרות הן טורי דעה"))
    tiles_html = "".join(f'<div class="stat"><b>{v}</b><span>{esc(t)}</span></div>' for v, t in tiles)

    top = max([x["count"] for x in d["names"]] or [1])
    name_rows = "".join(
        f'<tr><td><a href="{g["url_topic"](x["name"])}">{esc(x["name"])}</a></td><td>{x["count"]}</td>'
        f'<td>{_bar(x["count"], top)}</td><td>{_pct(x["count"], n)}%</td>'
        f'<td class="{"dp-up" if x["ratio"] >= 1.3 else "dp-down" if x["ratio"] <= 0.7 else ""}">'
        f'{"פי " + format(x["ratio"], ".1f") if x["ratio"] >= 1.3 else "פחות מהממוצע" if x["ratio"] <= 0.7 else "כמו הממוצע"}</td></tr>'
        for x in d["names"][:12])
    names_sec = (f"""<section class="tp-sec"><h2>על מי {esc(name)} כותב</h2>
<p class="note">בכמה מהכותרות של {esc(name)} מופיע כל שם, ואיך זה ביחס לכל כלי התקשורת {"בעברית" if d["lang"] == "he" else "באנגלית"} במאגר.</p>
<table class="src dp-table"><tr><th>שם</th><th>כותרות</th><th></th><th>מהכותרות</th><th>ביחס לממוצע</th></tr>{name_rows}</table></section>"""
                 if name_rows else "")

    cov_rows = "".join(g["story_row"](s) for s in d["covered"][:6])
    covered_sec = (f'<section class="tp-sec"><h2>סיפורים אחרונים שבהם {esc(name)} הופיע</h2>{cov_rows}</section>'
                   if cov_rows else "")
    miss_rows = "".join(g["story_row"](s) for s in d["missed"][:8])
    missed_sec = (f"""<section class="tp-sec"><h2>סיפורים גדולים ש{esc(name)} לא הופיע בהם</h2>
<p class="note">סיפורים ש-{BIG_STORY_SOURCES} כלי תקשורת או יותר סיקרו, מימים שבהם {esc(name)} פרסם לפחות 5 כתבות במאגר. ייתכן שהכתבה פורסמה ולא הגיעה לפיד שאנחנו קוראים, אז זה סימן לבדיקה ולא הוכחה.</p>
{miss_rows}</section>""" if miss_rows else "")

    recent, seen = [], set()
    for r in sorted(d["rows"], key=lambda r: r.get("published") or r["day"], reverse=True):
        if r["title"] not in seen:
            seen.add(r["title"])
            recent.append(r)
    recent = recent[:10]
    rec_rows = "".join(f'<li><a href="{esc(r["link"])}" rel="nofollow noopener" target="_blank">{esc(r["title"])}</a>'
                       f' <span class="note">{heb_date(r["day"])}</span></li>' for r in recent)
    sat_note = ""
    if src.get("shabbat") is not None or d["lang"] == "he":
        sat_share = _pct(d["saturday"], n)
        sat_note = f"<p class=\"note\">בשבת פורסמו {sat_share}% מהכותרות של {esc(name)} במאגר.</p>"

    desc = (f"{name} בנתונים: {n:,} כותרות מ-{heb_date(first)} עד {heb_date(last)}. על מי הוא כותב יותר מאחרים, "
            f"באילו סיפורים הופיע ואילו סיפורים גדולים לא הגיעו אליו.")
    path = url_outlet(sid)
    html = g["head"](f"{name}: מה הוא מסקר ומה לא | פוזיציה", desc, path) + g["nav"]("data") + f"""
<main id="main" class="text-page data-page" style="max-width:900px"><div class="tp-kicker"><a href="/outlet/">כלי תקשורת</a> ›</div>
<h1>{esc(name)}: מה הוא מסקר ומה לא</h1>
<p class="lead">ניתוח של {n:,} כותרות ש{esc(name)} פרסם מ-{heb_date(first)} עד {heb_date(last)}, מתוך המאגר של פוזיציה.</p>
<table class="src dp-facts">{facts}</table>
<div class="stats">{tiles_html}</div>{sat_note}
{names_sec}{covered_sec}{missed_sec}
<section class="tp-sec"><h2>כותרות אחרונות</h2><ul class="dp-list">{rec_rows}</ul></section>
<p class="note">איך זה נמדד: אנחנו שומרים כל כותרת שמגיעה מהפיד של כל כלי תקשורת, כמה פעמים ביום. שמות נספרים לפי הופעה בכותרת בלבד. כלי עם פיד קטן או לא יציב ייראה כאילו סיקר פחות. <a href="/about.html#sources">המקורות ונטייתם</a> · <a href="/data/">פוזיציה דאטה</a></p>
</main>""" + g["footer"]()
    return html


def render_outlet_index(items, srcs, g):
    rows = "".join(
        f'<tr><td><a href="{url_outlet(sid)}">{esc(srcs[sid]["name"])}</a></td>'
        f'<td><span class="lean {srcs[sid]["lean"]}">{g["LEAN_HE"][srcs[sid]["lean"]]}</span></td>'
        f'<td>{len(d["rows"]):,}</td><td>{len(d["covered"])}</td></tr>' for sid, d in items)
    desc = "כל כלי התקשורת שפוזיציה עוקבת אחריהם: כמה הם מפרסמים, על מי הם כותבים ומה הם לא מסקרים."
    return g["head"]("כלי תקשורת בישראל: מי מסקר מה | פוזיציה", desc, "/outlet/") + g["nav"]("data") + f"""
<main id="main" class="text-page data-page" style="max-width:900px"><h1>כלי תקשורת</h1>
<p>לכל כלי תקשורת עמוד עם הנתונים שלו מהמאגר: על מי הוא כותב יותר מאחרים, באילו סיפורים הופיע ואילו סיפורים גדולים לא הגיעו אליו.</p>
<table class="src"><tr><th>כלי</th><th>נטייה</th><th>כותרות במאגר</th><th>סיפורים מנותחים</th></tr>{rows}</table></main>""" + g["footer"]()


# ---------- topic add-on ----------

def topic_section(name, rows, srcs, g):
    if name not in NAMES:
        return ""
    hits = [r for r in rows if name in r["_names"]]
    if len(hits) < 30:
        return ""
    he = [r for r in hits if (r.get("lang") or "he") == "he"]
    side = {"left": 0, "center": 0, "right": 0}
    for r in he:
        side[r.get("lean", "center")] = side.get(r.get("lean", "center"), 0) + 1
    tot = sum(side.values()) or 1
    b = {"l": _pct(side["left"], tot), "r": _pct(side["right"], tot)}
    b["c"] = 100 - b["l"] - b["r"]

    per_src, all_src = {}, {}
    for r in rows:
        all_src[r["source"]] = all_src.get(r["source"], 0) + 1
    for r in hits:
        per_src[r["source"]] = per_src.get(r["source"], 0) + 1
    ranked = sorted(((s, k / all_src[s]) for s, k in per_src.items() if all_src.get(s, 0) >= MIN_HEADLINES and s in srcs),
                    key=lambda x: -x[1])[:8]
    top = ranked[0][1] if ranked else 1
    src_rows = "".join(
        f'<tr><td><a href="{url_outlet(s)}">{esc(srcs[s]["name"])}</a></td><td>{_bar(v, top)}</td><td>{round(100 * v, 1)}%</td></tr>'
        for s, v in ranked)

    weeks = {}
    for r in hits:
        d = dt.date.fromisoformat(r["day"])
        wk = (d - dt.timedelta(days=(d.weekday() + 1) % 7)).isoformat()   # week starts Sunday
        weeks[wk] = weeks.get(wk, 0) + 1
    wtop = max(weeks.values())
    week_rows = "".join(f'<tr><td>השבוע של {heb_date(w)}</td><td>{_bar(k, wtop)}</td><td>{k}</td></tr>' for w, k in sorted(weeks.items()))

    def latest(lean):
        xs, seen = [], set()
        for r in sorted((r for r in he if r.get("lean") == lean), key=lambda r: r.get("published") or r["day"], reverse=True):
            if r["title"] not in seen and len(xs) < 3:
                seen.add(r["title"])
                xs.append(r)
        return "".join(f'<li><a href="{esc(r["link"])}" rel="nofollow noopener" target="_blank">{esc(r["title"])}</a>'
                       f' <span class="note">{esc(srcs.get(r["source"], {}).get("name", r["source"]))}</span></li>' for r in xs)

    first, last = min(r["day"] for r in hits), max(r["day"] for r in hits)
    return f"""<section class="tp-sec dp-topic"><h2>{esc(name)} בכותרות</h2>
<p>{len(hits):,} כותרות הזכירו את {esc(name)} מ-{heb_date(first)} עד {heb_date(last)}. כך הן מתחלקות בין כלי התקשורת בעברית לפי צד:</p>
<div class="tp-bar">{g["bias_bar"](b, big=True)}</div>
<h3>מי כותב על {esc(name)} הכי הרבה</h3><p class="note">אחוז מכל הכותרות של כל כלי, כדי שכלי גדול לא ייראה גדול רק בגלל הנפח.</p>
<table class="src dp-table">{src_rows}</table>
<h3>לפי שבוע</h3><p class="note">השבוע האחרון עוד לא הסתיים.</p><table class="src dp-table">{week_rows}</table>
<div class="dp-cols"><div><h3>כותרות אחרונות משמאל</h3><ul class="dp-list">{latest("left")}</ul></div>
<div><h3>כותרות אחרונות מימין</h3><ul class="dp-list">{latest("right")}</ul></div></div>
<p class="note">נספר לפי הופעת השם בכותרת בלבד, מתוך כל הכותרות במאגר ולא רק מהסיפורים שניתחנו.</p></section>"""


# ---------- entry point ----------

def build(g, stories, srcs):
    """Write outlet pages and return {topic name: extra html} for the topic pages."""
    rows = _tag_rows(load_coverage())
    if not rows:
        return {}
    by_day = {}
    counts = {}
    for r in rows:
        by_day[(r["source"], r["day"])] = by_day.get((r["source"], r["day"]), 0) + 1
        counts[r["source"]] = counts.get(r["source"], 0) + 1
    indexed = set(settings().get("outlet_pages_indexed") or [])
    items = []
    for sid in sorted(counts, key=lambda s: -counts[s]):
        if counts[sid] < MIN_HEADLINES or sid not in srcs:
            continue
        d = outlet_data(sid, rows, stories, by_day)
        html = render_outlet(sid, srcs[sid], d, g)
        g["write"](url_outlet(sid), html if sid in indexed else _noindex(html))
        items.append((sid, d))
    idx = render_outlet_index(items, srcs, g)
    g["write"]("/outlet/index.html", idx if indexed else _noindex(idx))
    g["OUTLET_PATHS"] = [url_outlet(s) for s, _ in items if s in indexed] + (["/outlet/"] if indexed else [])
    return {n: topic_section(n, rows, srcs, g) for n in NAMES}
