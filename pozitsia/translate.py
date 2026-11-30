"""Translate English feed items to Hebrew with the local model, so they can be
grouped together with the Hebrew outlets (keeps the original in title_orig)."""
from .common import log, settings, sources_by_id
from .llm import generate_json

PROMPT = """תרגם לעברית עיתונאית טבעית את הכותרות והתקצירים הבאים מאנגלית.
שמות אנשים ומקומות כתוב באיות המקובל בעיתונות הישראלית (למשל: Netanyahu = נתניהו, Gaza = עזה).

{lines}

החזר JSON בלבד: {{"items": [{{"n": מספר, "title": "כותרת בעברית", "summary": "תקציר בעברית, עד 2 משפטים"}}]}}"""


def english_first(items):
    srcs = sources_by_id()
    return [i for i in items if srcs.get(i["source"], {}).get("lang") == "en"]


def translate_items(items, batch=10):
    """Translate English items in place. Items that fail stay in English."""
    en = english_first(items)
    limit = settings().get("max_english_items", 160)
    en.sort(key=lambda i: i.get("published") or "", reverse=True)
    drop = {id(i) for i in en[limit:]}
    en = en[:limit]
    log(f"translate: {len(en)} English items")
    done = 0
    for start in range(0, len(en), batch):
        chunk = en[start:start + batch]
        lines = "\n".join(f"[{k + 1}] {a['title']} || {a.get('summary', '')[:220]}" for k, a in enumerate(chunk))
        try:
            res = generate_json(PROMPT.format(lines=lines), temperature=0.2, retries=1)
        except Exception as e:  # noqa: BLE001
            log("translate: batch failed:", e)
            continue
        for x in res.get("items", []) or []:
            try:
                a = chunk[int(x.get("n")) - 1]
            except (TypeError, ValueError, IndexError):
                continue
            t = str(x.get("title") or "").strip()
            if not t:
                continue
            a["title_orig"], a["summary_orig"] = a["title"], a.get("summary", "")
            a["title"], a["summary"] = t, str(x.get("summary") or "").strip()
            a["lang"] = "en"
            done += 1
    log(f"translate: {done} translated")
    return [i for i in items if id(i) not in drop]
