"""Monthly coverage report: "who covered what" in one month, from data/ only.

Plain counting over the coverage archive and the published stories, using the blindspot
rules in method.py, so every number in the report can be re-computed by anyone with the data.
Writes reports/<YYYY-MM>.html (Hebrew, self-contained), .md and .json. Nothing under docs/.

    python3 -m pozitsia.report 2026-12                 # whole month
    python3 -m pozitsia.report 2026-12 --until 2026-12-17   # draft, part of a month
"""
import argparse
import datetime as dt
import html
from collections import Counter, defaultdict

from .archive import COVERAGE
from .cluster import cos, vectorize
from .common import ROOT, STORIES, load_json, save_json, sources_by_id
from .method import GAP_KINDS, active_by_day, evaluate_all, israeli, news_sources, side

REPORTS = ROOT / "reports"
MIN_PER_DAY = 10     # articles a day in the feed, below this an outlet is not ranked
MIN_RATE = 0.10      # matched to at least 10% of events, below this the feed likely does not match
USUAL_RATE = 0.40    # "did not cover" lists only outlets that usually cover at least 40% of events
SIDE_HE = {"left": "שמאל", "center": "מרכז", "right": "ימין"}
KIND_HE = {"absence": "התעלמות (לא סביר שבמקרה)", "one_sided": "סוקר רק בצד אחד",
           "volume": "סיקור דל בצד אחד"}
MONTH_HE = ["", "ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי", "אוגוסט",
            "ספטמבר", "אוקטובר", "נובמבר", "דצמבר"]


def month_days(month, until=None):
    y, m = map(int, month.split("-"))
    first = dt.date(y, m, 1)
    last = (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1))
    if until:
        last = min(last, dt.date.fromisoformat(until))
    return first, last


def load_stories():
    out = [load_json(p) for p in sorted(STORIES.glob("*.json"))]
    return [s for s in out if s and s.get("status") == "published" and s.get("type", "story") == "story"]


def distinct(rows, key=lambda x: x, n=10, threshold=0.3):
    """First n rows whose story is not a near-duplicate (similar headline within a day) of one already kept.
    The pipeline sometimes opens two stories for one event; a report should list the event once."""
    kept = []
    for row in rows:
        s = key(row)
        v = vectorize([{"title": s["title"]}, *[{"title": key(k)["title"]} for k in kept]])
        d = dt.date.fromisoformat(s["date"])
        if any(abs((dt.date.fromisoformat(key(k)["date"]) - d).days) <= 1 and cos(v[0], v[i + 1]) > threshold
               for i, k in enumerate(kept)):
            continue
        kept.append(row)
        if len(kept) == n:
            break
    return kept


def build(month, until=None):
    first, last = month_days(month, until)
    lo, hi = first.isoformat(), last.isoformat()
    srcs = sources_by_id()
    il = {o for o, s in srcs.items() if israeli(s)}

    # whole archive for base rates (30-day window), month for the report
    all_stories = load_stories()
    end = dt.datetime.combine(last + dt.timedelta(days=1), dt.time(12), tzinfo=dt.timezone.utc)
    evaluate_all(all_stories, now=end)
    stories = [s for s in all_stories if lo <= s["date"] <= hi]
    active = active_by_day()

    # 1. archive volume
    arts = Counter()
    kinds = Counter()
    days = 0
    for f in sorted(COVERAGE.glob("*.json")):
        if lo <= f.stem <= hi:
            days += 1
            for r in load_json(f, []) or []:
                arts[r.get("source")] += 1
                kinds[r.get("kind", "news")] += 1

    # 2. per-outlet coverage rate: of the month's stories on days the outlet was active
    rate = {}
    for o in il:
        n = k = 0
        for s in stories:
            have = {x["source"] for x in news_sources(s)}
            if o in active.get(s["date"], set()) or o in have:
                n += 1
                k += o in have
        if n >= 10:
            rate[o] = (k, n)
    # an outlet is measurable when its feed is big enough and actually matches events; otherwise a low
    # rate says more about the feed than about the newsroom, so it is listed apart and not ranked
    per_day = {o: arts.get(o, 0) / max(days, 1) for o in il}
    small = {o for o, (k, n) in rate.items() if per_day[o] < MIN_PER_DAY or k / n < MIN_RATE}
    measured = {o: v for o, v in rate.items() if o not in small}

    # 3. gaps (blindspot rules from method.py)
    gaps = [s for s in stories if s["_bs"]["kind"] in GAP_KINDS]
    gap_by_missing = Counter((s["_bs"]["kind"], s["_bs"].get("missing")) for s in gaps)

    # 4. side split per story: share of each side's active Israeli outlets that covered it
    def side_share(s):
        b = s["_bs"]["sides"]
        out = {}
        for sd in ("left", "right"):
            tot = len(b[sd]["covered"]) + len(b[sd]["silent"])
            out[sd] = (len(b[sd]["covered"]) / tot) if tot else None
            out[sd + "_n"] = (len(b[sd]["covered"]), tot)
        return out

    split = []
    for s in stories:
        sh = side_share(s)
        if sh["left"] is not None and sh["right"] is not None and s["_bs"]["kind"] != "too_small":
            split.append((sh["right"] - sh["left"], s, sh))
    right_heavy = distinct(sorted([x for x in split if x[0] > 0], key=lambda x: -x[0]), key=lambda x: x[1], n=8)
    left_heavy = distinct(sorted([x for x in split if x[0] < 0], key=lambda x: x[0]), key=lambda x: x[1], n=8)

    # 5. biggest stories
    def n_il(s):
        return len({x["source"] for x in news_sources(s) if x["source"] in il})
    top = distinct(sorted(stories, key=lambda s: (-n_il(s), s["date"])), n=10)

    # 6. per outlet: which of the 10 biggest stories it skipped
    skipped = defaultdict(list)
    for s in top:
        have = {x["source"] for x in news_sources(s)}
        for o, (k, n) in measured.items():
            if k / n >= USUAL_RATE and o in active.get(s["date"], set()) and o not in have:
                skipped[o].append(s)

    return {
        "month": month, "from": lo, "to": hi, "partial": bool(until) and hi < month_days(month)[1].isoformat(),
        "days": days, "articles": sum(arts.values()), "outlets": len([o for o in arts if arts[o]]),
        "articles_il": sum(n for o, n in arts.items() if o in il), "opinion": kinds.get("opinion", 0),
        "stories": len(stories), "avg_il": round(sum(n_il(s) for s in stories) / max(len(stories), 1), 1),
        "rate": measured, "small": sorted(small, key=lambda o: -per_day[o]), "arts": arts, "gaps": gaps, "gap_counts": gap_by_missing,
        "right_heavy": right_heavy, "left_heavy": left_heavy, "top": top, "skipped": skipped,
        "n_il": n_il, "srcs": srcs,
    }


# ---------- output ----------
def name(srcs, o):
    return srcs.get(o, {}).get("name", o)


def pct(x):
    return f"{round(100 * x)}%"


def story_link(s):
    return f"https://pozitsia.co.il/story/{s['id']}.html"


def to_json(r):
    srcs = r["srcs"]
    return {
        "month": r["month"], "from": r["from"], "to": r["to"], "partial": r["partial"],
        "totals": {k: r[k] for k in ("days", "articles", "articles_il", "opinion", "outlets", "stories", "avg_il")},
        "outlet_coverage": [{"outlet": o, "name": name(srcs, o), "side": side(srcs[o]), "covered": k, "of": n,
                             "articles": r["arts"].get(o, 0)}
                            for o, (k, n) in sorted(r["rate"].items(), key=lambda x: -x[1][0] / x[1][1])],
        "gaps": [{"story": s["id"], "title": s["title"], "date": s["date"], **{k: s["_bs"].get(k) for k in
                  ("kind", "missing", "p_chance")}, "sides": s["_bs"]["sides"]} for s in r["gaps"]],
        "top": [{"story": s["id"], "title": s["title"], "date": s["date"], "israeli_outlets": r["n_il"](s)}
                for s in r["top"]],
    }


def render_html(r):
    srcs = r["srcs"]
    e = html.escape
    y, m = map(int, r["month"].split("-"))
    title = f"מי סיקר מה: {MONTH_HE[m]} {y}"
    d1, d2 = dt.date.fromisoformat(r["from"]), dt.date.fromisoformat(r["to"])
    period = f"{d1.day}.{d1.month}–{d2.day}.{d2.month}.{d2.year}"
    P = []
    P.append(f"<h1>{e(title)}</h1><p class=sub>דוח סיקור חודשי של פוזיציה · {period}"
             + (" · <b>טיוטה, חלק מהחודש</b>" if r["partial"] else "") + "</p>")

    P.append("<h2>במספרים</h2><div class=kpis>")
    for v, l in ((f"{r['articles']:,}", "כתבות נאספו"), (r["outlets"], "כלי תקשורת"),
                 (r["stories"], "אירועים נותחו"), (r["avg_il"], "כלים ישראליים בממוצע לאירוע"),
                 (len(r["gaps"]), "אירועים שסוקרו בעיקר בצד אחד")):
        P.append(f"<div><b>{v}</b><span>{l}</span></div>")
    P.append("</div>")

    # outlet table
    P.append("<h2>כמה מהאירועים כל כלי סיקר</h2><p>מתוך האירועים של החודש שקרו בימים שבהם הכלי פרסם. "
             "כתבות דעה לא נספרות כסיקור. האחוז מודד את מה שמופיע בפיד שאנחנו אוספים מהכלי: "
             "כלי שהפיד שלו קטן או חלקי ייראה כאילו סיקר פחות.</p><table><tr><th>כלי</th><th>צד</th><th>סיקר</th><th></th></tr>")
    for o, (k, n) in sorted(r["rate"].items(), key=lambda x: -x[1][0] / x[1][1]):
        sd = side(srcs[o])
        P.append(f"<tr><td>{e(name(srcs, o))}</td><td><span class='tag {sd}'>{SIDE_HE[sd]}</span></td>"
                 f"<td>{round(r['arts'].get(o, 0) / max(r['days'], 1))}</td><td>{k} מתוך {n}</td><td class=barcell><span class='bar {sd}' style='width:{round(100*k/n)}%'></span>"
                 f"<em>{pct(k/n)}</em></td></tr>")
    P.append("</table>")
    if r["small"]:
        P.append("<p class=note>לא דורגו, כי הפיד שאנחנו אוספים מהם קטן מדי או לא תואם לאירועים: "
                 + e(", ".join(name(srcs, o) for o in r["small"])) + ".</p>")

    # side gaps
    def split_table(rows, heading, lead):
        if not rows:
            return
        P.append(f"<h2>{heading}</h2><p>{lead}</p><table><tr><th>תאריך</th><th>אירוע</th>"
                 "<th>ימין</th><th>שמאל</th></tr>")
        for _, s, sh in rows:
            d = dt.date.fromisoformat(s["date"])
            P.append(f"<tr><td>{d.day}.{d.month}</td><td><a href='{story_link(s)}'>{e(s['title'])}</a></td>"
                     f"<td>{sh['right_n'][0]} מתוך {sh['right_n'][1]}</td><td>{sh['left_n'][0]} מתוך {sh['left_n'][1]}</td></tr>")
        P.append("</table>")

    split_table(r["right_heavy"], "אירועים שהימין סיקר והשמאל פחות",
                "כמה כלים ישראליים מכל צד סיקרו את האירוע, מתוך הכלים של אותו צד שפרסמו באותו יום.")
    split_table(r["left_heavy"], "אירועים שהשמאל סיקר והימין פחות", "אותה שיטה, בכיוון ההפוך.")

    # biggest stories and who skipped them
    P.append("<h2>10 האירועים הגדולים, ומי לא סיקר</h2><table><tr><th>תאריך</th><th>אירוע</th>"
             "<th>כלים</th><th>לא סיקרו (מבין כלים שמסקרים בדרך כלל 40% ומעלה מהאירועים)</th></tr>")
    for s in r["top"]:
        d = dt.date.fromisoformat(s["date"])
        miss = [o for o in r["skipped"] if s in r["skipped"][o]]
        P.append(f"<tr><td>{d.day}.{d.month}</td><td><a href='{story_link(s)}'>{e(s['title'])}</a></td>"
                 f"<td>{r['n_il'](s)}</td><td>{e(', '.join(name(srcs, o) for o in miss)) or '—'}</td></tr>")
    P.append("</table>")

    # method
    P.append(
        "<h2>איך זה נמדד</h2><ul>"
        "<li>פוזיציה אוספת כל כמה שעות את כותרות כלי התקשורת מ-RSS ומחיפוש ממוקד, ושומרת כותרת, קישור ושעה. "
        "לא נשמר טקסט של כתבות.</li>"
        "<li>כתבות על אותו אירוע מקובצות אוטומטית, ומודל שפה מאשר שמדובר באותו אירוע. "
        "בבדיקה ידנית של 30 אירועים, 87% מהשיוכים היו נכונים.</li>"
        "<li>כל כלי מסווג לצד (שמאל, מרכז, ימין) לפי כרטיס כלי פומבי. "
        "רק כלים ישראליים בעברית נכנסים להשוואה בין הצדדים.</li>"
        "<li>כלי שלא פרסם כלום ביום מסוים (תקלה בפיד) לא נחשב כמי ש\"לא סיקר\".</li>"
        "<li>יש יותר כלי ימין מכלי שמאל במדגם, ולכן \"התעלמות\" מסומנת רק כשהסיכוי שהשתיקה מקרית נמוך מ-5%, "
        "לפי שיעור הסיקור הרגיל של כל כלי.</li>"
        "<li>אירועי פשיעה, תאונות וחדשות מקומיות לא נכללים. הנושאים הם ביטחון, מדיניות ופוליטיקה.</li>"
        "</ul><p>המתודולוגיה המלאה: <a href='https://pozitsia.co.il/about.html'>pozitsia.co.il/about</a>. "
        "הנתונים הגולמיים של הדוח זמינים לחוקרים לפי בקשה.</p>")
    css = """body{font-family:Rubik,Arial,sans-serif;max-width:860px;margin:32px auto;padding:0 16px;color:#1d1d1f;line-height:1.55}
h1{margin:0 0 4px;font-size:30px}h2{margin-top:36px;font-size:21px;border-bottom:2px solid #eee;padding-bottom:6px}
.sub{color:#666;margin:0}.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}
.kpis div{background:#f5f5f7;border-radius:10px;padding:12px}.kpis b{display:block;font-size:26px}.kpis span{color:#555;font-size:14px}
table{width:100%;border-collapse:collapse;font-size:15px}th,td{text-align:right;padding:7px 6px;border-bottom:1px solid #eee;vertical-align:top}
th{color:#555;font-weight:600}a{color:#0a58ca;text-decoration:none}.tag{font-size:12px;padding:2px 7px;border-radius:9px;color:#fff}
.left,.bar.left{background:#c0392b}.center,.bar.center{background:#7f8c8d}.right,.bar.right{background:#2c5aa0}
.barcell{width:38%}.bar{display:inline-block;height:10px;border-radius:5px;vertical-align:middle;margin-left:6px}
.note{color:#666;font-size:14px}.barcell em{font-style:normal;font-size:13px;color:#444}"""
    return (f"<!DOCTYPE html><html lang=he dir=rtl><head><meta charset=utf-8>"
            f"<meta name=viewport content='width=device-width,initial-scale=1'><title>{e(title)} | פוזיציה</title>"
            f"<style>{css}</style></head><body>{''.join(P)}</body></html>")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("month", help="YYYY-MM")
    ap.add_argument("--until", help="YYYY-MM-DD, for a draft of a month still running")
    ap.add_argument("--out", default=str(REPORTS))
    a = ap.parse_args()
    r = build(a.month, a.until)
    from pathlib import Path
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = a.month + ("-draft" if r["partial"] else "")
    (out / f"{stem}.html").write_text(render_html(r), encoding="utf-8")
    save_json(out / f"{stem}.json", to_json(r))
    print(f"report: {r['stories']} stories, {r['articles']} articles, {len(r['gaps'])} gaps -> {out}/{stem}.html")


if __name__ == "__main__":
    main()
