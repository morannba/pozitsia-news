"""Fix name spellings that the translation model gets wrong, and quotes the sources don't support.

Hebrew outlets write "איזנקוט"; gemma, translating "Eisenkot", often writes "אייזנקוט".
Add more wrong -> right pairs to config/names.json ({"wrong": "right"}); they are applied on
top of the built-in list to translated headlines and to every text field of a new story.
"""
import json
import re

from .common import ROOT, log

BUILTIN = {
    "אייזנקוט": "איזנקוט",
    "אייזנקאוט": "איזנקוט",
    "איזנקאוט": "איזנקוט",
    "אייזנקופט": "איזנקוט",
}
TEXT_KEYS = ("title", "summary_center", "summary_left", "summary_center_frame", "summary_right", "common", "dispute")


def _pairs():
    pairs = dict(BUILTIN)
    p = ROOT / "config" / "names.json"
    if p.exists():
        try:
            pairs.update(json.loads(p.read_text(encoding="utf-8")))
        except ValueError as e:
            log("names: bad config/names.json:", e)
    return pairs


# abbreviations the model writes without gershayim ("שבכ" for שב"כ); prefixes ה/ו/ב/ל/מ/ש/כ allowed
ABBR = {"שבכ": 'שב"כ', "שבשכ": 'שב"כ', "יור": 'יו"ר', "בגץ": 'בג"ץ', "צהל": 'צה"ל', "רהמ": 'רה"מ',
        "חכ": 'ח"כ', "איוש": 'איו"ש', "תאל": 'תא"ל', "אלוף-משנה": "אלוף משנה", "רמטכל": 'רמטכ"ל',
        "שבס": 'ש"ס', "ארהב": 'ארה"ב', "בגצ": 'בג"ץ', "יועמש": 'יועמ"ש', "יועמשית": 'יועמ"שית', "מפכל": 'מפכ"ל', "כטבמ": 'כטב"מ', "עי": 'ע"י', "פקעג": 'פקע"ג', "סבאא": 'סבא"א', "קמ": 'ק"מ', "קמש": 'קמ"ש'}
_ABBR_RE = re.compile(r"(?<![\u05D0-\u05EA\"״'])([הובלמשכ]{0,2})(" + "|".join(sorted(map(re.escape, ABBR), key=len, reverse=True))
                      + r")(?![\u05D0-\u05EA\"״'])")


def fix_abbr(s):
    return _ABBR_RE.sub(lambda m: m.group(1) + ABBR[m.group(2)], s) if s else s


def fix_names(s):
    if not s:
        return s
    for wrong, right in _pairs().items():
        s = s.replace(wrong, right)
    return s


def fix_story_names(story):
    """In place: generated fields, translated source titles and entities."""
    for k in TEXT_KEYS:
        if isinstance(story.get(k), str):
            story[k] = fix_abbr(fix_names(story[k]))
    story["entities"] = [fix_names(e) for e in story.get("entities") or []]
    for s in story.get("sources") or []:
        if s.get("lang") == "en":
            s["title"] = fix_names(s.get("title", ""))
    return story


QUOTE = re.compile(r'["“”״]([^"“”״]{6,200})["“”״]')
_NORM = re.compile(r"[^\w\u0590-\u05FF ]+")


def _norm(s):
    return " ".join(_NORM.sub(" ", str(s or "").replace("׳", "'")).split())


def unsupported_quotes(story, texts):
    """Quoted spans in the story text that appear in none of the given source texts."""
    hay = " | ".join(_norm(t) for t in texts)
    bad = []
    for k in TEXT_KEYS:
        for m in QUOTE.finditer(str(story.get(k) or "")):
            q = _norm(m.group(1))
            if len(q.split()) >= 3 and q not in hay:
                bad.append((k, m.group(0)))
    return bad


def drop_unsupported_quotes(story, texts):
    """Remove the quotation marks from quotes no source contains, so a paraphrase is never shown as a quote."""
    for k, q in unsupported_quotes(story, texts):
        story[k] = story[k].replace(q, q[1:-1])
        log(f"names: unquoted unsupported quote in {k}: {q}")
    return story
