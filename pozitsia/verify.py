"""Check a finished story against its source texts before it is published.

Cheap checks without a model (spelling of names, numbers, places, quotes), then one narrow
question to the local model per sentence of the headline and summary. Clear spelling slips
are fixed in place; everything else is recorded in story["verify"] and in
data/review_queue.json, which a daily Claude review reads.
"""
import datetime as dt
import json
import re

from .common import ROOT, log
from .llm import generate_json
from .names import unsupported_quotes

QUEUE = ROOT / "data" / "review_queue.json"
DONE = ROOT / "data" / "review_done.json"  # ids the daily review already handled (written only by the review)
HEB_WORD = re.compile(r"[\u05D0-\u05EA][\u05D0-\u05EA'\"״׳-]{3,}")
NUM = re.compile(r"\d[\d,.]*")
CHECK_FIELDS = ("title", "summary_center", "common")
PREFIX = "ובהלמשכ"
# places the model mixes up; Hebrew name -> English spellings that also count as support
PLACES = {
    "עזה": ["gaza"], "ג'דה": ["jeddah", "jedda"], "ג'באליה": ["jabaliya", "jabalia"], "רפיח": ["rafah"],
    "חאן יונס": ["khan younis", "khan yunis"], "לבנון": ["lebanon"], "ביירות": ["beirut"], "סוריה": ["syria"],
    "דמשק": ["damascus"], "איראן": ["iran"], "טהרן": ["tehran"], "תימן": ["yemen"], "צנעא": ["sanaa"],
    "ריאד": ["riyadh"], "קטאר": ["qatar"], "דוחה": ["doha"], "קהיר": ["cairo"], "עמאן": ["amman"],
    "ג'נין": ["jenin"], "שכם": ["nablus"], "חברון": ["hebron"], "רמאללה": ["ramallah"], "טול כרם": ["tulkarm"],
    "עיראק": ["iraq"], "בגדאד": ["baghdad"], "אוקראינה": ["ukraine"], "מוסקבה": ["moscow"], "קייב": ["kyiv", "kiev"],
}


def _bare(w):
    w = w.strip("'\"״׳-")
    return w[1:] if len(w) > 4 and w[0] in PREFIX else w


def _squash(w):
    return w.replace("יי", "י").replace("וו", "ו")


def _texts(articles):
    he = " ".join(str(a.get(k) or "") for a in articles for k in ("title", "summary", "text"))
    en = " ".join(str(a.get(k) or "") for a in articles for k in ("title_orig", "summary_orig", "text")).lower()
    return he, en


def cheap_checks(story, articles):
    """Return flags; fixes name spellings that only differ by doubled yod/vav from every source."""
    he, en = _texts(articles)
    # Hebrew outlets set the spelling; translated headlines are where the slips come from
    he_native = " ".join(str(a.get(k) or "") for a in articles if a.get("lang", "he") != "en"
                         for k in ("title", "summary", "text"))
    src_words = {_bare(w) for w in HEB_WORD.findall(he_native or he)}
    by_squash = {}
    for w in src_words:
        by_squash.setdefault(_squash(w), set()).add(w)
    flags = []
    for k in CHECK_FIELDS:
        text = str(story.get(k) or "")
        for w in set(HEB_WORD.findall(text)):
            b = _bare(w)
            if b in src_words:
                continue
            alts = by_squash.get(_squash(b), set()) - {b}
            if len(alts) == 1:
                right = next(iter(alts))
                story[k] = re.sub(re.escape(b), right, story[k])
                flags.append({"field": k, "kind": "spelling", "fixed": True, "text": f"{b} -> {right}"})
        for n in set(NUM.findall(text)):
            n = n.rstrip(".,")
            if len(n) >= 2 and n not in he and n not in en and n.replace(",", "") not in (he + en).replace(",", ""):
                flags.append({"field": k, "kind": "number", "fixed": False, "text": n})
        for place, eng in PLACES.items():
            if re.search(rf"(^|[\s{PREFIX}]){re.escape(place)}", text) and place not in he_native and not any(e in en for e in eng):
                flags.append({"field": k, "kind": "place", "fixed": False, "text": place})
    for k, q in unsupported_quotes(story, [he, en]):
        flags.append({"field": k, "kind": "quote", "fixed": False, "text": q})
    return flags


ASK = """לפניך קטעים מכתבות, ואחריהם משפטים ממומרים שנכתבו עליהן.

כתבות:
{articles}

משפטים:
{sentences}

עבור כל משפט בדוק רק דבר אחד: האם כל פרט בו (מי, מה, ממה עשוי, איפה, כמה, תפקיד, ציטוט) כתוב בכתבות.
verdict: "ok" אם הכול כתוב בכתבות; "wrong" אם פרט כלשהו סותר את הכתבות; "missing" אם פרט כלשהו לא מופיע בכתבות.
בנוסף, על משפט 1 (הכותרת) בדוק: האם קורא שלא ראה את הכתבות יבין בוודאות מי עשה מה למי, ולמי שייך כל "שלו/בנו/אשתו"? אם אפשר להבין אותה בשתי דרכים, ambiguous=true.
החזר JSON בלבד: {{"items": [{{"n": מספר, "verdict": "ok|wrong|missing", "detail": "איזה פרט ומה כתוב בכתבות"}}], "title_ambiguous": true/false, "title_reading": "איך עוד אפשר להבין את הכותרת"}}"""


def _sentences(story):
    out = [("title", story.get("title", ""))]
    for s in re.split(r"(?<=[.!?])\s+", str(story.get("summary_center") or "")):
        if len(s) > 15:
            out.append(("summary_center", s))
    return out


def model_check(story, articles):
    parts = []
    for i, a in enumerate(articles, 1):
        body = a.get("text") or a.get("summary") or ""
        parts.append(f"[{i}] {a.get('title', '')}\n{a.get('title_orig', '')}\n{body[:900]}")
    sents = _sentences(story)
    lines = "\n".join(f"[{i + 1}] {s}" for i, (_, s) in enumerate(sents))
    try:
        res = generate_json(ASK.format(articles="\n\n".join(parts), sentences=lines), temperature=0.0, retries=1)
    except Exception as e:  # noqa: BLE001
        log("verify: model check failed:", e)
        return [{"field": "-", "kind": "model", "fixed": False, "text": "model check failed"}]
    flags = []
    for x in res.get("items", []) or []:
        try:
            field, sent = sents[int(x.get("n")) - 1]
        except (TypeError, ValueError, IndexError):
            continue
        v = str(x.get("verdict", "")).strip().lower()
        if v in ("wrong", "missing"):
            flags.append({"field": field, "kind": v, "fixed": False, "text": sent, "detail": str(x.get("detail", ""))[:300]})
    if res.get("title_ambiguous") in (True, "true"):
        flags.append({"field": "title", "kind": "ambiguous", "fixed": False, "text": story.get("title", ""),
                      "detail": str(res.get("title_reading", ""))[:300]})
    return flags


def verify(story, articles, use_model=True):
    flags = cheap_checks(story, articles)
    if use_model:
        flags += model_check(story, articles)
    story["verify"] = {"at": dt.datetime.now().isoformat(timespec="minutes"),
                       "flags": flags, "open": sum(1 for f in flags if not f["fixed"])}
    if story["verify"]["open"]:
        log(f"verify: {story['id']}: {story['verify']['open']} open flags")
    return story


def queue(story):
    """Add a flagged published story to data/review_queue.json for the daily Claude review."""
    v = story.get("verify") or {}
    if not v.get("open"):
        return
    try:
        q = json.loads(QUEUE.read_text(encoding="utf-8")) if QUEUE.exists() else []
    except ValueError:
        q = []
    try:
        done = set(json.loads(DONE.read_text(encoding="utf-8"))) if DONE.exists() else set()
    except ValueError:
        done = set()
    q = [x for x in q if x.get("id") != story["id"] and x.get("id") not in done]
    if story["id"] in done:
        QUEUE.write_text(json.dumps(q, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return
    q.append({"id": story["id"], "title": story.get("title", ""), "at": v.get("at"),
              "flags": [f for f in v.get("flags", []) if not f["fixed"]]})
    QUEUE.write_text(json.dumps(q, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ---- one-off test of the model check on known bad cases (writes data/verify_selftest.json) ----
_ARTS = [
    {"title": "עץ זית עשוי משברי רקטות ואבן מג'באליה: המתנה של איזנקוט לטראמפ", "lang": "he",
     "text": "ראש הממשלה גדי איזנקוט יעניק לנשיא טראמפ פסל של עץ זית העשוי משברי רקטות ששיגר חמאס, המוצב על אבן מג'באליה, שם נפל בנו גל."},
    {"title": "\"בני גל ולוחמי צה\"ל יצאו למשימה, אתה השלמת אותה\": המתנה של רה\"מ איזנקוט לטראמפ", "lang": "he",
     "text": "בהקדשה כתב איזנקוט: \"בני גל ולוחמי צה\"ל יצאו למשימה, אתה השלמת אותה\"."},
    {"title": "פסל לזכר בנו שנפל בעזה יימסר מטעם איזנקוט לטראמפ", "lang": "en",
     "title_orig": "Eisenkot to give Trump sculpture honoring son slain in Gaza", "text": ""},
]
_CASES = [
    ("bad material", {"title": "איזנקוט יעניק לטראמפ פסל לזכר בנו גל, שנפל בעזה",
                      "summary_center": "איזנקוט יעניק לטראמפ פסל העשוי מאבן מג'באליה ועץ זית."}, "wrong/missing"),
    ("paraphrase as quote", {"title": "איזנקוט יעניק לטראמפ פסל לזכר בנו גל, שנפל בעזה",
                             "summary_center": "בהקדשה נאמר: \"משימתו של גל הושלמה\"."}, "wrong/missing"),
    ("ambiguous title", {"title": "איזנקוט יעניק פסל לטראמפ לזכר בנו שנפל ברצועת עזה",
                         "summary_center": "איזנקוט יעניק לטראמפ פסל של עץ זית העשוי משברי רקטות."}, "ambiguous"),
    ("correct control", {"title": "איזנקוט יעניק לטראמפ פסל לזכר בנו גל, שנפל בעזה",
                         "summary_center": "איזנקוט יעניק לטראמפ פסל של עץ זית העשוי משברי רקטות, המוצב על אבן מג'באליה."}, "none"),
]


def selftest():
    out = []
    for name, s, expect in _CASES:
        s = dict(s, id="selftest", common="")
        flags = model_check(s, _ARTS)
        kinds = sorted({f["kind"] for f in flags})
        if expect == "none":
            passed = not kinds
        elif expect == "ambiguous":
            passed = "ambiguous" in kinds
        else:
            passed = bool({"wrong", "missing"} & set(kinds))
        out.append({"case": name, "expect": expect, "got": kinds, "passed": passed, "flags": flags})
        log(f"verify selftest: {name}: {'PASS' if passed else 'FAIL'} {kinds}")
    (ROOT / "data" / "verify_selftest.json").write_text(json.dumps(
        {"at": dt.datetime.now().isoformat(timespec="minutes"), "results": out}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")


if __name__ == "__main__":
    import sys
    if "--selftest" in sys.argv:
        selftest()
