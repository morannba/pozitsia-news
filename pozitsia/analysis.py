"""Weekly "תמונת מצב": one topic, compared across research institutes.

    python3 -m pozitsia.analysis     # writes a draft to data/drafts/
"""
import datetime as dt

from .common import DRAFTS, log, save_json, short_hash, slugify_en, sources_config
from .fetch import fetch_all
from .llm import generate_json
from .summarize import _clean, enrich

PICK = """לפניך פרסומים מהשבוע האחרון של מכוני מחקר לביטחון ומדיניות.
בחר נושא אחד שנוגע לישראל או למזרח התיכון, ושלפחות שני מכונים שונים כתבו עליו.

{lines}

החזר JSON בלבד: {{"topic": "הנושא בעברית", "members": [מספרי הפרסומים על הנושא, לפחות 2 ממכונים שונים]}}
אם אין נושא כזה החזר {{"topic": "", "members": []}}"""

WRITE = """אלה קטעים מפרסומים של מכוני מחקר על הנושא: {topic}

{blocks}

כתוב "תמונת מצב" בעברית לקורא ישראלי משכיל שאינו מומחה. אל תמציא עובדות, נתונים או ציטוטים שלא מופיעים בקטעים.
החזר JSON בלבד:
{{
 "title": "כותרת בצורת שאלה, עד 10 מילים",
 "slug_en": "3-6 English words",
 "intro": "2-3 משפטים: על מה הניתוח ולמה זה חשוב עכשיו",
 "key_points": ["5 נקודות קצרות שחשוב לדעת"],
 "views": [{{"n": מספר הפרסום, "view": "2-3 משפטים: מה המכון הזה טוען ובמה הוא שונה מהאחרים"}}],
 "bottom_line": "2 משפטים: השורה התחתונה, כולל איפה המכונים חלוקים"
}}"""


def main():
    cfg = sources_config()
    inst = {i["id"]: i for i in cfg.get("institutes", [])}
    items, _ = fetch_all("institutes", hours_back=24 * 8)
    items = items[:60]
    if len(items) < 2:
        log("analysis: not enough institute items")
        return
    lines = "\n".join(f"[{i + 1}] ({inst[a['source']]['name']}) {a['title']} — {a.get('summary', '')[:160]}"
                      for i, a in enumerate(items))
    pick = generate_json(PICK.format(lines=lines), temperature=0.2)
    idx = [int(x) - 1 for x in pick.get("members", []) if str(x).isdigit() and 0 < int(x) <= len(items)]
    chosen = [items[i] for i in idx][:5]
    if len({a["source"] for a in chosen}) < 2:
        log("analysis: no topic shared by two institutes this week")
        return
    chosen = [enrich(dict(a)) for a in chosen]
    blocks = "\n\n".join(f"[{i + 1}] {inst[a['source']]['name']} — {a['title']}\n{(a.get('text') or a.get('summary', ''))[:1500]}"
                         for i, a in enumerate(chosen))
    res = generate_json(WRITE.format(topic=pick.get("topic", ""), blocks=blocks), temperature=0.3)
    views = {}
    for v in res.get("views", []) or []:
        try:
            views[int(v.get("n")) - 1] = _clean(v.get("view"), 700)
        except (TypeError, ValueError, AttributeError):
            pass
    today = dt.date.today().isoformat()
    title = _clean(res.get("title"), 160) or pick.get("topic", "")
    doc = {
        "id": f"{today}-{slugify_en(res.get('slug_en'), short_hash(title))}",
        "type": "analysis",
        "status": "draft",
        "date": today,
        "title": title,
        "intro": _clean(res.get("intro"), 800),
        "key_points": [_clean(p, 300) for p in (res.get("key_points") or [])][:6],
        "bottom_line": _clean(res.get("bottom_line"), 600),
        "sources": [{"institute": a["source"], "name": inst[a["source"]]["name"], "full": inst[a["source"]]["full"],
                     "title": a["title"], "link": a["link"], "view": views.get(i, "")}
                    for i, a in enumerate(chosen)],
    }
    path = DRAFTS / f"{doc['id']}.json"
    save_json(path, doc)
    log("analysis: draft ->", path.name)


if __name__ == "__main__":
    main()
