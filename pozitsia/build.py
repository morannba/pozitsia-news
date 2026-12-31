"""Render the static site into docs/ from approved stories and analyses.

    python3 -m pozitsia.build
"""
import datetime as dt
import json
import shutil
import subprocess
from pathlib import Path

from .common import (ANALYSES, INTEL, ROOT, SITE, STORIES, TEMPLATES, esc, heb_date, http_get_bytes, load_json, log,
                     settings, sources_by_id, sources_config)

LEAN_HE = {"left": "נוטה שמאל", "center": "מרכז", "right": "נוטה ימין"}
DAYS_HE = ["שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"]


# ---------- helpers ----------

def load_all(folder):
    docs = [load_json(p) for p in sorted(folder.glob("*.json"))]
    return sorted([d for d in docs if d], key=lambda d: (d.get("date", ""), d.get("created", "")), reverse=True)


def url_story(s):
    return f"/story/{s['id']}.html"


def url_analysis(a):
    return f"/analysis/{a['id']}.html"


def ensure_image(story):
    """Download the source image once into docs/img (resized with macOS sips when available)."""
    img = story.get("image") or {}
    if not img.get("url") or settings().get("image_mode", "source") == "none":
        return ""
    if img["url"].startswith("/"):
        return img["url"]
    local = SITE / "img" / f"{story['id']}.jpg"
    if local.exists():
        return f"/img/{local.name}"
    try:
        data, ctype = http_get_bytes(img["url"])
        if not ctype.startswith("image/"):
            raise ValueError(ctype)
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(data)
        if shutil.which("sips"):
            subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "78", "-Z", "1400",
                            str(local), "--out", str(local)], capture_output=True, check=False)
        return f"/img/{local.name}"
    except Exception as e:  # noqa: BLE001
        log("build: image download failed, hotlinking:", type(e).__name__, img["url"][:80])
        return img["url"]


def bias_bar(b, labels=True, big=False):
    style = ' style="height:6px"' if big else ""
    bar = (f'<div class="bias-bar"{style}>'
           f'<div class="bar-l" style="width:{b["l"]}%"></div><div class="bar-c" style="width:{b["c"]}%"></div>'
           f'<div class="bar-r" style="width:{b["r"]}%"></div></div>')
    if not labels:
        return bar
    lab = "".join([
        f'<span class="l">שמאל {b["l"]}%</span>' if b["l"] else "<span></span>",
        f'<span class="c">מרכז {b["c"]}%</span>' if b["c"] else "<span></span>",
        f'<span class="r">ימין {b["r"]}%</span>' if b["r"] else "<span></span>",
    ])
    return bar + f'<div class="bias-labels">{lab}</div>'


def coverage(s, srcs, big=False):
    """The heart of Pozitsia: who covered the story, split left / center / right."""
    b = s["bias"]
    groups = {"left": [], "center": [], "right": []}
    for x in s.get("sources", []):
        src = srcs.get(x["source"])
        if src:
            groups.setdefault(src["lean"], []).append(src["name"])
    cols = []
    for key, label in (("left", "שמאל"), ("center", "מרכז"), ("right", "ימין")):
        names = list(dict.fromkeys(groups.get(key, [])))
        body = "".join(f'<span class="cv-src">{esc(n)}</span>' for n in names) or '<span class="cv-none">לא סיקרו</span>'
        cols.append(f'<div class="cv-col cv-{key}"><div class="cv-head">{label} <b>{len(names)}</b></div>{body}</div>')
    n = len(s.get("sources", []))
    bar = (f'<div class="cv-bar"><div class="bar-l" style="width:{b["l"]}%"></div>'
           f'<div class="bar-c" style="width:{b["c"]}%"></div><div class="bar-r" style="width:{b["r"]}%"></div></div>')
    return (f'<div class="coverage{" big" if big else ""}"><div class="cv-title">מי סיקר את הסיפור · {n} כלי תקשורת</div>'
            f'{bar}<div class="cv-cols">{"".join(cols)}</div></div>')


def side_frame(s, srcs, lean):
    """How one side framed it. Model summary first; else that side's outlet angles; else their headlines."""
    key = {"left": "summary_left", "right": "summary_right", "center": "summary_center_frame"}[lean]
    if s.get(key):
        return s[key]
    mine = [x for x in s.get("sources", []) if srcs.get(x["source"], {}).get("lean") == lean]
    angles = [x["angle"] for x in mine if x.get("angle")]
    if angles:
        return " ".join(angles[:2])
    return " · ".join(f'{srcs[x["source"]]["name"]}: "{x["title"]}"' for x in mine[:2])


def center_frame(s, srcs):
    return side_frame(s, srcs, "center")


def framing(s, srcs, big=False):
    """How each side frames it: left, center, right side by side."""
    def side(key, label, txt):
        body = esc(txt) if txt else '<span class="cv-none">הצד הזה לא סיקר את הסיפור</span>'
        return f'<div class="fr-side fr-{key}"><div class="fr-head">{label}</div><div class="fr-text">{body}</div></div>'
    lft, ctr, rgt = (side_frame(s, srcs, k) for k in ("left", "center", "right"))
    if not lft and not rgt and not ctr:
        return (f'<div class="framing one"><div class="fr-side fr-dis"><div class="fr-head">נקודת המחלוקת</div>'
                f'<div class="fr-text">{esc(s.get("dispute", ""))}</div></div></div>')
    return (f'<div class="framing three{" big" if big else ""}">{side("left", "איך השמאל מציג", lft)}'
            f'{side("center", "איך המרכז מציג", ctr)}'
            f'{side("right", "איך הימין מציג", rgt)}</div>')


BS_LABEL = {("absence", "left"): "⚠ נקודה עיוורת: השמאל לא דיווח", ("absence", "right"): "⚠ נקודה עיוורת: הימין לא דיווח",
            ("volume", "left"): "סוקר בעיקר בימין", ("volume", "right"): "סוקר בעיקר בשמאל",
            ("one_sided", "left"): "לא סוקר בכלי השמאל שבמעקב", ("one_sided", "right"): "לא סוקר בכלי הימין שבמעקב"}
GAPS = ("absence", "volume", "one_sided")


def blindspot(s):
    """Label from pozitsia.method.evaluate (base rates, not a bare yes/no count). Empty when no gap."""
    b = s.get("_bs") or {}
    lab = BS_LABEL.get((b.get("kind"), b.get("missing")))
    return f'<span class="blind">{lab}</span>' if lab else ""


def blindspot_explain(s, srcs):
    """One plain paragraph on the story page: who covered, who was active and silent, how likely by chance."""
    b = s.get("_bs") or {}
    if b.get("kind") not in GAPS:
        return ""
    names = lambda ids: ", ".join(srcs[o]["name"] for o in ids if o in srcs) or "אף אחד"
    quiet = b["sides"][b["missing"]]
    heavy = b["sides"]["right" if b["missing"] == "left" else "left"]
    side_he = {"left": "משמאל", "right": "מימין"}
    txt = (f"דיווחו {side_he['right' if b['missing'] == 'left' else 'left']}: {names(heavy['covered'])}. "
           f"כלי התקשורת {side_he[b['missing']]} שפעלו באותו יום: {names(quiet['covered'] + quiet['silent'])}, "
           f"ומתוכם דיווחו: {names(quiet['covered'])}.")
    if b["kind"] in ("absence", "one_sided"):
        pct = b.get("p_chance", 0) * 100
        txt += f" לפי שיעורי הסיקור הרגילים שלהם, הסיכוי שכולם פספסו את האירוע במקרה הוא {pct:.0f}%."
        if b["kind"] == "one_sided":
            txt += " זה סיכוי גבוה מדי כדי לקבוע שמדובר בנקודה עיוורת, ולכן אנחנו מציגים רק את העובדה."
    else:
        txt += (f" בדרך כלל הם מסקרים {quiet['expected']:.1f} מאירועים כאלה בממוצע, והפעם דיווחו "
                f"{len(quiet['covered'])}.")
    if b.get("shabbat"):
        txt += " האירוע התחיל בשבת, ולכן כלי תקשורת שלא מפרסמים בשבת לא נספרו."
    return (f'<div class="card" style="padding:12px 16px">{blindspot(s)}<p class="note" style="margin:6px 0 0">{esc(txt)} '
            f'<a href="/about.html#blindspots">איך זה מחושב</a></p></div>')


def pills(sources, srcs, limit=6):
    out = "".join(f'<div class="source-pill" style="background:{srcs[x["source"]]["color"]}" '
                  f'title="{esc(srcs[x["source"]]["name"])}">{esc(srcs[x["source"]]["label"])}</div>'
                  for x in sources[:limit] if x["source"] in srcs)
    return out + f'<span class="source-count">{len(sources)} מקורות</span>'


def head(title, desc, path, image="", kind="website", extra=""):
    cfg = settings()
    base = cfg["site_url"].rstrip("/")
    full_img = image if image.startswith("http") else (base + image if image else base + "/assets/og-default.png")
    ga = cfg.get("ga4_id")
    ga_tag = (f'<script async src="https://www.googletagmanager.com/gtag/js?id={ga}"></script>'
              f"<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments);}}"
              f"gtag('js',new Date());gtag('config','{ga}');</script>") if ga else ""
    return f"""<!DOCTYPE html>
<html lang="he" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{base}{path}">
<meta name="robots" content="max-image-preview:large">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:image" content="{esc(full_img)}">
<meta property="og:url" content="{base}{path}">
<meta property="og:type" content="{kind}">
<meta property="og:site_name" content="{esc(cfg['site_name'])}">
<meta property="og:locale" content="he_IL">
<meta name="twitter:card" content="summary_large_image">
<link rel="alternate" type="application/rss+xml" title="פוזיציה" href="/rss.xml">
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" type="image/png" href="/icon-192.png" sizes="192x192">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Frank+Ruhl+Libre:wght@700&family=Heebo:wght@400;500;600;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/assets/style.css">
<link rel="stylesheet" href="/assets/theme-situation.css">
{ga_tag}
{extra}
</head>
<body>
<a href="#main" class="skip-link">דלג לתוכן</a>
"""


def nav(active=""):
    def link(href, text, key):
        return f'<a class="nav-link{" on" if active == key else ""}" href="{href}">{text}</a>'
    return (f'<nav class="top" aria-label="ניווט ראשי"><a class="nav-logo" href="/">פוזי<span>ציה</span><sup class="beta">בטא</sup></a>'
            f'<div class="nav-links">{link("/machloket.html", "מחלוקות השבוע", "dis")}'
            f'{link("/blindspot.html", "נקודות עיוורות", "bs")}{link("/map/", "מפה", "map")}{link("/zira/", "זירות", "ar")}{link("/intel/", "חדר המצב", "intel")}{link("/analysis/", "תמונת מצב", "an")}{link("/archive.html", "ארכיון", "arc")}'
            f'{link("/data/", "דאטה", "data")}{link("/about.html", "איך זה עובד", "about")}</div></nav>')


# "Fake door" tests: buttons for features that don't exist yet, to measure real demand
# (GA4 events fake_door_click / fake_door_want / fake_door_signup, param door=<key>).
DOORS = {
    "omissions": ("ניתוח מעמיק", "מה כל צד השמיט?",
                  "הפרטים שהופיעו רק בצד אחד של המפה, והעובדות שכל צד בחר לא לספר.", "לניתוח המלא"),
    "bubble": ("כלי אישי", "הבועה שלי",
               "בודקים מאילו מקורות אתם מקבלים חדשות, ומה אתם מפספסים מהצד השני.", "לבדיקה"),
    "lens": ("לכתבים זרים, שגרירויות ומכוני מחקר", "Israeli Media Lens: תדריך שבועי באנגלית",
             "מה העסיק את התקשורת בעברית השבוע, ואיך כל צד הציג את זה. בלי לקרוא עברית.", "לבקשת דוגמה"),
    "monitor": ("למשרדי יח\"צ, דוברות ולשכות", "ניטור אישיות או ארגון",
                "כמה מדברים עליכם, באילו כלי תקשורת ואיך כל צד מציג אתכם. דוח שבועי או התראה.", "לבקשת דוח לדוגמה"),
    "research": ("לאקדמיה ולמחקר", "גישה למאגר הנתונים",
                 "ארכיון מתויג של סיקור החדשות בישראל לפי מקור, נטייה, נושא וישויות. רישיון מחקר.", "לבקשת גישה"),
    "briefing": ("תדריך בוקר", "5 הסיפורים של היום, משני הצדדים, בוואטסאפ",
                 "כל בוקר ב-07:00, דקה קריאה. בלי ספאם.", "להצטרפות"),
}


def door_card(key, red=False):
    kind, title, desc, cta = DOORS[key]
    return (f'<a class="side-card door{" red" if red else ""}" href="#" data-door="{key}" data-door-title="{esc(title)}">'
            f'<div class="side-inner"><span class="side-type">{kind} <span class="soon">בקרוב</span></span>'
            f'<div class="side-title">{esc(title)}</div><div class="side-summary">{esc(desc)}</div>'
            f'<span class="side-cta">{cta} ←</span></div></a>')


def door_modal():
    wl = settings().get("waitlist_form") or {}
    if wl.get("action") and wl.get("email_field"):
        body = (f'<form id="door-form"><input type="email" name="email" required placeholder="המייל שלכם" dir="ltr">'
                f'<button type="submit">עדכנו אותי ראשונים</button></form>')
    else:
        body = '<button type="button" id="door-want">אני רוצה את זה</button>'
    cfg = json.dumps({"action": wl.get("action", ""), "email": wl.get("email_field", ""),
                      "feature": wl.get("feature_field", "")})
    return f"""<div id="door" class="door-modal" hidden role="dialog" aria-modal="true" aria-labelledby="door-t"><div class="door-box">
<button type="button" class="door-x" aria-label="סגירה">✕</button>
<div class="door-badge">בבנייה</div><h3 id="door-t"></h3>
<p>אנחנו בונים את זה עכשיו. רוצים לקבל את זה ראשונים?</p>{body}
<p class="door-thanks" hidden>תודה! רשמנו שזה מעניין אתכם.</p></div></div>
<script>(function(){{
var C={cfg},m=document.getElementById('door'),cur='';
function ev(n){{if(window.gtag)gtag('event',n,{{door:cur,page_path:location.pathname}});}}
function done(){{m.querySelectorAll('form,#door-want').forEach(function(e){{e.hidden=true}});m.querySelector('.door-thanks').hidden=false;}}
document.querySelectorAll('[data-door]').forEach(function(a){{a.addEventListener('click',function(e){{
 e.preventDefault();cur=a.dataset.door;m.querySelector('#door-t').textContent=a.dataset.doorTitle;
 m.querySelectorAll('form,#door-want').forEach(function(x){{x.hidden=false}});m.querySelector('.door-thanks').hidden=true;
 m.hidden=false;ev('fake_door_click');}});}});
m.querySelector('.door-x').onclick=function(){{m.hidden=true}};
m.addEventListener('click',function(e){{if(e.target===m)m.hidden=true}});
var w=document.getElementById('door-want');if(w)w.onclick=function(){{ev('fake_door_want');done();}};
var f=document.getElementById('door-form');if(f)f.onsubmit=function(e){{e.preventDefault();
 var d=new FormData();d.append(C.email,f.email.value);if(C.feature)d.append(C.feature,cur);
 fetch(C.action,{{method:'POST',mode:'no-cors',body:d}}).catch(function(){{}});ev('fake_door_signup');done();}};
}})();</script>"""


def footer():
    return f"""<footer class="site">
פוזיציה מסכמת סיפורים מכמה כלי תקשורת כדי להציג את התמונה המלאה. הסיכומים נכתבים אוטומטית בעזרת בינה מלאכותית. מצאתם טעות? נשמח לתיקון.<br>
<a href="/about.html">איך זה עובד</a>·<a href="/about.html#sources">המקורות ונטייתם</a>·<a href="/rss.xml">RSS</a>
<br>© {dt.date.today().year} פוזיציה
</footer>
{door_modal()}
<script>
document.querySelectorAll('[data-share]').forEach(function(b){{b.addEventListener('click',function(){{
 var u=location.href,t=document.title;
 if(navigator.share){{navigator.share({{title:t,url:u}}).catch(function(){{}});}}
 else{{navigator.clipboard.writeText(u);b.textContent='הקישור הועתק';}}
}});}});
</script>
</body></html>"""


def write(path, text):
    p = SITE / path.lstrip("/")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def time_label(s):
    d = dt.date.fromisoformat(s["date"])
    diff = (dt.date.today() - d).days
    if diff == 0:
        return "היום"
    if diff == 1:
        return "אתמול"
    return heb_date(d)


# ---------- page renderers ----------

def legacy_stories():
    """Stories from the old Worker site (imported into legacy/api/stories)."""
    data = load_json(ROOT / "legacy" / "api" / "stories", []) or []
    out = []
    for x in data:
        if not x.get("title") or not x.get("link"):
            continue
        x = dict(x)
        x["date"] = (x.get("date") or "2026-07-01")[:10]
        out.append(x)
    return sorted(out, key=lambda x: x["date"], reverse=True)


def legacy_card(x):
    pics = "".join(f'<div class="source-pill" style="background:{esc(p.get("color", "#555"))}">{esc(p.get("label", ""))}</div>'
                   for p in (x.get("sources") or [])[:6] if p.get("label") not in (None, "?"))
    b = {"l": x.get("bias_l", 0) or 0, "c": x.get("bias_c", 0) or 0, "r": x.get("bias_r", 0) or 0}
    img = x.get("image") or ""
    pic = f'<img class="card-image" src="{esc(img)}" alt="" loading="lazy">' if img else '<div class="card-noimg"></div>'
    return f"""<a class="story-card" href="{esc(x['link'])}">{pic}
<div class="card-body">
 <div class="card-meta"><span class="card-tag">{esc(x.get('tag', ''))}</span><span class="card-dot"></span><span class="card-time">{heb_date(x['date'])}</span></div>
 <h2 class="card-title">{esc(x['title'])}</h2>
 <div class="card-summary">{esc(x.get('summary', ''))}</div>
 <div class="card-footer"><div class="bias-wrap">{bias_bar(b)}</div><div class="source-pills">{pics}<span class="source-count">{len(x.get('sources') or [])} מקורות</span></div></div>
</div></a>"""


def story_card(s, srcs, lead=False):
    img = s.get("_img", "")
    pic = (f'<img class="card-image" src="{esc(img)}" alt="" loading="lazy">' if img else
           '<div class="card-noimg"></div>')
    return f"""<a class="story-card{' lead' if lead else ''}" href="{url_story(s)}">{pic}
<div class="card-body">
 <div class="card-head"><div class="card-meta"><span class="card-tag">{esc(s['tag'])}</span><span class="card-dot"></span><span class="card-time">{time_label(s)}</span>{blindspot(s)}</div>
 <h2 class="card-title">{esc(s['title'])}</h2>
 <p class="card-sum"><b>בקצרה:</b> {esc(s.get('summary_center', ''))}</p></div>
 {coverage(s, srcs)}
 {framing(s, srcs)}
</div></a>"""


STATUS_CLS = {"אושר רשמית": "st-ok", "דווח רק במקור אחד": "st-one", "עדיין לא ידוע": "st-unk"}


def _src_link(srcs, sid, link):
    name = srcs.get(sid, {}).get("name", sid)
    return f'<a href="{esc(link)}" target="_blank" rel="noopener">{esc(name)}</a>'


def render_facts(s, srcs):
    """'What's agreed / who reported what / contradictions' block (story["facts"]); empty if missing."""
    f = s.get("facts")
    if not f:
        # not checked against the full articles yet: show only what each outlet itself wrote (its headline)
        items = "".join(
            f'<li>"{esc(x["title"])}" <span class="facts-src">({_src_link(srcs, x["source"], x["link"])})</span> '
            f'<span class="st st-unk">עדיין לא ידוע</span></li>' for x in s.get("sources", []) if x.get("title"))
        return ('<div class="card facts facts-pending"><h2 class="facts-h">מה מוסכם ואם אושר רשמית</h2>'
                '<p class="facts-none">טרם נבדק מול הכתבות המלאות.</p>'
                f'<h3 class="facts-h3">מי דיווח מה</h3><ul class="facts-claims">{items}</ul>'
                '<h3 class="facts-h3">סתירה</h3><p class="facts-none">טרם נבדק.</p></div>')
    out = ['<div class="card facts"><h2 class="facts-h">מה מוסכם ואם אושר רשמית</h2><ul class="facts-agreed">']
    for a in f.get("agreed", []):
        off = (f' <span class="st st-ok">אושר רשמית</span> <a href="{esc(a["official_link"])}" target="_blank" rel="noopener">'
               f'{esc(a.get("official_name", "המקור הרשמי"))}</a>' if a.get("official_link")
               else ' <span class="st st-unk">לא אושר רשמית</span>')
        out.append(f'<li>{esc(a["text"])}{off}</li>')
    out.append('</ul><h3 class="facts-h3">מי דיווח מה</h3><ul class="facts-claims">')
    for c in f.get("claims", []):
        st = c.get("status", "עדיין לא ידוע")
        out.append(f'<li>{esc(c["text"])} <span class="facts-src">({_src_link(srcs, c["source"], c["link"])})</span> '
                   f'<span class="st {STATUS_CLS.get(st, "st-unk")}">{esc(st)}</span></li>')
    out.append("</ul>")
    for d in f.get("dependent", []):
        names = ", ".join(srcs.get(x, {}).get("name", x) for x in d.get("sources", []))
        basis = f'<a href="{esc(d["link"])}" target="_blank" rel="noopener">{esc(d["basis"])}</a>' if d.get("link") else esc(d["basis"])
        out.append(f'<p class="facts-dep">הכתבות של {esc(names)} מתבססות על אותו מקור: {basis}. לכן הן לא אימות נפרד.</p>')
    cons = f.get("contradictions", [])
    out.append('<h3 class="facts-h3">סתירה</h3>')
    if not cons:
        out.append('<p class="facts-none">לא נמצאה סתירה.</p>')
    for x in cons:
        out.append('<div class="facts-con">' + "".join(
            f'<blockquote>"{esc(q["quote"])}" <cite>{_src_link(srcs, q["source"], q["link"])}</cite></blockquote>'
            for q in (x["a"], x["b"])) + f'<p class="facts-diff">{esc(x["diff"])}</p></div>')
    out.append("</div>")
    return "".join(out)


def render_story(s, srcs):
    b = s["bias"]
    tabs = [("center", "מרכז", s["summary_center"])]
    if s.get("summary_left"):
        tabs.append(("left", "איך השמאל מציג", s["summary_left"]))
    if s.get("summary_right"):
        tabs.append(("right", "איך הימין מציג", s["summary_right"]))
    tab_btns = "".join(f'<button class="tab{" active" if i == 0 else ""}" data-t="{k}" role="tab">{lbl}</button>'
                       for i, (k, lbl, _) in enumerate(tabs))
    tab_body = "".join(f'<div id="tab-{k}" class="tab-content{" active" if i == 0 else ""}" role="tabpanel">{esc(txt)}</div>'
                       for i, (k, _, txt) in enumerate(tabs))
    cards = []
    for x in s["sources"]:
        src = srcs.get(x["source"])
        if not src:
            continue
        cards.append(f"""<div class="source-card"><div class="source-badge" style="background:{src['color']}">{esc(src['label'])}</div>
<div class="source-main"><div class="source-top"><span class="source-name">{esc(src['name'])}</span><span class="lean {src['lean']}">{LEAN_HE[src['lean']]}</span>{f'<span class="source-writer">{esc(x["author"])}</span>' if x.get('author') else ''}</div>
<div class="source-headline">{esc(x['title'])}</div>{f'<div class="note" dir="ltr" style="text-align:right">{esc(x["title_orig"])}</div>' if x.get('title_orig') else ''}{f'<div class="source-angle">{esc(x["angle"])}</div>' if x.get('angle') else ''}
<a class="source-link" href="{esc(x['link'])}" target="_blank" rel="noopener nofollow">לכתבה המלאה ב{esc(src['name'])}{' (באנגלית)' if x.get('lang') == 'en' else ''} ←</a></div></div>""")
    img = s.get("_img", "")
    credit = ""
    if img and s.get("image"):
        credit = (f'<div class="credit">תמונה: <a href="{esc(s["image"]["credit_link"])}" target="_blank" rel="noopener nofollow">'
                  f'{esc(s["image"]["credit"])}</a></div>')
    c = b["count"]
    ld = {"@context": "https://schema.org", "@type": "NewsArticle", "headline": s["title"],
          "description": s["summary_center"], "datePublished": s["date"], "inLanguage": "he",
          "url": settings()["site_url"] + url_story(s),
          "publisher": {"@type": "Organization", "name": "פוזיציה", "url": settings()["site_url"]},
          "citation": [x["link"] for x in s["sources"]]}
    if img:
        ld["image"] = img if img.startswith("http") else settings()["site_url"] + img
    extra = f'<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>'
    return head(f"{s['title']} | פוזיציה", s["summary_center"][:155], url_story(s), img, "article", extra) + nav() + f"""
<div class="breadcrumb-bar"><ol class="breadcrumb"><li><a href="/">פוזיציה</a></li><li>{esc(s['tag'].split('·')[0].strip())}</li><li>{esc(s['title'][:50])}</li></ol></div>
<div class="hero">{f'<img src="{esc(img)}" alt="">' if img else ''}{credit}
<div class="hero-overlay"><div class="hero-inner"><div class="hero-date">{heb_date(s['date'])} · {esc(s['tag'])}</div><h1 class="hero-title">{esc(s['title'])}</h1></div></div></div>
<main id="main"><div class="page"><article>
{story_topics(s)}{render_facts(s, srcs)}<div class="card first">{coverage(s, srcs, big=True)}</div>
{blindspot_explain(s, srcs)}
{f'<div class="card">{framing(s, srcs, big=True)}</div>' if (s.get("summary_left") or s.get("summary_right") or center_frame(s, srcs)) else ''}
<div class="card consensus"><div><div class="c-ok">✓ משותף לכל המקורות</div><div class="c-text">{esc(s['common'])}</div></div>
<div><div class="c-no">✕ נקודת המחלוקת</div><div class="c-text">{esc(s['dispute'])}</div></div></div>
<div class="card"><div class="summary-top"><span class="label">העובדות בקצרה</span></div><div class="tab-content active">{esc(s['summary_center'])}</div></div>
<h2 class="sources-label">כיסוי לפי מקור</h2>
{''.join(cards)}
<p class="note" style="margin-top:14px">הסיכום נכתב בעזרת בינה מלאכותית על סמך הכתבות המקושרות. כדאי לקרוא גם את הכתבות עצמן. הנטייה של כל מקור היא הערכה כללית של הקו המערכתי שלו, <a href="/about.html#sources">כאן מפורט איך היא נקבעה</a>.</p>
<div style="margin-top:18px">{door_card("omissions", red=True)}</div>
</article>
<aside class="sidebar">
<div class="card"><h3 class="sidebar-title">פרטי כיסוי</h3>
<div class="coverage-row"><span>סה"כ מקורות</span><b>{len(s['sources'])}</b></div>
<div class="coverage-row"><span>נוטים שמאל</span><b style="color:var(--left)">{c['left']}</b></div>
<div class="coverage-row"><span>מרכז</span><b style="color:#999">{c['center']}</b></div>
<div class="coverage-row"><span>נוטים ימין</span><b style="color:var(--right)">{c['right']}</b></div>
<div class="coverage-row"><span>פורסם</span><b>{dt.date.fromisoformat(s['date']):%d.%m.%Y}</b></div></div>
<div class="card"><h3 class="sidebar-title">שתפו</h3><div class="share">
<button data-share>שיתוף / העתקת קישור</button>
<a href="https://wa.me/?text={esc(s['title'])}%20{settings()['site_url']}{url_story(s)}" target="_blank" rel="noopener">וואטסאפ</a></div></div>
<a class="side-card red" href="/machloket.html"><div class="side-inner"><span class="side-type">⚡ מחלוקות השבוע</span><div class="side-title">הסיפורים שהשמאל והימין רואים הכי אחרת</div><span class="side-cta">לרשימה ←</span></div></a>
<div style="margin-top:16px">{door_card("briefing")}</div>
</aside></div></main>
<script>
document.querySelectorAll('.tab').forEach(function(t){{t.addEventListener('click',function(){{
 document.querySelectorAll('.tab,.tab-content').forEach(function(e){{e.classList.remove('active')}});
 t.classList.add('active');document.getElementById('tab-'+t.dataset.t).classList.add('active');}});}});
</script>""" + footer()


def disagreements(stories, days=7):
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    week = [s for s in stories if s["date"] >= cutoff and s.get("summary_left") and s.get("summary_right")]
    return sorted(week, key=lambda s: (s.get("disagreement", 0), len(s["sources"])), reverse=True)[:7]


# ---- topics (long-tail pages per person/organisation/place) and blindspots ----
TOPIC_ALIAS = {"ארה\"ב": "ארצות הברית", "עזה": "רצועת עזה", "ישר": "מפלגת ישר", "כנסת ישראל": "הכנסת",
               "נתניהו": "בנימין נתניהו", "טראמפ": "דונלד טראמפ", "בן גביר": "איתמר בן גביר",
               "איזנקוט": "גדי איזנקוט", "בנט": "נפתלי בנט", "לפיד": "יאיר לפיד", "ליברמן": "אביגדור ליברמן"}
TOPIC_SKIP = {"ישראל", "מדינת ישראל", "הממשלה", "ממשלת ישראל"}
ARENA_GROUPS = {}
TOPICS = {}  # name -> slug, filled in main() before stories are rendered
TOPIC_GROUPS = {}  # name -> stories


def topic_name(e):
    e = " ".join(str(e).split()).strip(" .,'\"")
    return TOPIC_ALIAS.get(e, e)


def topic_slug(name):
    keep = [ch for ch in name if ch.isalnum() or ch in " -"]
    return "-".join("".join(keep).split())


def url_topic(name):
    return f"/topic/{TOPICS.get(name) or topic_slug(name)}.html"


def build_topics(stories, srcs, min_stories=2):
    names = {x["name"] for x in srcs.values()}
    groups = {}
    for s in stories:
        for e in dict.fromkeys(topic_name(e) for e in s.get("entities", []) if e):
            if len(e) < 2 or e in TOPIC_SKIP or e in names:
                continue
            groups.setdefault(e, []).append(s)
    return {k: v for k, v in groups.items() if len(v) >= min_stories and topic_slug(k)}


def mini_bar(b):
    return (f'<span class="mbar"><i class="bar-l" style="width:{b["l"]}%"></i><i class="bar-c" style="width:{b["c"]}%"></i>'
            f'<i class="bar-r" style="width:{b["r"]}%"></i></span>')


def story_row(s):
    img = s.get("_img", "")
    thumb = f'<img src="{esc(img)}" alt="" loading="lazy">' if img else '<span class="row-noimg"></span>'
    c = s["bias"]["count"]
    lead = max(("left", "שמאל"), ("center", "מרכז"), ("right", "ימין"), key=lambda k: c[k[0]])
    pct = {"left": s["bias"]["l"], "center": s["bias"]["c"], "right": s["bias"]["r"]}[lead[0]]
    return f"""<a class="srow" href="{url_story(s)}">{thumb}<div class="srow-txt"><div class="srow-meta">{esc(s.get('tag', ''))} · {time_label(s)}</div>
<div class="srow-title">{esc(s['title'])}</div><div class="srow-cov">{mini_bar(s['bias'])}<span>{pct}% {lead[1]} · {len(s['sources'])} מקורות</span>{blindspot(s)}</div></div></a>"""


def blindspots(stories, days=7):
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    recent = [s for s in stories if s["date"] >= cutoff]
    gap = lambda s, side: (s.get("_bs") or {}).get("kind") in GAPS and s["_bs"].get("missing") == side
    right_only = [s for s in recent if gap(s, "left")]   # the left did not report: "only the right reported"
    left_only = [s for s in recent if gap(s, "right")]
    return left_only, right_only


def blindspot_box(stories):
    left_only, right_only = blindspots(stories)
    if not left_only and not right_only:
        return ""
    def col(items, cls, label):
        rows = "".join(f'<a href="{url_story(s)}">{esc(s["title"])}<small>{len(s["sources"])} מקורות · {time_label(s)}</small></a>'
                       for s in items[:3]) or '<span class="note">אין השבוע</span>'
        return f'<div class="bs-col {cls}"><div class="bs-head">{label}</div>{rows}</div>'
    return f"""<div class="sidebar-block"><div class="col-label"><span class="col-label-text">👁 נקודות עיוורות</span><div class="col-label-line"></div></div>
<div class="bs-box"><p class="bs-intro">סיפורים שצד אחד של המפה סיקר והצד השני לא, השבוע.</p>
{col(right_only, "bs-r", "רק הימין דיווח")}{col(left_only, "bs-l", "רק השמאל דיווח")}
<a class="bs-all" href="/blindspot.html">לכל הנקודות העיוורות ←</a></div></div>"""


def render_blindspot(stories):
    left_only, right_only = blindspots(stories, days=30)
    def sec(items, title, note):
        rows = "".join(story_row(s) for s in items) or '<p class="note">אין כרגע.</p>'
        return f'<section class="tp-sec"><h2>{title}</h2><p class="note">{note}</p>{rows}</section>'
    desc = "סיפורים שרק צד אחד של התקשורת הישראלית סיקר: מה הימין לא סיפר, ומה השמאל לא סיפר. מתעדכן כל כמה שעות."
    return head("נקודות עיוורות: מה צד אחד לא סיפר לכם | פוזיציה", desc, "/blindspot.html") + nav("bs") + f"""
<main id="main" class="text-page" style="max-width:860px"><h1>👁 נקודות עיוורות</h1>
<p>סיפורים מ-30 הימים האחרונים שצד אחד של המפה סיקר והצד השני כמעט לא. אם אתם קוראים בעיקר צד אחד, את אלה כנראה פספסתם.</p>
<div class="share" style="margin:10px 0 18px"><button data-share>שיתוף</button></div>
{sec(right_only, "הימין סיקר, השמאל כמעט לא", "דווח בכמה כלי תקשורת מימין, ובכלי התקשורת משמאל לא דווח או דווח הרבה פחות מהרגיל.")}
{sec(left_only, "השמאל סיקר, הימין כמעט לא", "דווח בכמה כלי תקשורת משמאל, ובכלי התקשורת מימין לא דווח או דווח הרבה פחות מהרגיל.")}
<p class="note">סיפור נכנס לכאן רק אם דיווחו עליו לפחות 4 כלי תקשורת ישראליים, 3 מהם בצד אחד, ואף כלי מהצד השני שפעל באותו יום לא דיווח. הוא נקרא "נקודה עיוורת" רק אם הסיכוי שזה קרה במקרה נמוך מ-5%. בכל סיפור מוצג החישוב. <a href="/about.html#blindspots">כך זה מחושב</a>.</p></main>""" + footer()


def render_topic(name, items):
    items = sorted(items, key=lambda s: s.get("published_at") or s.get("created") or s["date"], reverse=True)
    tot = {"left": 0, "center": 0, "right": 0}
    for s in items:
        for k in tot:
            tot[k] += s["bias"]["count"][k]
    n = sum(tot.values()) or 1
    b = {"l": round(100 * tot["left"] / n), "r": round(100 * tot["right"] / n)}
    b["c"] = 100 - b["l"] - b["r"]
    rows = "".join(story_row(s) for s in items)
    first, last = items[-1]["date"], items[0]["date"]
    desc = (f"{name} בחדשות: {len(items)} סיפורים, ואיך כל צד בתקשורת הישראלית סיקר אותם. "
            f"שמאל {b['l']}% · מרכז {b['c']}% · ימין {b['r']}% מהסיקור.")
    ld = {"@context": "https://schema.org", "@type": "CollectionPage", "name": f"{name} בחדשות", "inLanguage": "he",
          "about": {"@type": "Thing", "name": name}}
    extra = f'<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>'
    return head(f"{name} בחדשות: כל הסיפורים מכל הצדדים | פוזיציה", desc, url_topic(name), items[0].get("_img", ""),
                extra=extra) + nav() + f"""
<main id="main" class="text-page" style="max-width:860px"><div class="tp-kicker"><a href="/topics/">נושאים</a> ›</div>
<h1>{esc(name)} בחדשות</h1>
<p>{len(items)} סיפורים על {esc(name)} מאז {heb_date(first)}. כך התחלק הסיקור בין כלי התקשורת:</p>
<div class="tp-bar">{bias_bar(b, big=True)}</div>
<section class="tp-sec">{rows}</section></main>""" + footer()


def render_topics_index(topics):
    order = sorted(topics.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    items = "".join(f'<a class="tp-chip" href="{url_topic(k)}">{esc(k)} <b>{len(v)}</b></a>' for k, v in order)
    desc = "כל הנושאים, האנשים והארגונים שהופיעו בחדשות בישראל, עם כל הסיפורים עליהם ואיך כל צד סיקר אותם."
    return head("נושאים בחדשות | פוזיציה", desc, "/topics/") + nav() + f"""
<main id="main" class="text-page" style="max-width:860px"><h1>נושאים</h1>
<p>אנשים, ארגונים ומקומות שהופיעו ביותר מסיפור אחד. בכל נושא: כל הסיפורים, ואיך כל צד סיקר אותם.</p>
<div class="tp-chips">{items}</div></main>""" + footer()


def topics_sidebar(topics, stories, days=7):
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    hot = sorted(((k, sum(1 for s in v if s["date"] >= cutoff)) for k, v in topics.items()), key=lambda x: -x[1])
    hot = [(k, n) for k, n in hot if n][:10]
    if not hot:
        return ""
    chips = "".join(f'<a class="tp-chip" href="{url_topic(k)}">{esc(k)}</a>' for k, _ in hot)
    return f"""<div class="sidebar-block"><div class="col-label"><span class="col-label-text"># נושאים חמים</span><div class="col-label-line"></div></div>
<div class="tp-chips">{chips}<a class="tp-chip more" href="/topics/">כל הנושאים ←</a></div></div>"""


def story_topics(s):
    names = [n for n in dict.fromkeys(topic_name(e) for e in s.get("entities", [])) if n in TOPICS]
    if not names:
        return ""
    return '<div class="tp-chips story-tp">' + "".join(f'<a class="tp-chip" href="{url_topic(n)}">{esc(n)}</a>' for n in names) + "</div>"


# Permanent arena pages ("situation room"): every story and research brief about one front.
ARENAS = [
    ("iran", "איראן", "הזירה האיראנית: הגרעין, הטילים, הסנקציות והעימות עם ישראל.",
     ["איראן", "איראני", "טהרן", "חמינאי", "משמרות המהפכה", "Iran"]),
    ("lebanon", "לבנון", "הזירה הלבנונית: חיזבאללה, הגבול הצפוני וממשלת לבנון.",
     ["לבנון", "חיזבאללה", "חזבאללה", "ביירות", "נסראללה", "נעים קאסם", "Lebanon", "Hezbollah"]),
    ("gaza", "עזה", "רצועת עזה: חמאס, החטופים, הלחימה וההסדרים.",
     ["עזה", "חמאס", "רפיח", "חאן יונס", "החטופים", "Gaza", "Hamas"]),
    ("yemen", "תימן", "תימן והחות'ים: הטילים, הכטב\"מים והמצור בים האדום.",
     ["תימן", "חות'י", "חותי", "הים האדום", "Yemen", "Houthi"]),
    ("syria", "סוריה", "סוריה: הגבול ברמת הגולן, השלטון החדש בדמשק והכוחות הזרים.",
     ["סוריה", "סורית", "דמשק", "אל-שרע", "Syria"]),
    ("judea-samaria", "יהודה ושומרון", "יהודה ושומרון: פיגועים, מבצעים, התנחלויות והרשות הפלסטינית.",
     ["יהודה ושומרון", "יו\"ש", "שומרון", "חטיבת בנימין", "ג'נין", "שכם", "רמאללה", "הרשות הפלסטינית", "מאחז", "West Bank"]),
    ("usa", "ארה\"ב", "ארצות הברית וישראל: הממשל, הסיוע, ההסכמים והלחץ המדיני.",
     ["ארה\"ב", "ארצות הברית", "טראמפ", "וושינגטון", "הבית הלבן", "סנטקום", "פנטגון", "רוביו", "U.S.", "Trump"]),
    ("russia-ukraine", "רוסיה ואוקראינה", "המלחמה באוקראינה, רוסיה והקשר למזרח התיכון.",
     ["רוסיה", "אוקראינה", "פוטין", "זלנסקי", "מוסקבה", "קייב", "Russia", "Ukraine"]),
]
ARENA_BY_NAME = {name: slug for slug, name, _, _ in ARENAS}


def url_arena(slug):
    return f"/zira/{slug}.html"


def arenas_of(s):
    """Arena slugs a story or brief belongs to: the model's arena, plus keyword matches."""
    out = []
    if s.get("arena") in ARENA_BY_NAME:
        out.append(ARENA_BY_NAME[s["arena"]])
    text = " ".join([s.get("title", ""), s.get("headline", ""), s.get("tag", ""), s.get("region", ""),
                     s.get("summary_center", "")[:300], s.get("bluf", "")])
    for slug, _, _, kws in ARENAS:
        if slug not in out and any(k in text for k in kws):
            out.append(slug)
    return out


def render_arena(slug, name, intro, stories, briefs):
    stories = sorted(stories, key=lambda s: s.get("published_at") or s.get("created") or s["date"], reverse=True)
    briefs = sorted(briefs, key=lambda b: b.get("created") or b["date"], reverse=True)
    rows = "".join(story_row(s) for s in stories[:40]) or "<p>עדיין אין סיפורים בזירה הזו.</p>"
    intel = "".join(f'<a class="ar-brief" href="{url_intel(b)}"><span>{esc(b.get("institute_name", ""))}</span>{esc(b["headline"])}</a>'
                    for b in briefs[:8])
    last = stories[0] if stories else None
    status = f"עדכון אחרון: {time_label(last)}" if last else ""
    desc = f"חדר המצב של זירת {name}: {intro} כל הסיפורים, איך כל צד בתקשורת מציג אותם, וניתוחים של מכוני מחקר."
    ld = {"@context": "https://schema.org", "@type": "CollectionPage", "name": f"זירת {name}", "inLanguage": "he",
          "about": {"@type": "Place", "name": name}}
    extra = f'<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>'
    img = (last or {}).get("_img", "")
    return head(f"{name}: חדר מצב, כל הסיפורים מכל הצדדים | פוזיציה", desc, url_arena(slug), img, extra=extra) + nav("ar") + f"""
<main id="main" class="text-page" style="max-width:860px"><div class="tp-kicker"><a href="/zira/">זירות</a> ›</div>
<h1>זירת {esc(name)}</h1><p class="ar-intro">{esc(intro)}</p><div class="ar-status">{len(stories)} סיפורים · {status}</div>
{f'<h2 class="ar-h">מכוני המחקר על הזירה</h2><div class="ar-briefs">{intel}</div>' if intel else ''}
<h2 class="ar-h">כל הסיפורים</h2><section class="tp-sec">{rows}</section></main>""" + footer()


# ---------- events map ("situation room" map) ----------

def map_points(stories, days=30):
    """One entry per story that has a place: where, when, and its coverage numbers."""
    from zoneinfo import ZoneInfo
    from .geo import locate
    tz = ZoneInfo("Asia/Jerusalem")
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    out, off = [], []
    for s in stories:
        if s["date"] < cutoff:
            continue
        stamp = (s.get("published_at") or s.get("created") or s["date"] + "T12:00")[:16]
        try:
            iso = dt.datetime.fromisoformat(stamp).replace(tzinfo=tz).isoformat()
        except ValueError:
            iso = s["date"] + "T12:00:00+02:00"
        arenas = arenas_of(s)
        b = s.get("bias") or {"l": 0, "c": 0, "r": 0}
        item = {"u": url_story(s), "t": s["title"], "g": s.get("tag", ""), "ts": iso,
                "b": [b.get("l", 0), b.get("c", 0), b.get("r", 0)], "n": len(s.get("sources", [])),
                "a": [[a, name] for a in arenas for slug, name, _, _ in ARENAS if slug == a][:2]}
        place = locate(s, arenas)
        if place:
            key, label, lat, lon = place
            item.update({"k": key, "p": label, "y": lat, "x": lon})
            out.append(item)
        elif "usa" in arenas:
            off.append(item)
    return out, off


def render_map(stories):
    points, off = map_points(stories)
    data = json.dumps({"p": points, "o": off}, ensure_ascii=False).replace("</", "<\\/")
    desc = ("מפת האירועים של פוזיציה: כל אירוע ביטחוני ומדיני שנוגע לישראל, על המפה. "
            "לוחצים על נקודה ורואים איך השמאל, המרכז והימין בתקשורת מסקרים אותו.")
    ld = {"@context": "https://schema.org", "@type": "WebPage", "name": "מפת האירועים", "inLanguage": "he",
          "description": desc}
    extra = ('<link rel="stylesheet" href="/assets/map/leaflet.css">'
             f'<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>')
    return head("מפת האירועים: מה קורה בכל זירה, ואיך כל צד מסקר | פוזיציה", desc, "/map/", extra=extra) + nav("map") + f"""
<main id="main" class="map-page">
<div class="map-top"><div><h1>🛰 מפת האירועים</h1>
<p>כל נקודה היא מקום שבו קרה משהו. לוחצים עליה ורואים את הסיפורים משם, ואיך השמאל, המרכז והימין בתקשורת הישראלית מסקרים אותם.</p></div>
<div class="map-filter" role="group" aria-label="טווח זמן"><button data-d="1">24 שעות</button><button data-d="3">3 ימים</button><button data-d="7" class="on">שבוע</button><button data-d="30">חודש</button></div></div>
<div class="map-wrap"><div id="map" aria-label="מפת אירועים"></div>
<aside class="map-side"><div class="map-count" id="map-count"></div><div id="map-list"></div></aside></div>
<p class="map-legend"><span class="lg hot"></span>ב-24 השעות האחרונות <span class="lg warm"></span>ב-3 הימים האחרונים <span class="lg old"></span>קודם לכן ·
גודל הנקודה לפי מספר הסיפורים. המיקום נקבע לפי המקום שמוזכר בסיפור, ואם אין כזה, לפי מרכז הזירה. סיפורי פוליטיקה פנימית בלי מקום לא מופיעים במפה.</p>
</main>
<script src="/assets/map/leaflet.js"></script>
<script>
(function(){{
var D={data};
var map=L.map('map',{{zoomControl:true,attributionControl:true,minZoom:3,maxZoom:10,worldCopyJump:false}}).setView([31.5,41],5);
map.createPane('labels').style.zIndex=350;
map.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');
fetch('/assets/map/region.geojson').then(function(r){{return r.json();}}).then(function(g){{
 L.geoJSON(g,{{interactive:false,style:function(f){{var me=f.properties.n==='Israel';
  return {{color:me?'#4da3ff':'#2c3b4c',weight:me?1.4:0.8,fillColor:me?'#16283b':'#121922',fillOpacity:1}};}}}}).addTo(map).bringToBack();
}}).catch(function(){{}});
map.getContainer().style.background='#070a0e';
map.attributionControl.addAttribution('גבולות: Natural Earth');
[['ישראל',31.2,34.95],['סוריה',36,39.6],['ירדן',30.9,36.9],['מצרים',27,30],['ערב הסעודית',24,44.5],
 ['עיראק',33,43.5],['איראן',33.6,55.4],['תימן',15.9,48.5],['טורקיה',39.2,35],['אוקראינה',48.6,31.5],['רוסיה',53,42],['הים התיכון',34,28],
 ['המפרץ הפרסי',27.4,51.2],['הים האדום',21.5,38.3]].forEach(function(c){{
 L.marker([c[1],c[2]],{{pane:'labels',interactive:false,icon:L.divIcon({{className:'map-lbl',html:c[0],iconSize:null}})}}).addTo(map);}});
var layer=L.layerGroup().addTo(map), days=7, first=true;
function esc(s){{return String(s).replace(/[&<>"']/g,function(c){{return {{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c];}});}}
function ago(ts){{var h=(Date.now()-new Date(ts))/36e5;if(h<1)return 'לפני פחות משעה';if(h<24)return 'לפני '+Math.round(h)+' שעות';
 var d=Math.round(h/24);return d===1?'אתמול':'לפני '+d+' ימים';}}
function heat(ts){{var h=(Date.now()-new Date(ts))/36e5;return h<24?'hot':(h<72?'warm':'old');}}
var COL={{hot:'#ff4d4d',warm:'#f2b84b',old:'#4da3ff'}};
function bar(b){{return '<span class="mbar"><i class="bar-l" style="width:'+b[0]+'%"></i><i class="bar-c" style="width:'+b[1]+'%"></i><i class="bar-r" style="width:'+b[2]+'%"></i></span>';}}
function row(s){{return '<a class="mp-row" href="'+esc(s.u)+'"><span class="mp-when '+heat(s.ts)+'">'+ago(s.ts)+(s.g?' · '+esc(s.g):'')+'</span>'+
 '<b>'+esc(s.t)+'</b><span class="mp-cov">'+bar(s.b)+'<span>'+s.n+' מקורות · שמאל '+s.b[0]+'% · ימין '+s.b[2]+'%</span></span></a>';}}
function draw(){{
 layer.clearLayers();var cut=Date.now()-days*864e5,groups={{}},order=[];
 D.p.forEach(function(s){{if(new Date(s.ts)<cut)return;var g=groups[s.k];if(!g){{g=groups[s.k]={{k:s.k,p:s.p,y:s.y,x:s.x,items:[]}};order.push(g);}}g.items.push(s);}});
 order.forEach(function(g){{g.items.sort(function(a,b){{return new Date(b.ts)-new Date(a.ts);}});}});
 order.sort(function(a,b){{return b.items.length-a.items.length||new Date(b.items[0].ts)-new Date(a.items[0].ts);}});
 var total=0,list='';
 order.forEach(function(g){{
  total+=g.items.length;var h=heat(g.items[0].ts),r=6+Math.min(18,Math.sqrt(g.items.length)*5);
  var ar=g.items[0].a&&g.items[0].a[0];
  var html='<div class="mp-pop"><div class="mp-place">'+esc(g.p)+' · '+g.items.length+' סיפורים</div>'+g.items.slice(0,6).map(row).join('')+
   (g.items.length>6?'<div class="mp-more">ועוד '+(g.items.length-6)+'</div>':'')+(ar?'<a class="mp-arena" href="/zira/'+ar[0]+'.html">לחדר המצב של זירת '+esc(ar[1])+' ←</a>':'')+'</div>';
  if(h==='hot')L.circleMarker([g.y,g.x],{{radius:r+7,color:COL.hot,weight:1,opacity:.5,fill:false,className:'mp-pulse',interactive:false}}).addTo(layer);
  L.circleMarker([g.y,g.x],{{radius:r,color:'#0b0f14',weight:1.5,fillColor:COL[h],fillOpacity:.85}})
   .bindTooltip(esc(g.p)+' · '+g.items.length,{{direction:'top'}}).bindPopup(html,{{maxWidth:340,minWidth:260,maxHeight:330,autoPanPadding:[20,20]}}).addTo(layer);
  list+='<button class="mp-place-btn" data-k="'+esc(g.k)+'"><span class="lg '+h+'"></span>'+esc(g.p)+'<b>'+g.items.length+'</b></button>';
 }});
 var off=D.o.filter(function(s){{return new Date(s.ts)>=cut;}});
 if(off.length)list+='<div class="mp-off"><div class="mp-place">ארה"ב (מחוץ למפה) · '+off.length+'</div>'+off.slice(0,5).map(row).join('')+'</div>';
 if(first&&order.length){{first=false;map.fitBounds(order.map(function(g){{return [g.y,g.x];}}),{{padding:[30,30],maxZoom:6}});}}
 document.getElementById('map-count').textContent=total+' סיפורים ב-'+order.length+' מקומות';
 document.getElementById('map-list').innerHTML=list||'<p>אין אירועים בטווח הזה.</p>';
 document.querySelectorAll('.mp-place-btn').forEach(function(b){{b.addEventListener('click',function(){{
  var g=order.filter(function(x){{return x.k===b.dataset.k;}})[0];map.setView([g.y,g.x],Math.max(map.getZoom(),7),{{animate:false}});
  layer.eachLayer(function(m){{if(m.getPopup&&m.getPopup()&&m.getLatLng().equals([g.y,g.x]))m.openPopup();}});
  if(window.gtag)gtag('event','map_place_click',{{place:g.k}});}});}});
}}
document.querySelectorAll('.map-filter button').forEach(function(b){{b.addEventListener('click',function(){{
 document.querySelectorAll('.map-filter button').forEach(function(x){{x.classList.remove('on');}});b.classList.add('on');days=+b.dataset.d;draw();
 if(window.gtag)gtag('event','map_filter',{{days:days}});}});}});
map.on('popupopen',function(){{if(window.gtag)gtag('event','map_popup_open');}});
draw();
}})();
</script>""" + footer()


def map_side_card():
    return """<div class="sidebar-block"><a class="side-card map-card" href="/map/"><div class="side-inner"><span class="side-type">🛰 חדש: מפת האירועים</span>
<div class="side-title">מה קורה עכשיו בכל זירה, על המפה</div><div class="side-summary">איראן, לבנון, עזה, תימן, סוריה ויהודה ושומרון. לוחצים על נקודה ורואים איך כל צד מסקר.</div>
<span class="side-cta">למפה ←</span></div></a></div>"""


def render_arenas_index(groups):
    cards = []
    for slug, name, intro, _ in ARENAS:
        items = groups.get(slug, [])
        week = sum(1 for s in items if s["date"] >= (dt.date.today() - dt.timedelta(days=7)).isoformat())
        cards.append(f'<a class="ar-card" href="{url_arena(slug)}"><b>{esc(name)}</b><span>{esc(intro)}</span>'
                     f'<small>{week} סיפורים השבוע · {len(items)} בסך הכול</small></a>')
    desc = "חדר המצב של פוזיציה: כל הזירות שנוגעות לישראל, איראן, לבנון, עזה, תימן, סוריה, יהודה ושומרון וארה\"ב, ואיך כל צד בתקשורת מציג אותן."
    return head("זירות: חדר המצב של ישראל | פוזיציה", desc, "/zira/") + nav("ar") + f"""
<main id="main" class="text-page" style="max-width:860px"><h1>זירות</h1>
<p>כל חזית בעמוד אחד שמתעדכן כל כמה שעות: הסיפורים, איך כל צד מציג אותם, ומה אומרים מכוני המחקר.</p>
<div class="ar-grid">{"".join(cards)}</div></main>""" + footer()


def arenas_sidebar(groups, days=7):
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    rows = []
    for slug, name, _, _ in ARENAS:
        n = sum(1 for s in groups.get(slug, []) if s["date"] >= cutoff)
        rows.append((n, f'<a class="ar-row" href="{url_arena(slug)}"><span class="ar-dot{" hot" if n >= 3 else ""}"></span>{esc(name)}<b>{n}</b></a>'))
    rows.sort(key=lambda x: -x[0])
    return f"""<div class="sidebar-block"><div class="col-label"><span class="col-label-text">🛰 זירות</span><div class="col-label-line"></div></div>
<div class="ar-side">{"".join(r for _, r in rows)}<a href="/zira/" style="color:var(--left)">לכל הזירות ←</a></div></div>"""


def sidebar(stories, analyses):
    out = [map_side_card()]
    if analyses:
        a = analyses[0]
        tags = "".join(f'<span class="pill">{esc(x["name"])}</span>' for x in {x["name"]: x for x in a["sources"]}.values())
        out.append(f"""<div class="sidebar-block"><div class="col-label"><span class="col-label-text">🧠 תמונת מצב</span><div class="col-label-line"></div></div>
<a class="side-card" href="{url_analysis(a)}"><div class="side-inner"><span class="side-type">ניתוח גיאופוליטי · שבועי</span>
<div class="side-title">{esc(a['title'])}</div><div class="side-summary">{esc(a['intro'][:220])}</div>
<div class="pills">{tags}</div><span class="side-cta">לניתוח המלא ←</span></div></a></div>""")
    dis = disagreements(stories)
    if dis:
        items = "".join(f'<a href="{url_story(s)}">{esc(s["title"])}<small>{time_label(s)} · {len(s["sources"])} מקורות</small></a>'
                        for s in dis[:4])
        out.append(f"""<div class="sidebar-block"><div class="col-label"><span class="col-label-text">⚡ מחלוקות השבוע</span><div class="col-label-line"></div></div>
<div class="side-list">{items}<a href="/machloket.html" style="color:var(--left)">לכל המחלוקות ←</a></div></div>""")
    out.append(arenas_sidebar(ARENA_GROUPS))
    bs = blindspot_box(stories)
    if bs:
        out.append(bs)
    tp = topics_sidebar(TOPIC_GROUPS, stories)
    if tp:
        out.append(tp)
    room = intel_sidebar()
    if room:
        out.append(room)
    out.append(f'<div class="sidebar-block">{door_card("briefing")}</div><div class="sidebar-block">{door_card("bubble")}</div>')
    out.append("""<div class="sidebar-block"><a class="side-card" href="/about.html"><div class="side-inner"><span class="side-type">איך זה עובד</span>
<div class="side-summary">כל סיפור נאסף מכמה כלי תקשורת, ימין, מרכז ושמאל. אנחנו מראים מה מוסכם, איפה המחלוקת, ומקשרים לכל כתבה.</div>
<span class="side-cta">על השיטה ←</span></div></a></div>""")
    return "".join(out)


def render_home(stories, analyses, srcs):
    today = dt.date.today()
    date_bar = f"יום {DAYS_HE[today.weekday()]}, {heb_date(today)}"
    feed = "".join(story_card(s, srcs, lead=(i == 0)) for i, s in enumerate(stories[:8]))
    if len(stories) > 8:
        feed += ('<div class="col-label" style="margin-top:8px"><span class="col-label-text">עוד סיפורים</span><div class="col-label-line"></div></div>'
                 '<div class="srows">' + "".join(story_row(s) for s in stories[8:30]) + '</div>')
    old = legacy_stories()
    if len(stories) < 12 and old:
        feed += ('<div class="col-label" style="margin-top:22px"><span class="col-label-text">מהארכיון</span>'
                 '<div class="col-label-line"></div></div>' + "".join(legacy_card(x) for x in old[:12 - len(stories)]))
    if not feed:
        feed = '<p class="note">הסיפורים הראשונים יעלו בקרוב.</p>'
    desc = "חדשות ישראל מכל הצדדים: כל סיפור מסוכם מכמה כלי תקשורת, עם מה שמוסכם, נקודת המחלוקת ואיך השמאל והימין מציגים אותו."
    site_ld = {"@context": "https://schema.org", "@type": "WebSite", "name": "פוזיציה", "alternateName": "Pozitsia",
               "url": settings()["site_url"].rstrip("/") + "/"}
    org_ld = {"@context": "https://schema.org", "@type": "Organization", "name": "פוזיציה",
              "url": settings()["site_url"].rstrip("/") + "/", "logo": settings()["site_url"].rstrip("/") + "/icon-512.png"}
    extra = "".join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>' for x in (site_ld, org_ld))
    return head("פוזיציה | הבינו את החדשות, מכל הצדדים", desc, "/", extra=extra) + nav() + f"""
<div class="date-bar" id="date-bar">{date_bar}</div><script>(function(){{var e=document.getElementById('date-bar');if(!e)return;try{{e.textContent=new Date().toLocaleDateString('he-IL',{{weekday:'long',day:'numeric',month:'long',year:'numeric',timeZone:'Asia/Jerusalem'}});}}catch(x){{}}}})();</script>
<div class="hero-message"><h1 class="hero-h1">חדר המצב של ישראל. כל הזירות, כל הצדדים.</h1>
<p class="hero-sub">ביטחון, מלחמה, מדיניות וקונפליקטים שנוגעים לישראל. כל סיפור נאסף מעשרות כלי תקשורת, עם איך השמאל, המרכז והימין מציגים אותו, וניתוחים של מכוני מחקר מהארץ ומהעולם.</p></div>
<main id="main" class="page-layout"><div class="feed-col"><div class="col-label"><span class="col-label-text">הסיפורים של היום</span><div class="col-label-line"></div></div>{feed}
<a class="archive-item" href="/archive.html" style="text-align:center;color:var(--brand)">לכל הסיפורים בארכיון ←</a></div>
<aside class="sidebar-col">{sidebar(stories, analyses)}</aside></main>""" + footer()


def render_machloket(stories):
    dis = disagreements(stories)
    blocks = []
    for i, s in enumerate(dis, 1):
        meter = "".join(f'<i class="{"on" if k < round(s.get("disagreement", 0) / 2) else ""}"></i>' for k in range(5))
        blocks.append(f"""<div class="dis-item"><div class="dis-head"><div class="dis-rank">#{i} · {esc(s['tag'])} · {time_label(s)}</div>
<h2 class="dis-title"><a href="{url_story(s)}">{esc(s['title'])}</a></h2><div class="note">רמת מחלוקת <span class="meter">{meter}</span> · {len(s['sources'])} מקורות</div></div>
<div class="vs"><div><div class="side-l">איך השמאל מציג</div>{esc(s['summary_left'])}</div><div><div class="side-r">איך הימין מציג</div>{esc(s['summary_right'])}</div></div>
<div class="dis-foot"><b>נקודת המחלוקת:</b> {esc(s['dispute'])}</div></div>""")
    body = "".join(blocks) or '<p class="note">עדיין אין מספיק סיפורים השבוע עם כיסוי משני הצדדים.</p>'
    desc = "הסיפורים של השבוע שבהם השמאל והימין בתקשורת הישראלית מספרים הכי אחרת, זה לצד זה."
    return head("מחלוקות השבוע | פוזיציה", desc, "/machloket.html") + nav("dis") + f"""
<main id="main" class="text-page" style="max-width:900px"><h1>⚡ מחלוקות השבוע</h1>
<p>אותו אירוע, שני סיפורים. אלה הסיפורים של השבוע האחרון שבהם הפער בין איך שהשמאל ואיך שהימין מציגים אותם הוא הגדול ביותר.</p>
<div class="share" style="margin:10px 0 22px"><button data-share>שיתוף הרשימה</button></div>{body}</main>""" + footer()


def render_analysis(a):
    views = "".join(f"""<div class="card view"><h3>{esc(x['name'])}</h3><div class="full">{esc(x['full'])}</div>
<p style="font-size:15px;line-height:1.7">{esc(x['view'])}</p><a class="source-link" href="{esc(x['link'])}" target="_blank" rel="noopener nofollow">{esc(x['title'])} ←</a></div>"""
                    for x in a["sources"])
    kp = "".join(f"<li>{esc(p)}</li>" for p in a.get("key_points", []))
    names = " · ".join(dict.fromkeys(x["name"] for x in a["sources"]))
    return head(f"{a['title']} | תמונת מצב — פוזיציה", a["intro"][:155], url_analysis(a), kind="article") + nav("an") + f"""
<main id="main" class="an-wrap"><div class="an-type">🧠 תמונת מצב · {heb_date(a['date'])} · מבוסס על {esc(names)}</div>
<h1 class="an-title">{esc(a['title'])}</h1><p class="an-intro">{esc(a['intro'])}</p>
<div class="card"><div class="label" style="margin-bottom:6px">הבינו הכל תוך דקה</div><ol class="kp">{kp}</ol></div>
<h2 class="sources-label" style="margin-top:22px">מה אומר כל מכון</h2>{views}
<div class="bottom"><b>השורה התחתונה</b>{esc(a['bottom_line'])}</div>
<p class="note" style="margin-top:14px">הניתוח נכתב בעזרת בינה מלאכותית על סמך הפרסומים המקושרים ונבדק לפני פרסום.</p>
<div class="share" style="margin-top:14px"><button data-share>שיתוף</button></div></main>""" + footer()


def render_analysis_index(analyses):
    items = "".join(f'<a class="archive-item" href="{url_analysis(a)}">{esc(a["title"])}<br><span class="note">{heb_date(a["date"])}</span></a>'
                    for a in analyses) or '<p class="note">הניתוח הראשון יעלה השבוע.</p>'
    return head("תמונת מצב | פוזיציה", "ניתוחים שבועיים שמשווים בין מכוני מחקר מובילים.", "/analysis/") + nav("an") + \
        f'<main id="main" class="text-page"><h1>🧠 תמונת מצב</h1><p>פעם בשבוע: נושא אחד, כמה מכוני מחקר, ואיפה הם חלוקים.</p>{items}</main>' + footer()


def render_archive(stories):
    items = [(s["date"], url_story(s), s["title"]) for s in stories]
    items += [(x["date"], x["link"], x["title"]) for x in legacy_stories()]
    items.sort(key=lambda i: i[0], reverse=True)
    out, last = [], None
    for d, link, title in items:
        if d != last:
            out.append(f'<div class="archive-day">{heb_date(d)}</div>')
            last = d
        out.append(f'<a class="archive-item" href="{esc(link)}">{esc(title)}</a>')
    return head("ארכיון | פוזיציה", "כל הסיפורים שפורסמו בפוזיציה.", "/archive.html") + nav("arc") + \
        f'<main id="main" class="text-page"><h1>ארכיון</h1>{"".join(out)}</main>' + footer()


LEAN5_HE = {"left": "שמאל", "center-left": "מרכז-שמאל", "center": "מרכז", "center-right": "מרכז-ימין", "right": "ימין"}
SECTOR_HE = {"general": "כללי", "religious-zionist": "דתי-לאומי", "haredi": "חרדי", "arab": "ערבי",
             "international": "בינלאומי", "israeli-english": "ישראלי באנגלית"}
CONF_HE = {"high": "גבוהה", "medium": "בינונית", "low": "נמוכה"}


def render_about():
    srcs = sources_config()
    from .method import SETTINGS as M
    rows = "".join(
        f'<tr><td>{esc(s["name"])}</td><td><span class="lean {s["lean"]}">{LEAN5_HE.get(s.get("lean5", s["lean"]), "")}</span></td>'
        f'<td>{SECTOR_HE.get(s.get("sector", "general"), "")}</td><td>{CONF_HE.get(s.get("confidence", ""), "")}</td></tr>'
        for s in srcs["sources"] if s.get("feeds") or s.get("site"))
    inst = "".join(f'<li><b>{esc(i["name"])}</b>, {esc(i["full"])}</li>' for i in srcs.get("institutes", []))
    return head("איך זה עובד | פוזיציה", "איך פוזיציה בוחרת סיפורים, מסכמת אותם, מחשבת את פס הנטייה ומזהה נקודות עיוורות.", "/about.html") + nav("about") + f"""
<main id="main" class="text-page"><h1>איך פוזיציה עובדת</h1>
<p>כל כמה שעות אנחנו אוספים את הכתבות האחרונות מכלי התקשורת בישראל ומכלי תקשורת בינלאומיים (שמתורגמות לעברית), ומחפשים את האירועים שהכי הרבה כלי תקשורת, משני צידי המפה, מדווחים עליהם.</p>
<h2>שלושה עקרונות</h2><ul>
<li><b>נטייה, אמינות ואיכות הן שלושה דברים נפרדים.</b> כלי תקשורת יכול לנטות לצד אחד ולדווח בדייקנות, ולהפך.</li>
<li><b>כל סימון ניתן להסבר ולשחזור.</b> פס הנטייה והנקודות העיוורות נספרים מטבלאות ונתונים שמפורסמים כאן, לא מניחוש של מודל.</li>
<li><b>בינה מלאכותית מסכמת, לא שופטת.</b> המודל כותב את הסיכומים ומאשר אילו כתבות עוסקות באותו אירוע. הוא לא קובע את הנטייה של אף כלי תקשורת ולא מכריז על נקודה עיוורת.</li></ul>
<h2>מה יש בכל סיפור</h2><ul>
<li><b>סיכום עובדתי</b> של מה שקרה, רק עובדות שמופיעות ברוב הכתבות.</li>
<li><b>איך השמאל ואיך הימין מציגים</b> את האירוע, על סמך הכתבות של המקורות מכל צד.</li>
<li><b>מה מוסכם ומה במחלוקת</b> בין המקורות.</li>
<li><b>קישור לכל כתבה</b> במקור. אנחנו לא מעתיקים כתבות, רק מסכמים ומפנים.</li></ul>
<h2>איך כתבות מקובצות לסיפור</h2><p>כתבות נחשבות לאותו סיפור אם הן מדווחות על אותה פעולה, של אותם גורמים, באותו מועד. התאמה ראשונית נעשית לפי מילים משותפות, ומודל מקומי מאשר כל כתבה. כתבה שייכת לסיפור אחד בלבד. מאמרי דעה וטורים מוצגים, אבל לא נספרים כסיקור חדשותי.</p>
<h2>פס הנטייה</h2><p>הפס מראה כמה מהמקורות שסיקרו את הסיפור נוטים שמאלה, למרכז או ימינה. הוא נספר אוטומטית לפי הטבלה למטה.</p>
<h2 id="blindspots">נקודות עיוורות</h2>
<p>בישראל יש יותר כלי תקשורת דיגיטליים בצד הימני של המפה מאשר בשמאלי, ולכן ספירה פשוטה תמיד תראה ש"השמאל לא סיקר". במקום זה אנחנו בודקים אם השתיקה של צד אחד חריגה ביחס להרגלים שלו:</p>
<ol>
<li>לכל כלי תקשורת מחשבים שיעור סיקור בסיסי: באיזה חלק מהסיפורים של {M["window_days"]} הימים האחרונים הוא דיווח, מתוך הימים שבהם פעל.</li>
<li>סיפור נבדק רק אם דיווחו עליו לפחות {M["min_israeli"]} כלי תקשורת ישראליים, ולפחות {M["min_heavy_side"]} מהם מאותו צד.</li>
<li>אם אף כלי מהצד השני שפעל באותו יום לא דיווח, מחשבים את הסיכוי שכולם פספסו במקרה (מכפלת הסיכויים של כל אחד לא לסקר).</li>
<li>אם הסיכוי נמוך מ-{int(M["p_absence"] * 100)}%, הסיפור מסומן "נקודה עיוורת". אחרת הוא מסומן רק "לא סוקר בכלי הצד השני שבמעקב", והחישוב מוצג.</li>
<li>הסימון נקבע {M["settle_hours"]} שעות אחרי הדיווח הראשון, כדי לתת לכלי תקשורת לדווח באיחור. אירוע שהתחיל בשבת לא נספר מול כלי תקשורת שלא מפרסמים בשבת.</li>
<li>כלי תקשורת בינלאומיים לא נכנסים לחישוב, כי הנטייה שלהם מתייחסת ליחס לישראל ולא למפה הפוליטית הישראלית.</li></ol>
<p>הבדל בזווית, כשכל הצדדים דיווחו אבל הציגו את האירוע אחרת, הוא לא נקודה עיוורת. הוא מוצג בכל סיפור תחת "נקודת המחלוקת".</p>
<h2 id="sources">המקורות ונטייתם</h2><p>הנטייה היא הערכה של הקו המערכתי הכללי, לא של כל כתב או כתבה. היא נקבעת לפי ארבעה צירים: ביטחון וסכסוך, ממשלה ומערכת המשפט, דת ומדינה, וקהל ובעלות. רמת הביטחון אומרת כמה הסיווג מבוסס: כשהיא נמוכה, "מרכז-שמאל" או "מרכז-ימין" נספרים כמרכז בחישוב הנקודות העיוורות.</p>
<table class="src"><tr><th>מקור</th><th>נטייה</th><th>מגזר</th><th>ביטחון בסיווג</th></tr>{rows}</table>
<h2>מגבלות</h2><ul>
<li>אנחנו רואים רק כתבות שמופיעות בפידים (RSS) של כלי התקשורת. כתבה שלא הופיעה שם נראית אצלנו כאילו לא פורסמה.</li>
<li>אנחנו לא יודעים איפה כתבה הוצבה באתר (ראשית או משנית), ולכן לא מודדים בולטות.</li>
<li>הודעות של דובר צה"ל והצנזורה גורמות לכתבות ביטחון להיראות דומות בכל כלי התקשורת. דמיון כזה הוא לא הסכמה.</li>
<li>המודל המקומי יכול לטעות בתרגום, בשיוך כתבה לסיפור ובניסוח המסגור. לכן כל סיפור מקשר לכתבות המקור.</li></ul>
<h2>בינה מלאכותית</h2><p>הסיכומים נכתבים אוטומטית בעזרת מודל בינה מלאכותית, על סמך הכתבות המקושרות בלבד, ועוברים בדיקות איכות אוטומטיות לפני פרסום. אם מצאתם טעות, נשמח לתיקון.</p>
<h2>תמונת מצב שבועית</h2><p>פעם בשבוע אנחנו משווים בין פרסומים של מכוני מחקר על נושא אחד:</p><ul>{inst}</ul>
</main>""" + footer()


def render_rss(stories):
    base = settings()["site_url"]
    items = "".join(f"<item><title>{esc(s['title'])}</title><link>{base}{url_story(s)}</link><guid>{base}{url_story(s)}</guid>"
                    f"<pubDate>{dt.datetime.fromisoformat(s['date']):%a, %d %b %Y} 07:00:00 +0200</pubDate>"
                    f"<description>{esc(s['summary_center'])}</description></item>" for s in stories[:40])
    return (f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>פוזיציה</title><link>{base}/</link>'
            f'<description>חדשות ישראל מכל הצדדים</description><language>he</language>{items}</channel></rss>')


def render_sitemap(paths):
    base = settings()["site_url"]
    urls = "".join(f"<url><loc>{base}{p}</loc><lastmod>{d}</lastmod></url>" for p, d in paths)
    return f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'


def render_news_sitemap(stories):
    """Google News sitemap: only stories from the last 2 days."""
    base = settings()["site_url"]
    cutoff = (dt.date.today() - dt.timedelta(days=2)).isoformat()
    items = []
    for s in stories:
        if s["date"] < cutoff:
            continue
        when = s.get("published_at") or s.get("created") or s["date"]
        if "T" in when and "+" not in when:
            when += ":00+02:00" if when.count(":") == 1 else "+02:00"
        items.append(f"<url><loc>{base}{url_story(s)}</loc><news:news><news:publication><news:name>פוזיציה</news:name>"
                     f"<news:language>he</news:language></news:publication><news:publication_date>{esc(when)}</news:publication_date>"
                     f"<news:title>{esc(s['title'])}</news:title></news:news></url>")
    return ('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
            'xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">' + "".join(items) + "</urlset>")


# ---------- data product ----------

def lean_bar(c):
    n = (c["left"] + c["center"] + c["right"]) or 1
    l, r = round(100 * c["left"] / n), round(100 * c["right"] / n)
    return bias_bar({"l": l, "c": 100 - l - r, "r": r}, labels=False)


def entity_stats(stories):
    stats = {}
    for s in stories:
        for e in s.get("entities") or []:
            x = stats.setdefault(e, {"name": e, "stories": 0, "left": 0, "center": 0, "right": 0, "dis": 0})
            x["stories"] += 1
            for k in ("left", "center", "right"):
                x[k] += s["bias"]["count"].get(k, 0)
            x["dis"] += s.get("disagreement", 0)
    return sorted(stats.values(), key=lambda x: (x["stories"], x["left"] + x["center"] + x["right"]), reverse=True)


def outlet_stats(stories, srcs):
    out = {sid: {"id": sid, "stories": 0} for sid in srcs}
    for s in stories:
        for sid in {x["source"] for x in s["sources"]}:
            if sid in out:
                out[sid]["stories"] += 1
    return sorted(out.values(), key=lambda x: x["stories"], reverse=True)


def stories_export(stories, srcs):
    base = settings()["site_url"].rstrip("/")
    return [{
        "id": s["id"], "date": s["date"], "url": base + url_story(s), "title": s["title"], "tag": s.get("tag", ""),
        "entities": s.get("entities") or [], "disagreement": s.get("disagreement", 0),
        "coverage": s["bias"]["count"], "summary": s.get("summary_center", ""),
        "frames": {"left": s.get("summary_left", ""), "right": s.get("summary_right", "")},
        "sources": [{"outlet": x["source"], "lean": srcs.get(x["source"], {}).get("lean", "center"),
                     "link": x["link"], "published": x.get("published")} for x in s["sources"]],
    } for s in stories]


def render_data(stories, srcs):
    from .archive import load_coverage
    cov = load_coverage()
    days = sorted({r["day"] for r in cov})
    since = min([s["date"] for s in stories] + days) if (stories or days) else dt.date.today().isoformat()
    tiles = [(len(srcs), "כלי תקשורת במעקב"), (len(stories), "סיפורים מנותחים"),
             (len(cov), "כתבות בארכיון"), (len({s["date"] for s in stories} | set(days)), "ימי נתונים")]
    if not cov:
        tiles = [t for t in tiles if t[1] != "כתבות בארכיון"]
    tiles_html = "".join(f'<div class="stat"><b>{n:,}</b><span>{esc(t)}</span></div>' for n, t in tiles)

    blind = [s for s in stories if (s.get("_bs") or {}).get("kind") in GAPS][:8]
    blind_html = "".join(
        f'<a class="archive-item" href="{url_story(s)}">{esc(s["title"])}<br><span class="note">'
        f'{BS_LABEL[(s["_bs"]["kind"], s["_bs"]["missing"])]} · {heb_date(s["date"])}</span></a>'
        for s in blind) or '<p class="note">אין כרגע סיפורים שסוקרו בעיקר בצד אחד.</p>'

    ents = entity_stats(stories)[:12]
    ent_rows = "".join(
        f'<tr><td><b>{esc(e["name"])}</b></td><td>{e["stories"]}</td><td style="min-width:140px">{lean_bar(e)}</td>'
        f'<td>{round(e["dis"] / e["stories"], 1)}</td></tr>' for e in ents)

    outs = outlet_stats(stories, srcs)
    total = len(stories) or 1
    week = load_coverage(days=7)
    vol = {}
    for r in week:
        vol[r["source"]] = vol.get(r["source"], 0) + 1
    out_rows = "".join(
        f'<tr><td>{esc(srcs[o["id"]]["name"])}</td><td><span class="lean {srcs[o["id"]]["lean"]}">{LEAN_HE[srcs[o["id"]]["lean"]]}</span></td>'
        f'<td>{o["stories"]} ({round(100 * o["stories"] / total)}%)</td><td>{vol.get(o["id"], "—")}</td></tr>'
        for o in outs)

    desc = "פוזיציה דאטה: מאגר מובנה של סיקור החדשות בישראל. מי מסקר מה, איך כל צד מציג את זה ומה כל צד משמיט."
    return head("פוזיציה דאטה | מי מסקר מה בתקשורת הישראלית", desc, "/data/") + nav("data") + f"""
<main id="main" class="text-page data-page" style="max-width:960px">
<h1>פוזיציה דאטה</h1>
<p class="lead">כל בוקר אנחנו אוספים את הכתבות מ-{len(srcs)} כלי תקשורת, משמאל, מרכז וימין, ומתייגים כל סיפור לפי מי סיקר אותו, את מי הוא מזכיר ואיך כל צד מציג אותו. מהנתונים האלה אנחנו בונים מוצרי מידע לארגונים.</p>
<div class="stats">{tiles_html}</div>
<p class="note">הנתונים נאספים מאז {heb_date(since)}, והמאגר גדל כל יום.</p>

<h2>למי זה מיועד</h2>
<div class="doors">{door_card("lens")}{door_card("monitor", red=True)}{door_card("research")}</div>

<h2>השמות שבחדשות</h2>
<p>האנשים, הארגונים והמקומות שהופיעו בהכי הרבה סיפורים, ואיזה צד של המפה סיקר אותם. "מחלוקת" היא הממוצע (0-10) של עד כמה המקורות חלוקים בסיפורים עליהם.</p>
<table class="src"><tr><th>שם</th><th>סיפורים</th><th>מי סיקר (שמאל · מרכז · ימין)</th><th>מחלוקת</th></tr>{ent_rows}</table>

<h2>נקודות עיוורות</h2>
<p>סיפורים שסוקרו רק בצד אחד של המפה התקשורתית.</p>
<div>{blind_html}</div>

<h2>מי מסקר מה</h2>
<p>בכמה מהסיפורים שניתחנו הופיע כל כלי תקשורת, וכמה כתבות הוא פרסם ב-7 הימים האחרונים בארכיון שלנו.</p>
<table class="src"><tr><th>מקור</th><th>נטייה</th><th>הופיע בסיפורים</th><th>כתבות ב-7 ימים</th></tr>{out_rows}</table>

<h2>הנתונים עצמם</h2>
<p>דוגמה למבנה הנתונים של כל סיפור (מקורות, נטייה, ישויות, מסגור ורמת מחלוקת): <a href="/data/stories.json" dir="ltr">stories.json</a>. אנחנו שומרים כותרות וקישורים בלבד, לא את הטקסט המלא של הכתבות.</p>
<p class="note">הנטייה של כל מקור היא הערכה כללית של הקו המערכתי שלו, ראו <a href="/about.html#sources">המקורות ונטייתם</a>.</p>
</main>""" + footer()



# ---------- חדר המצב (intel briefs) ----------

def url_intel(b):
    return f"/intel/{b['id']}.html"


def intel_time(b):
    try:
        d = dt.date.fromisoformat(b["date"])
    except ValueError:
        return ""
    diff = (dt.date.today() - d).days
    return "היום" if diff == 0 else "אתמול" if diff == 1 else heb_date(b["date"])


def intel_sidebar(limit=4):
    briefs = load_all(INTEL)[:limit]
    if not briefs:
        return ""
    rows = []
    for b in briefs:
        img = ensure_image(b)
        thumb = f'<img src="{esc(img)}" alt="" loading="lazy">' if img else ""
        rows.append(f"""<a class="ir-item" href="{url_intel(b)}">{thumb}<div class="ir-txt"><span class="ir-region">{esc(b.get('region', ''))}</span>
<div class="ir-head">{esc(b['headline'])}</div><div class="ir-src">{esc(b['institute_name'])} · {intel_time(b)}</div></div></a>""")
    return f"""<div class="sidebar-block"><div class="intel-room"><div class="ir-top"><span class="ir-dot"></span>חדר המצב<span class="ir-tag">OSINT · מכוני מחקר</span></div>
<div class="ir-sub">תדריכים קצרים מתוך פרסומים של מכוני מחקר לביטחון ומדיניות. כל תדריך מקושר למקור.</div>
{''.join(rows)}<a class="ir-all" href="/intel/">לכל התדריכים ←</a></div></div>"""


def render_intel(b):
    img = b.get("_img", "")
    pts = "".join(f"<li>{esc(p)}</li>" for p in b.get("points", []))
    watch = f'<div class="ib-watch"><b>מה לעקוב:</b> {esc(b["watch"])}</div>' if b.get("watch") else ""
    pic = (f'<figure class="ib-fig"><img src="{esc(img)}" alt=""><figcaption>תמונה/מפה: <a href="{esc(b["link"])}" target="_blank" '
           f'rel="noopener nofollow">{esc(b["institute_name"])}</a></figcaption></figure>') if img else ""
    return head(f"{b['headline']} | חדר המצב — פוזיציה", b["bluf"][:155], url_intel(b), img, "article") + nav("intel") + f"""
<main id="main" class="intel-page"><div class="ib">
<div class="ib-meta"><span class="ir-dot"></span>חדר המצב · {esc(b.get('region', ''))} · {heb_date(b['date'])}</div>
<h1 class="ib-title">{esc(b['headline'])}</h1>
<div class="ib-bluf"><span>שורה תחתונה</span>{esc(b['bluf'])}</div>
{pic}
<h2 class="ib-h">ממצאים עיקריים</h2><ul class="ib-points">{pts}</ul>{watch}
<div class="ib-source">מקור: <b>{esc(b['institute_full'])}</b> ({esc(b['institute_name'])})<br>
<a href="{esc(b['link'])}" target="_blank" rel="noopener nofollow">{esc(b['title_orig'])} ←</a></div>
<p class="note">התדריך הוא סיכום של פרסום המכון, שנכתב בעזרת בינה מלאכותית. הטענות והממצאים הם של המכון, לא של פוזיציה. לפרטים המלאים קראו את הפרסום המקורי.</p>
</div></main>""" + footer()


def render_intel_index(briefs):
    items = "".join(f"""<a class="ir-item big" href="{url_intel(b)}">{f'<img src="{esc(b.get("_img"))}" alt="" loading="lazy">' if b.get("_img") else ""}
<div class="ir-txt"><span class="ir-region">{esc(b.get('region', ''))}</span><div class="ir-head">{esc(b['headline'])}</div>
<div class="ir-bluf">{esc(b['bluf'])}</div><div class="ir-src">{esc(b['institute_name'])} · {heb_date(b['date'])}</div></div></a>"""
                    for b in briefs) or '<p class="note" style="color:#9fb3c8">התדריכים הראשונים יעלו בקרוב.</p>'
    return head("חדר המצב | תדריכי מודיעין גלוי — פוזיציה",
                "תדריכים קצרים מתוך פרסומים של מכוני מחקר לביטחון ומדיניות: INSS, ISW, אלמא, RUSI ועוד.", "/intel/") + nav("intel") + f"""
<main id="main" class="intel-page"><div class="ib"><div class="ib-meta"><span class="ir-dot"></span>חדר המצב</div>
<h1 class="ib-title">תדריכי מודיעין גלוי</h1>
<p class="ib-lead">מה אומרים מכוני המחקר לביטחון ומדיניות, בתמצית ובעברית. כל תדריך מסכם פרסום אחד ומקשר אליו.</p>
<div class="intel-room flat">{items}</div></div></main>""" + footer()


# ---------- main ----------

def x_post_text(s, srcs, campaign="manual"):
    """Ready-to-post text for X: headline, who covered it, link. Kept well under 280 characters."""
    c = s["bias"]["count"]
    url = f"{settings()['site_url'].rstrip('/')}{url_story(s)}?utm_source=x&utm_medium=social&utm_campaign={campaign}"
    title = s["title"] if len(s["title"]) <= 120 else s["title"][:117] + "..."
    lines = [title, "", f"מי סיקר: שמאל {c['left']} · מרכז {c['center']} · ימין {c['right']}"]
    if c["left"] and not c["right"]:
        lines.append("⚠ הימין לא סיקר את זה")
    elif c["right"] and not c["left"]:
        lines.append("⚠ השמאל לא סיקר את זה")
    else:
        lines.append("איך כל צד מציג את זה 👇")
    return "\n".join(lines + ["", url])


def render_x_posts(stories, srcs):
    """Private helper page (not linked, noindex): one-tap X posts for the latest stories."""
    from urllib.parse import quote
    latest = sorted(stories, key=lambda s: s.get("published_at") or s.get("created") or s["date"], reverse=True)[:15]
    cards = []
    for s in latest:
        txt = x_post_text(s, srcs)
        cards.append(f"""<div class="xp" data-id="{esc(s['id'])}"><div class="xp-top"><span class="xp-time">{time_label(s)}</span>
<label class="xp-done"><input type="checkbox"> פורסם</label></div>
<textarea readonly rows="9">{esc(txt)}</textarea>
<div class="xp-btns"><a class="xp-go" href="https://x.com/intent/post?text={quote(txt)}" target="_blank" rel="noopener">פרסום ב-X</a>
<button class="xp-copy" type="button">העתקה</button></div></div>""")
    return f"""<!DOCTYPE html><html lang="he" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow">
<title>פוסטים ל-X | פוזיציה</title><style>
body{{font-family:system-ui,sans-serif;background:#eceef1;margin:0;padding:16px;color:#1a1a1a}}
h1{{font-size:20px;margin:0 0 4px}} p.sub{{color:#666;font-size:13px;margin:0 0 16px}}
.xp{{background:#fff;border:1px solid #d9dde3;border-radius:12px;padding:12px;margin:0 auto 14px;max-width:560px}}
.xp.done{{opacity:.45}} .xp-top{{display:flex;justify-content:space-between;font-size:12px;color:#888;margin-bottom:6px}}
textarea{{width:100%;box-sizing:border-box;font:15px/1.5 system-ui;border:1px solid #e3e3e3;border-radius:8px;padding:8px;resize:vertical;direction:rtl}}
.xp-btns{{display:flex;gap:8px;margin-top:8px}} .xp-go,.xp-copy{{flex:1;text-align:center;padding:10px;border-radius:8px;font-weight:700;font-size:15px;border:0;cursor:pointer;text-decoration:none}}
.xp-go{{background:#000;color:#fff}} .xp-copy{{background:#f0f0ee;color:#1a1a1a}}
</style></head><body><h1>פוסטים ל-X</h1><p class="sub">הכתבות האחרונות, מהחדשה לישנה. "פרסום ב-X" פותח את X עם הטקסט מוכן. הדף לא מקושר מהאתר ולא נסרק בגוגל.</p>
{''.join(cards)}
<script>
let done={{}};try{{done=JSON.parse(localStorage.getItem('xp-done')||'{{}}')}}catch(e){{}}
document.querySelectorAll('.xp').forEach(function(c){{var id=c.dataset.id,cb=c.querySelector('input');
if(done[id]){{cb.checked=true;c.classList.add('done')}}
function mark(v){{done[id]=v;c.classList.toggle('done',v);cb.checked=v;try{{localStorage.setItem('xp-done',JSON.stringify(done))}}catch(e){{}}}}
cb.addEventListener('change',function(){{mark(cb.checked)}});
c.querySelector('.xp-go').addEventListener('click',function(){{mark(true)}});
c.querySelector('.xp-copy').addEventListener('click',function(){{var t=c.querySelector('textarea');
(navigator.clipboard?navigator.clipboard.writeText(t.value):Promise.reject()).catch(function(){{t.select();document.execCommand('copy')}});this.textContent='הועתק ✓'}});}});
</script></body></html>"""


def main():
    srcs = sources_by_id()
    stories = [s for s in load_all(STORIES) if s.get("type") == "story" and s.get("status") != "hidden"]
    from .method import evaluate_all
    evaluate_all(stories)
    analyses = load_all(ANALYSES)
    SITE.mkdir(exist_ok=True)

    legacy = ROOT / "legacy"
    if legacy.exists():
        shutil.copytree(legacy, SITE, dirs_exist_ok=True)
    (SITE / "assets").mkdir(exist_ok=True)
    shutil.copy(TEMPLATES / "style.css", SITE / "assets" / "style.css")
    shutil.copy(TEMPLATES / "theme-situation.css", SITE / "assets" / "theme-situation.css")
    shutil.copytree(TEMPLATES / "map", SITE / "assets" / "map", dirs_exist_ok=True)
    for extra in ("icon-192.png", "icon-512.png", "apple-touch-icon.png", "favicon-48.png"):
        if (TEMPLATES / extra).exists():
            shutil.copy(TEMPLATES / extra, SITE / extra)
    for extra in ("og-default.png", "favicon.ico"):
        if (TEMPLATES / extra).exists():
            shutil.copy(TEMPLATES / extra, SITE / ("assets/" + extra if extra.endswith("png") else extra))

    global TOPICS, TOPIC_GROUPS, ARENA_GROUPS
    ARENA_GROUPS = {}
    for st in stories:
        for a in arenas_of(st):
            ARENA_GROUPS.setdefault(a, []).append(st)
    TOPIC_GROUPS = build_topics(stories, srcs)
    TOPICS = {k: topic_slug(k) for k in TOPIC_GROUPS}
    for s in stories:
        s["_img"] = ensure_image(s)
        write(url_story(s), render_story(s, srcs))
    # stories merged into another story: the old address forwards to the merged one
    base = settings()["site_url"].rstrip("/")
    for old_id, new_id in (load_json(ROOT / "data" / "redirects.json", {}) or {}).items():
        to = f"{base}/story/{new_id}.html"
        write(f"/story/{old_id}.html", f'''<!DOCTYPE html><html lang="he"><head><meta charset="utf-8">
<meta name="robots" content="noindex"><link rel="canonical" href="{to}">
<meta http-equiv="refresh" content="0; url={to}"><title>פוזיציה</title></head>
<body><a href="{to}">לסיפור</a></body></html>''')
    from . import pages
    topic_extra = pages.build(globals(), stories, srcs)
    for name, items in TOPIC_GROUPS.items():
        html = render_topic(name, items)
        if topic_extra.get(name):
            html = html.replace('</div>\n<section class="tp-sec">', "</div>\n" + topic_extra[name] + '<section class="tp-sec"><h2>כל הסיפורים</h2>', 1)
        write(url_topic(name), html)
    write("/topics/index.html", render_topics_index(TOPIC_GROUPS))
    write("/blindspot.html", render_blindspot(stories))
    briefs = load_all(INTEL)
    for b in briefs:
        b["_img"] = ensure_image(b)
        write(url_intel(b), render_intel(b))
    write("/intel/index.html", render_intel_index(briefs))
    brief_groups = {}
    for b in briefs:
        for a in arenas_of(b):
            brief_groups.setdefault(a, []).append(b)
    for slug, name, intro, _ in ARENAS:
        write(url_arena(slug), render_arena(slug, name, intro, ARENA_GROUPS.get(slug, []), brief_groups.get(slug, [])))
    write("/zira/index.html", render_arenas_index(ARENA_GROUPS))
    write("/map/index.html", render_map(stories))
    for a in analyses:
        write(url_analysis(a), render_analysis(a))

    today = dt.date.today().isoformat()
    write("/index.html", render_home(stories, analyses, srcs))
    write("/machloket.html", render_machloket(stories))
    write("/analysis/index.html", render_analysis_index(analyses))
    write("/archive.html", render_archive(stories))
    write("/about.html", render_about())
    write("/data/index.html", render_data(stories, srcs))
    write("/data/stories.json", json.dumps(stories_export(stories, srcs), ensure_ascii=False, indent=1))
    write("/rss.xml", render_rss(stories))
    write("/share-x/index.html", render_x_posts(stories, srcs))
    write("/home.html", '<!DOCTYPE html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url=/">'
                        '<link rel="canonical" href="/"><title>פוזיציה</title>')
    write("/404.html", head("הדף לא נמצא | פוזיציה", "", "/404.html") + nav() +
          '<main id="main" class="text-page"><h1>הדף לא נמצא</h1><p><a href="/">לעמוד הבית ←</a></p></main>' + footer())
    paths = [("/", today), ("/machloket.html", today), ("/analysis/", today), ("/archive.html", today), ("/about.html", today), ("/data/", today)]
    paths += [(url_story(s), s["date"]) for s in stories] + [(url_analysis(a), a["date"]) for a in analyses]
    paths += [("/intel/", today)] + [(url_intel(b), b["date"]) for b in briefs]
    paths += [("/blindspot.html", today), ("/topics/", today)]
    paths += [("/map/", today), ("/zira/", today)] + [(url_arena(slug), today) for slug, _, _, _ in ARENAS]
    paths += [(url_topic(k), max(s["date"] for s in v)) for k, v in TOPIC_GROUPS.items()]
    paths += [(p, today) for p in globals().get("OUTLET_PATHS", [])]
    if legacy.exists():
        paths += [("/" + p.relative_to(legacy).as_posix(), "2026-07-23") for p in legacy.rglob("*.html") if p.name != "home.html"]
    write("/sitemap.xml", render_sitemap(paths))
    write("/news-sitemap.xml", render_news_sitemap(stories))
    write("/robots.txt", f"User-agent: *\nAllow: /\nSitemap: {settings()['site_url']}/sitemap.xml\n"
                         f"Sitemap: {settings()['site_url']}/news-sitemap.xml\n")
    if settings().get("indexnow_key"):
        write(f"/{settings()['indexnow_key']}.txt", settings()["indexnow_key"])
    write("/CNAME", settings()["site_url"].split("//")[1] + "\n")
    write("/.nojekyll", "")
    log(f"build: {len(stories)} stories, {len(analyses)} analyses -> docs/")


if __name__ == "__main__":
    main()
