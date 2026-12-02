""""חדר המצב": short, sourced intelligence-style briefs from research institutes.

Each run picks up to N new institute publications that matter most for Israel and the
region, and the local model writes a Hebrew brief (BLUF + key points). Every brief links
to the original publication and credits the institute. No facts beyond the source text.

    python3 -m pozitsia.intel
"""
import datetime as dt
import re

from .common import INTEL, load_json, log, save_json, short_hash, sources_config
from .fetch import fetch_all
from .llm import generate_json
from .summarize import _clean, enrich

PICK = """לפניך פרסומים אחרונים של מכוני מחקר לביטחון ומדיניות.
בחר עד {n} פרסומים שהכי חשובים לקורא ישראלי שמתעניין בגיאופוליטיקה: איראן, לבנון וחזבאללה, עזה, סוריה, תימן,
המפרץ, רוסיה ואוקראינה, סין, ארה"ב, טרור, גרעין, תמונות לוויין והערכות מודיעין.
העדף ניתוחים עם ממצאים חדשים (מפות, לוויין, נתונים) על פני מאמרי דעה כלליים ואירועי מכון.

{lines}

החזר JSON בלבד: {{"picks": [מספרי הפרסומים, מהחשוב ביותר]}}"""

WRITE = """זה קטע מפרסום של {inst} ({full}):
כותרת: {title}
{text}

כתוב תדריך מודיעין קצר בעברית, בסגנון מקצועי, מאופק ומדויק, כמו תדריך של אנליסט. בלי דרמה, בלי ניחושים
ובלי קונספירציות. אל תוסיף שום עובדה, מספר, שם או ציטוט שלא מופיעים בקטע. ייחס את הטענות למכון ("לפי {inst}").
כתוב רק על הנושא של הפרסום. אסור לכתוב על המכון עצמו, על השירותים, הפלטפורמות או סוגי הפרסומים שלו.
אם בקטע אין ממצא או טענה של ממש (רק כותרת, תקציר כללי או תוכן של עמוד רשימה), החזר {{"skip": true}}.
עברית תקנית, בלי שגיאות כתיב.
החזר JSON בלבד:
{{
 "headline": "כותרת חדה ועניינית, עד 10 מילים",
 "region": "זירה אחת, למשל: איראן | לבנון | עזה | סוריה | תימן | המפרץ | רוסיה-אוקראינה | סין | ארה\\"ב | גלובלי",
 "bluf": "שורה תחתונה במשפט אחד או שניים: מה הממצא המרכזי ולמה זה חשוב",
 "points": ["2-4 נקודות קצרות: ממצאים מתוך הפרסום"],
 "watch": "משפט אחד: מה כדאי לעקוב אחריו מכאן, רק אם הפרסום עצמו מציין את זה. אחרת מחרוזת ריקה"
}}"""

HEB = re.compile(r"[֐-׿]")
# sentences about the institute itself, not the subject
BOILER = re.compile(r"(מציע|מציעה|מציעים|מספק|מספקת|מפרסם|מפרסמת)\s+(ניתוח|ניתוחים|תובנות|חדשות|מעקב|באופן שוטף)|פלטפורמה של|מכון עצמאי|התכנים של|מכוני המחקר שלה|(הפרסום|המאמר|המסמך|הכותב|הכותבת)\s+(מתמקד|מתמקדת|עוסק|עוסקת|דן|דנה)|מציין כי קיימת")


def _hebrew(text):
    heb = len(HEB.findall(text))
    lat = len(re.findall(r"[A-Za-z]", text))
    return heb >= 0.75 * (heb + lat) and heb > 20


def run(n=None):
    """Write up to n new briefs. Returns the list of new brief ids."""
    cfg = sources_config()
    inst = {i["id"]: i for i in cfg.get("institutes", [])}
    n = n or 2
    INTEL.mkdir(parents=True, exist_ok=True)
    done = {d.get("link") for d in (load_json(p) for p in INTEL.glob("*.json")) if d}
    items, report = fetch_all("institutes", hours_back=24 * 4)
    for sid, total, fresh, errs in report:
        if not total:
            log(f"intel: feed {sid} returned nothing", errs[:1])
    items = [a for a in items if a["link"] not in done][:50]
    if not items:
        log("intel: nothing new from institutes")
        return []
    lines = "\n".join(f"[{i + 1}] ({inst[a['source']]['name']}) {a['title']} — {a.get('summary', '')[:150]}"
                      for i, a in enumerate(items))
    try:
        pick = generate_json(PICK.format(n=n, lines=lines), temperature=0.2, retries=1)
    except Exception as e:  # noqa: BLE001
        log("intel: pick failed:", e)
        return []
    idx = [int(x) - 1 for x in pick.get("picks", []) if str(x).isdigit() and 0 < int(x) <= len(items)]
    made = []
    for i in idx[:n]:
        a = enrich(dict(items[i]))
        ins = inst[a["source"]]
        try:
            res = generate_json(WRITE.format(inst=ins["name"], full=ins["full"], title=a["title"],
                                             text=(a.get("text") or a.get("summary", ""))[:2200]),
                                temperature=0.25, retries=1)
        except Exception as e:  # noqa: BLE001
            log("intel: brief failed:", e)
            continue
        if res.get("skip") or len(a.get("text") or a.get("summary", "")) < 300:
            log("intel: skipped (not enough substance):", a["title"][:60])
            continue
        brief = {
            "headline": _clean(res.get("headline"), 140),
            "region": _clean(res.get("region"), 30),
            "bluf": _clean(res.get("bluf"), 400),
            "points": [_clean(p, 260) for p in (res.get("points") or []) if p and not BOILER.search(str(p))][:4],
            "watch": _clean(res.get("watch"), 260),
        }
        text = " ".join([brief["headline"], brief["bluf"]] + brief["points"])
        if not brief["headline"] or not brief["bluf"] or len(brief["points"]) < 2 or not _hebrew(text):
            log("intel: skipped (failed quality check):", a["title"][:60])
            continue
        today = dt.date.today().isoformat()
        doc = {"id": f"{today}-{a['source']}-{short_hash(a['link'], 6)}", "type": "intel", "date": today,
               "created": dt.datetime.now().isoformat(timespec="minutes"),
               "institute": a["source"], "institute_name": ins["name"], "institute_full": ins["full"],
               "title_orig": a["title"], "link": a["link"], "published": a.get("published"),
               "image": {"url": a["image"], "credit": ins["name"], "credit_link": a["link"]} if a.get("image") else None,
               **brief}
        save_json(INTEL / f"{doc['id']}.json", doc)
        made.append(doc["id"])
        log("intel: brief ->", doc["id"])
    return made


if __name__ == "__main__":
    run()
