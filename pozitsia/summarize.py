"""Turn a cluster of articles into a Pozitsia story draft using the local model."""
import datetime as dt
import html as htmlmod
import re
from collections import Counter

from .common import http_get, log, short_hash, slugify_en, sources_by_id, strip_html
from .llm import generate_json

META_RE = r"""<meta[^>]+(?:property|name)=["']{name}["'][^>]+content=["']([^"']+)["']"""
META_RE2 = r"""<meta[^>]+content=["']([^"']+)["'][^>]+(?:property|name)=["']{name}["']"""
P_RE = re.compile(r"(?is)<p[^>]*>(.*?)</p>")


def _meta(page, name):
    for pat in (META_RE, META_RE2):
        m = re.search(pat.format(name=re.escape(name)), page, re.I)
        if m:
            return htmlmod.unescape(m.group(1)).strip()
    return ""


def enrich(article):
    """Fetch the article page for a better image, description and first paragraphs."""
    try:
        page = http_get(article["link"], timeout=15)
    except Exception as e:  # noqa: BLE001
        log("enrich: failed", article["link"][:80], type(e).__name__)
        return article
    article["image"] = _meta(page, "og:image") or article.get("image", "")
    desc = _meta(page, "og:description") or _meta(page, "description")
    paras = []
    for p in P_RE.findall(page):
        t = strip_html(p)
        if len(t) > 60 and not re.search(r"©|כל הזכויות|הרשמו|newsletter|cookies", t, re.I):
            paras.append(t)
        if sum(len(x) for x in paras) > 1400:
            break
    body = " ".join(paras)
    article["text"] = (desc + " " + body).strip()[:1600] or article.get("summary", "")
    author = _meta(page, "author") or _meta(page, "article:author")
    if author and not author.startswith("http"):
        article["author"] = article.get("author") or author
    return article


SYSTEM = ("אתה עורך חדשות ניטרלי ומדויק של אתר 'פוזיציה'. אתה כותב בעברית תקנית, קצרה וברורה. "
          "אתה לא ממציא עובדות: כל טענה חייבת להופיע באחת הכתבות. אתה לא מביע עמדה.")

PROMPT = """הנה כתבות מכלי תקשורת שונים על אותו אירוע. ליד כל מקור כתובה הנטייה שלו (שמאל / מרכז / ימין).
חלק מהכתבות באנגלית (מכלי תקשורת בינלאומיים). כתוב הכול בעברית בלבד, ושמות באיות המקובל בעיתונות הישראלית.

{articles}

כתוב סיכום לאתר שמראה איך כל צד במפה התקשורתית מציג את האירוע. החזר JSON בלבד:
{{
 "title": "כותרת ניטרלית ועניינית, עד 12 מילים, אפשר בצורת שאלה שמציגה את המחלוקת",
 "slug_en": "3-6 English words describing the event, lowercase",
 "tag": "קטגוריה · נושא (למשל: ביטחון · לבנון)",
 "summary_center": "2-3 משפטים: מה קרה, רק עובדות שמופיעות ברוב הכתבות",
 "summary_left": "1-2 משפטים: איך המקורות שנוטים שמאלה ממסגרים את האירוע. אם אין כאלה, מחרוזת ריקה",
 "summary_right": "1-2 משפטים: איך המקורות שנוטים ימינה ממסגרים את האירוע. אם אין כאלה, מחרוזת ריקה",
 "summary_center_frame": "1-2 משפטים: איך המקורות שבמרכז ממסגרים את האירוע. אם אין כאלה, מחרוזת ריקה",
 "common": "משפט אחד: מה מוסכם על כל המקורות",
 "dispute": "משפט אחד: מה נקודת המחלוקת או ההבדל בדגש בין המקורות. אם אין מחלוקת אמיתית, כתוב את ההבדל העיקרי בדגש",
 "entities": ["עד 6 שמות מרכזיים באירוע: אנשים (שם מלא), ארגונים, מדינות ומקומות, באיות המקובל בעיתונות הישראלית"],
 "angles": [{{"n": מספר המקור, "angle": "משפט אחד על הזווית של המקור הזה", "title_he": "הכותרת של המקור הזה בעברית (תרגום אם היא באנגלית)"}}],
 "disagreement": מספר 0-10 עד כמה המקורות חלוקים בפרשנות
}}"""

LEAN_HE = {"left": "שמאל", "center": "מרכז", "right": "ימין"}


def build_prompt(articles):
    srcs = sources_by_id()
    blocks = []
    for i, a in enumerate(articles, 1):
        s = srcs.get(a["source"], {})
        blocks.append(
            f"[{i}] מקור: {s.get('name', a['source'])} (נטייה: {LEAN_HE.get(s.get('lean'), 'מרכז')})\n"
            f"כותרת: {a.get('title_orig') or a['title']}\n"
            f"תוכן: {(a.get('text') or a.get('summary') or '')[:1400]}")
    return PROMPT.format(articles="\n\n".join(blocks))


def bias(articles):
    srcs = sources_by_id()
    c = Counter(srcs.get(a["source"], {}).get("lean", "center") for a in articles)
    n = sum(c.values()) or 1
    l, r = round(100 * c["left"] / n), round(100 * c["right"] / n)
    return {"l": l, "c": 100 - l - r, "r": r,
            "count": {"left": c["left"], "center": c["center"], "right": c["right"]}}


def _clean(s, limit=600):
    s = strip_html(str(s or ""))
    return s[:limit]


def make_story(cluster):
    articles = [enrich(dict(a)) for a in cluster["articles"]]
    # leaning order: left, center, right, so the model sees both sides
    order = {"left": 0, "center": 1, "right": 2}
    srcs = sources_by_id()
    articles.sort(key=lambda a: order.get(srcs.get(a["source"], {}).get("lean"), 1))
    articles = articles[:8]
    res = generate_json(build_prompt(articles), system=SYSTEM)

    b = bias(articles)
    angles, titles_he = {}, {}
    for x in res.get("angles", []) or []:
        try:
            i = int(x.get("n")) - 1
            angles[i] = _clean(x.get("angle"), 300)
            t = _clean(x.get("title_he"), 200)
            if t and re.search(r"[\u0590-\u05FF]", t):
                titles_he[i] = t
        except (TypeError, ValueError, AttributeError):
            continue
    for i, a in enumerate(articles):
        # English headline that the morning translation missed: use the model's Hebrew version
        if a.get("lang") != "en" and srcs.get(a["source"], {}).get("lang") == "en" and i in titles_he:
            a["title_orig"], a["title"], a["lang"] = a["title"], titles_he[i], "en"
    today = dt.date.today().isoformat()
    title = _clean(res.get("title"), 160) or cluster.get("event", "")
    sid = f"{today}-{slugify_en(res.get('slug_en'), short_hash(title))}"
    image = next((a for a in articles if a.get("image")), None)
    story = {
        "id": sid,
        "type": "story",
        "status": "draft",
        "date": today,
        "created": dt.datetime.now().isoformat(timespec="minutes"),
        "title": title,
        "tag": _clean(res.get("tag"), 60) or cluster.get("category", ""),
        "summary_center": _clean(res.get("summary_center")),
        "summary_left": _clean(res.get("summary_left")) if b["count"]["left"] else "",
        "summary_right": _clean(res.get("summary_right")) if b["count"]["right"] else "",
        "summary_center_frame": _clean(res.get("summary_center_frame")) if b["count"]["center"] else "",
        "common": _clean(res.get("common"), 400),
        "dispute": _clean(res.get("dispute"), 400),
        "entities": [e for e in (_clean(x, 60) for x in (res.get("entities") or []) if isinstance(x, str)) if e][:6],
        "disagreement": int(res.get("disagreement", 0) or 0) if str(res.get("disagreement", "0")).isdigit() else 0,
        "bias": b,
        "image": {"url": image["image"], "credit": srcs.get(image["source"], {}).get("name", ""),
                  "credit_link": image["link"]} if image else None,
        "sources": [{
            "source": a["source"],
            "title": a["title"],
            "title_orig": a.get("title_orig", ""),
            "lang": a.get("lang", "he"),
            "link": a["link"],
            "author": a.get("author", ""),
            "published": a.get("published"),
            "angle": angles.get(i, ""),
        } for i, a in enumerate(articles)],
    }
    if not story["summary_center"]:
        raise RuntimeError("model returned no summary")
    return story
