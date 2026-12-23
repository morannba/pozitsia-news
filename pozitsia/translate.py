"""Translate English feed items to Hebrew with the local model, so they can be
grouped together with the Hebrew outlets (keeps the original in title_orig)."""
from .common import log, settings, sources_by_id
from .names import fix_names
from .llm import generate_json

PROMPT = """תרגם לעברית עיתונאית טבעית את הכותרות והתקצירים הבאים מאנגלית.
שמות אנשים ומקומות כתוב באיות המקובל בעיתונות הישראלית (למשל: Netanyahu = נתניהו, Eisenkot = איזנקוט, Gaza = עזה, Jeddah = ג'דה).

{lines}

החזר JSON בלבד: {{"items": [{{"n": מספר, "title": "כותרת בעברית", "summary": "תקציר בעברית, עד 2 משפטים"}}]}}"""


import re

# situation-room scope: English items are translated only if they touch Israel or the region
ME_RE = re.compile(r"\b(israel\w*|iran\w*|gaza|hamas|hezbollah|lebanon|lebanese|houthi\w*|yemen\w*|syria\w*|"
                   r"west bank|jerusalem|tel aviv|netanyahu|eisenkot|idf|palestin\w*|saudi\w*|qatar\w*|egypt\w*|"
                   r"jordan\w*|russia\w*|ukrain\w*|putin|iraq\w*|middle east|mideast|tehran|beirut|damascus|gulf|irgc|khamenei)\b", re.I)


def english_first(items):
    srcs = sources_by_id()
    return [i for i in items if srcs.get(i["source"], {}).get("lang") == "en"]


def translate_items(items, batch=10):
    """Translate English items in place. Items that fail stay in English."""
    en = english_first(items)
    off = {id(i) for i in en if not ME_RE.search(i["title"] + " " + i.get("summary", ""))}
    en = [i for i in en if id(i) not in off]
    limit = settings().get("max_english_items", 160)
    en.sort(key=lambda i: i.get("published") or "", reverse=True)
    drop = off | {id(i) for i in en[limit:]}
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
            if re.search(r"\bgaza\b", a["title"], re.I) and "עזה" not in t:
                t = t.replace("ג'דה", "עזה")  # gemma sometimes turns Gaza into Jeddah
            a["title"], a["summary"] = fix_names(t), fix_names(str(x.get("summary") or "").strip())
            a["lang"] = "en"
            done += 1
    log(f"translate: {done} translated")
    return [i for i in items if id(i) not in drop]
