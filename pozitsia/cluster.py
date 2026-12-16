"""Group articles from different outlets that report the same event.

Step 1 (fast, no model): TF-IDF similarity on Hebrew words, greedy clustering.
Step 2 (local model): for the strongest candidate clusters, gemma confirms which
headlines really describe the same event and rates how newsworthy it is.
"""
import math
import re
from collections import Counter, defaultdict

from .common import log, settings, sources_by_id
from .llm import generate_json

WORD_RE = re.compile(r"[֐-׿a-zA-Z0-9\"']{2,}")
PREFIX = "והבלמשכ"
STOP = set("""
של את על עם זה זו זאת הוא היא הם הן אני אנחנו אתם לא כי גם אם או אבל רק כל יותר
אחרי לפני בין כך כמו מה מי איך למה היום אתמול מחר עוד כבר יש אין היה היתה היו יהיה
אחד אחת שני שתי שלושה ביום בשנת לאחר תוך ללא נגד בעקבות אל עד אך כדי בו בה בהם להם לו לה
הזה הזאת האלה אלה מול פי ידי אחר אחרת שלו שלה שלהם צפו וידאו תיעוד בלעדי עדכון חדשות כתבה
""".split())


def tokens(text):
    out = []
    for w in WORD_RE.findall(text or ""):
        w = w.strip("\"'").lower().replace("יי", "י").replace("וו", "ו")
        if len(w) < 2 or w in STOP:
            continue
        out.append(w)
        if len(w) >= 4 and w[0] in PREFIX:
            w2 = w[1:]
            if len(w2) >= 4 and w2[0] in PREFIX and w2[1:] not in STOP:
                out.append(w2[1:])
            if w2 not in STOP:
                out.append(w2)
    return out


def vectorize(items):
    docs = []
    for it in items:
        c = Counter()
        for t in tokens(it["title"]):
            c[t] += 2
        for t in tokens(it.get("summary", "")[:300]):
            c[t] += 1
        docs.append(c)
    df = Counter()
    for c in docs:
        df.update(c.keys())
    n = len(docs) or 1
    vecs = []
    for c in docs:
        v = {t: w * math.log(1 + n / df[t]) for t, w in c.items() if n < 50 or df[t] <= n * 0.25}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs.append({t: x / norm for t, x in v.items()})
    return vecs


def cos(a, b):
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(t, 0.0) for t, x in a.items())


def greedy_clusters(items, threshold=0.24):
    vecs = vectorize(items)
    clusters = []  # each: {"members": [idx], "centroid": dict}
    order = sorted(range(len(items)), key=lambda i: items[i].get("published") or "", reverse=True)
    for i in order:
        best, best_sim = None, threshold
        for c in clusters:
            s = cos(vecs[i], c["centroid"])
            if s > best_sim:
                best, best_sim = c, s
        if best is None:
            clusters.append({"members": [i], "centroid": dict(vecs[i])})
        else:
            best["members"].append(i)
            k = len(best["members"])
            cen = defaultdict(float)
            for t, x in best["centroid"].items():
                cen[t] += x * (k - 1) / k
            for t, x in vecs[i].items():
                cen[t] += x / k
            norm = math.sqrt(sum(x * x for x in cen.values())) or 1.0
            best["centroid"] = {t: x / norm for t, x in cen.items()}
    return [[items[i] for i in c["members"]] for c in clusters]


def describe(cluster):
    srcs = sources_by_id()
    ids = {a["source"] for a in cluster}
    leans = Counter(srcs[s]["lean"] for s in ids if s in srcs)
    return ids, leans


def score(cluster):
    ids, leans = describe(cluster)
    both_sides = 1 if (leans["left"] and leans["right"]) else 0
    return len(ids) + 2 * both_sides + 0.5 * len(leans)


VERIFY_PROMPT = """לפניך רשימת כותרות מכלי תקשורת ישראליים ובינלאומיים. רובן אמורות לדווח על אותו אירוע חדשותי.
זהה את האירוע המרכזי, וסמן אילו כותרות מדווחות בדיוק עליו: אותה פעולה, אותם גורמים, אותו מועד.
כותרת על אותו אדם או אותו נושא אבל על אירוע אחר (למשל עדות אחרת באותו משפט, או נאום אחר של אותו פוליטיקאי) לא שייכת.

{lines}

החזר JSON בלבד בפורמט:
{{"event": "תיאור קצר של האירוע בעברית", "members": [מספרי הכותרות ששייכות לאירוע],
 "newsworthy": מספר 0-10 עד כמה זה סיפור חשוב לקורא ישראלי. גבוה (7-10): פוליטיקה, ממשלה, כנסת, בחירות, ביטחון ומלחמה, מערכת המשפט, כלכלה לאומית, יחסים בינלאומיים, נושאים שבמחלוקת ציבורית. נמוך (0-4): פשע ורצח, מוות של אדם פרטי, תאונה, אירוע מקומי, מזג אוויר, תופעת טבע, ספורט, תרבות, עסקים, רכילות, צרכנות, מותו של אדם מפורסם שאינו פוליטי,
 "divisive": מספר 0-10 עד כמה סביר שהשמאל והימין יציגו את האירוע אחרת (תאונה או אסון טבע = נמוך, מחלוקת פוליטית = גבוה),
 "israeli": true אם זה אירוע פנים-ישראלי (פוליטיקה, ממשלה, משפט, חברה, ביטחון שוטף בישראל), false אם זה אירוע בעולם,
 "category": "ביטחון | פוליטיקה | משפט | כלכלה | עולם | חברה | בריאות | חינוך | פשע | סביבה | מדע",
 "security": true אם האירוע עוסק בביטחון, מלחמה, צבא, טרור, מדיניות חוץ, יחסים בין מדינות או קונפליקט בעולם שנוגע לישראל, או בהחלטה פוליטית שמשפיעה ישירות על הביטחון (למשל חוק הגיוס). false לפוליטיקה פנימית רגילה (קואליציה, מינויים, כנסת), משפט, כלכלה וחברה,
 "situation": מספר 0-10 עד כמה האירוע שייך לחדר מצב של ביטחון וגאופוליטיקה של ישראל והמזרח התיכון. 8-10: מלחמה, פעולה צבאית, טרור, איראן, חיזבאללה, חמאס, החות'ים, דיפלומטיה ולחץ בינלאומי על ישראל, החלטות ממשלה או קבינט בענייני ביטחון וחוץ, חוק הגיוס. 6-7: אירוע פוליטי לאומי גדול (הקמה או נפילה של ממשלה, בחירות, משבר קואליציוני, חוק מרכזי, מינוי ראשי מערכת הביטחון). 0-3: אירוע אישי של פוליטיקאי (ביקור, טקס, אזכרה, נאום כללי), התקפה מילולית או ציוץ של פוליטיקאי נגד פוליטיקאי אחר, סערה ברשתות, רכילות, התפטרות או כניסה של חבר כנסת, מינוי שר או מנכ"ל במשרד אזרחי (תחבורה, תרבות, חינוך וכו'), עתירה או משפט של אדם פרטי, עסקים של בני משפחה, פשע או ירי בחו"ל שאינו קשור לישראל, הפגנה או חסימת כביש שאינה על ביטחון,
 "arena": "הזירה העיקרית: איראן | לבנון | עזה | תימן | סוריה | יהודה ושומרון | ארה\"ב | רוסיה ואוקראינה | המפרץ | מצרים וירדן | ישראל | עולם"}}"""


OFF_AGENDA = {"פשע", "חברה", "בריאות", "חינוך", "סביבה", "מדע", "תרבות", "ספורט", "מזג אוויר", "תאונות"}


def verify(cluster):
    cluster = cluster[:14]
    srcs = sources_by_id()
    lines = "\n".join(
        f"[{i + 1}] ({srcs.get(a['source'], {}).get('name', a['source'])}) {a['title']}"
        for i, a in enumerate(cluster))
    res = generate_json(VERIFY_PROMPT.format(lines=lines), temperature=0.1)
    idx = {int(x) - 1 for x in res.get("members", []) if str(x).isdigit() and 0 < int(x) <= len(cluster)}
    kept = [a for i, a in enumerate(cluster) if i in idx]
    return kept, res


def _num(x, default):
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return default


SAME_PROMPT = """כותרת של סיפור חדשותי: {story}

כותרות מכלי תקשורת:
{lines}

אילו מהכותרות מדווחות בדיוק על אותו אירוע (אותה פעולה, אותם גורמים, אותו מועד)?
כותרת על אותו נושא או אותו אדם אבל על אירוע אחר, שלב אחר או התפתחות אחרת לא שייכת.
החזר JSON בלבד: {{"members": [מספרי הכותרות השייכות]}}"""


def same_event(story_title, titles):
    """Local model: which of titles report the same event as story_title. Returns set of indexes."""
    if not titles:
        return set()
    lines = "\n".join(f"[{i + 1}] {t}" for i, t in enumerate(titles))
    try:
        res = generate_json(SAME_PROMPT.format(story=story_title, lines=lines), temperature=0.1)
    except Exception as e:  # noqa: BLE001
        log("cluster: same-event check failed:", e)
        return set()
    return {int(x) - 1 for x in res.get("members", []) if str(x).isdigit() and 0 < int(x) <= len(titles)}


def dedupe(chosen, threshold=0.3):
    """Keep only the best-ranked cluster for each event (e.g. three Netanyahu-Eisenkot angles)."""
    docs = [{"title": c.get("event", "") + " " + " ".join(a["title"] for a in c["articles"])} for c in chosen]
    vecs = vectorize(docs)
    kept, kept_vecs = [], []
    for c, v in zip(chosen, vecs):
        dup = next((k for k, kv in zip(kept, kept_vecs) if cos(v, kv) > threshold), None)
        if dup is None:
            # weaker match: let the model decide (e.g. "Eisenkot told Herzog" vs "Eisenkot formed a government")
            maybe = [k for k, kv in zip(kept, kept_vecs) if cos(v, kv) > 0.15]
            if maybe:
                hit = same_event(c.get("event", "") or c["articles"][0]["title"], [k.get("event", "") or k["articles"][0]["title"] for k in maybe])
                dup = maybe[min(hit)] if hit else None
        if dup is not None:
            log(f"cluster: merge duplicate '{c.get('event', '')[:50]}' into '{dup.get('event', '')[:50]}'")
            have = {a["source"] for a in dup["articles"]}
            dup["articles"] += [a for a in c["articles"] if a["source"] not in have]
            continue
        kept.append(c)
        kept_vecs.append(v)
    return kept


def _story_title(text):
    """skip_titles entries are 'story title | outlet headlines...': the model compares against the story title."""
    return text.split(" | ", 1)[0][:200]


def pick_stories(items, n, min_sources, skip_titles=(), updates=None):
    """skip_titles: titles of stories already published. Clusters that match one are not new
    stories; if updates is a list, (index into skip_titles, articles) is appended to it so the
    existing story can pick up outlets that reported it later."""
    """Return up to n verified clusters, each a dict with articles + metadata."""
    clusters = greedy_clusters(items)
    cands = [c for c in clusters if len(describe(c)[0]) >= min_sources]
    cands.sort(key=score, reverse=True)
    log(f"cluster: {len(clusters)} groups, {len(cands)} with {min_sources}+ outlets")
    skip_vecs = vectorize([{"title": t} for t in skip_titles]) if skip_titles else []
    chosen = []
    for c in cands[: n * 2 + 10]:
        if skip_vecs:
            cv = vectorize([{"title": " ".join(a["title"] for a in c)}] + [{"title": t} for t in skip_titles])
            sims = [cos(cv[0], v) for v in cv[1:]]
            best = max(range(len(sims)), key=sims.__getitem__)
            covered = sims[best] > 0.55
            if not covered:
                # weaker match: ask the model whether it is the same event as one of the closest stories
                near = sorted((i for i in range(len(sims)) if sims[i] > 0.15), key=sims.__getitem__, reverse=True)[:4]
                if near:
                    hit = same_event(" / ".join(a["title"] for a in c[:3]), [_story_title(skip_titles[i]) for i in near])
                    if hit:
                        best, covered = near[min(hit)], True
            if covered:
                log("cluster: already covered:", c[0]["title"][:60])
                if updates is not None:
                    updates.append((best, c))
                continue
        try:
            kept, meta = verify(c)
        except Exception as e:  # noqa: BLE001
            log("cluster: verify failed, keeping heuristic group:", e)
            kept, meta = c, {"newsworthy": 6, "divisive": 3}
        # one article per outlet: keep the longest summary
        per_src = {}
        for a in kept:
            if a["source"] not in per_src or len(a.get("summary", "")) > len(per_src[a["source"]].get("summary", "")):
                per_src[a["source"]] = a
        kept = list(per_src.values())
        if str(meta.get("israeli", "")).lower() in ("true", "1"):
            # domestic Israeli story: Israeli outlets lead, at most one foreign outlet
            srcs = sources_by_id()
            heb = [a for a in kept if srcs.get(a["source"], {}).get("lang", "he") == "he"]
            foreign = [a for a in kept if a not in heb]
            if len(heb) < 2:
                log("cluster: skip (Israeli story without enough Israeli outlets):", meta.get("event", "")[:60])
                continue
            kept = heb + foreign[:1]
        if len(kept) < min_sources:
            continue
        nw, dv = _num(meta.get("newsworthy"), 5), _num(meta.get("divisive"), 3)
        if nw < 6:
            log("cluster: skip (not important enough):", meta.get("event", "")[:60])
            continue
        # pozitsia is about how the sides frame the public agenda: crime, accidents, weather,
        # culture and local items are reported the same way by everyone, so they are left out
        cat = str(meta.get("category", "")).strip()
        # situation-room focus: security, war, foreign policy and conflicts, plus Israeli politics
        is_sec = str(meta.get("security", "")).lower() in ("true", "1")
        if settings().get("security_only", True) and not is_sec and cat != "פוליטיקה":
            log(f"cluster: skip (not security, foreign policy or politics):", meta.get("event", "")[:60])
            continue
        sit = _num(meta.get("situation"), 6)
        # security stories need 6+, plain politics needs 7+ (only major national events)
        need = settings().get("min_situation", 6) + (0 if is_sec else 1)
        if settings().get("security_only", True) and sit < need:
            log(f"cluster: skip (not situation-room, situation {sit}):", meta.get("event", "")[:60])
            continue
        if dv < 5 or (cat in OFF_AGENDA and dv < 7):
            log(f"cluster: skip (not a public-agenda story, {cat}, divisive {dv}):", meta.get("event", "")[:60])
            continue
        if not str(meta.get("event", "")).strip() and meta is not None and "members" in meta:
            log("cluster: skip (model found no single event)")
            continue
        if skip_vecs and str(meta.get("event", "")).strip():
            # second check, now that the model has named the event: is it a story we already have?
            ev = str(meta["event"]).strip()
            cv = vectorize([{"title": ev + " " + " ".join(a["title"] for a in kept)}] + [{"title": t} for t in skip_titles])
            sims = [cos(cv[0], v) for v in cv[1:]]
            near = sorted((i for i in range(len(sims)) if sims[i] > 0.15), key=sims.__getitem__, reverse=True)[:4]
            hit = same_event(ev, [_story_title(skip_titles[i]) for i in near]) if near else set()
            if hit:
                log("cluster: already covered (by event):", ev[:60])
                if updates is not None:
                    updates.append((near[min(hit)], kept))
                continue
        chosen.append({"articles": kept, "event": meta.get("event", ""),
                       "category": meta.get("category", ""), "arena": str(meta.get("arena", "")).strip(), "newsworthy": nw, "divisive": dv, "situation": sit,
                       "rank": 2 * nw + dv + min(len(kept), 6)})
    # most important and most contested first; drop near-duplicates of the same event, then cut to n
    chosen.sort(key=lambda c: c["rank"], reverse=True)
    chosen = dedupe(chosen)[:n]
    for c in chosen:
        log(f"cluster: picked '{c['event'][:60]}' (news {c['newsworthy']}, divisive {c['divisive']}, {len(c['articles'])} outlets)")
    return chosen
