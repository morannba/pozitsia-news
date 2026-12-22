"""Place each story on the events map: a named place found in its text, or the centre of its arena.

Standard library only. Used by build.py for /map/.
"""
import re

# (key, Hebrew names to look for, label, lat, lon, arena slug, strict)
# strict=True: the name is also an ordinary Hebrew word or a common name, so it only counts
# when the story is already about that arena.
PLACES = [
    # Iran
    ("tehran", ["טהרן"], "טהרן", 35.69, 51.39, "iran", False),
    ("isfahan", ["איספהאן", "אספהאן", "עספהאן"], "איספהאן", 32.65, 51.67, "iran", False),
    ("natanz", ["נתנז"], "נתנז", 33.72, 51.73, "iran", False),
    ("fordo", ["פורדו"], "פורדו", 34.88, 50.99, "iran", False),
    ("bushehr", ["בושהר"], "בושהר", 28.97, 50.84, "iran", False),
    ("shiraz", ["שיראז"], "שיראז", 29.59, 52.58, "iran", False),
    ("tabriz", ["תבריז"], "תבריז", 38.08, 46.29, "iran", False),
    ("hormuz", ["מצר הורמוז", "מיצר הורמוז", "הורמוז"], "מצר הורמוז", 26.57, 56.25, "iran", False),
    ("bandar-abbas", ["בנדר עבאס"], "בנדר עבאס", 27.18, 56.27, "iran", False),
    # Lebanon
    ("dahieh", ["דאחייה", "הדאחייה", "דאחיה"], "הדאחייה", 33.85, 35.51, "lebanon", False),
    ("beirut", ["ביירות"], "ביירות", 33.89, 35.50, "lebanon", False),
    ("tyre", ["צור"], "צור", 33.27, 35.20, "lebanon", True),
    ("sidon", ["צידון"], "צידון", 33.56, 35.37, "lebanon", False),
    ("nabatieh", ["נבטייה", "נבטיה"], "נבטייה", 33.38, 35.48, "lebanon", False),
    ("baalbek", ["בעלבכ", "בעל בכ", "בקעת הלבנון"], "בעלבכ", 34.00, 36.21, "lebanon", False),
    ("litani", ["הליטני", "ליטני"], "הליטני", 33.33, 35.30, "lebanon", False),
    ("south-lebanon", ["דרום לבנון"], "דרום לבנון", 33.22, 35.40, "lebanon", False),
    # Gaza
    ("rafah", ["רפיח"], "רפיח", 31.28, 34.25, "gaza", False),
    ("khan-yunis", ["חאן יונס", "ח'אן יונס"], "חאן יונס", 31.34, 34.30, "gaza", False),
    ("deir-al-balah", ["דיר אל-בלח", "דיר אל בלח"], "דיר אל-בלח", 31.42, 34.35, "gaza", False),
    ("nuseirat", ["נוסייראת", "נוסיראת"], "נוסייראת", 31.45, 34.39, "gaza", False),
    ("jabalia", ["ג'באליה", "ג'בליה"], "ג'באליה", 31.53, 34.48, "gaza", False),
    ("beit-lahia", ["בית להיא", "בית לאהיא"], "בית להיא", 31.55, 34.50, "gaza", False),
    ("netzarim", ["מסדרון נצרים", "ציר נצרים"], "מסדרון נצרים", 31.46, 34.40, "gaza", False),
    ("kerem-shalom", ["כרם שלום"], "כרם שלום", 31.22, 34.28, "gaza", False),
    ("gaza-city", ["העיר עזה", "עזה העיר"], "העיר עזה", 31.51, 34.45, "gaza", False),
    # Judea and Samaria
    ("jenin", ["ג'נין"], "ג'נין", 32.46, 35.30, "judea-samaria", False),
    ("nablus", ["שכם"], "שכם", 32.22, 35.26, "judea-samaria", True),
    ("ramallah", ["רמאללה", "רמאלה"], "רמאללה", 31.90, 35.20, "judea-samaria", False),
    ("hebron", ["חברון"], "חברון", 31.53, 35.10, "judea-samaria", False),
    ("tulkarm", ["טול כרם", "טולכרם", "טול-כרם"], "טול כרם", 32.31, 35.03, "judea-samaria", False),
    ("qalqilya", ["קלקיליה"], "קלקיליה", 32.19, 34.97, "judea-samaria", False),
    ("bethlehem", ["בית לחם"], "בית לחם", 31.70, 35.20, "judea-samaria", False),
    ("jericho", ["יריחו"], "יריחו", 31.86, 35.46, "judea-samaria", False),
    ("ariel", ["אריאל"], "אריאל", 32.10, 35.17, "judea-samaria", True),
    ("binyamin", ["חטיבת בנימין", "גוש בנימין"], "בנימין", 31.95, 35.25, "judea-samaria", False),
    ("gush-etzion", ["גוש עציון"], "גוש עציון", 31.65, 35.12, "judea-samaria", False),
    ("maale-adumim", ["מעלה אדומים"], "מעלה אדומים", 31.78, 35.30, "judea-samaria", False),
    ("jordan-valley", ["בקעת הירדן"], "בקעת הירדן", 32.10, 35.50, "judea-samaria", False),
    # Israel
    ("gaza-envelope", ["עוטף עזה"], "עוטף עזה", 31.42, 34.52, "gaza", False),
    ("nir-oz", ["ניר עוז"], "ניר עוז", 31.31, 34.40, "gaza", False),
    ("sderot", ["שדרות"], "שדרות", 31.52, 34.60, "", False),
    ("ashkelon", ["אשקלון"], "אשקלון", 31.67, 34.57, "", False),
    ("ashdod", ["אשדוד"], "אשדוד", 31.80, 34.65, "", False),
    ("beersheba", ["באר שבע"], "באר שבע", 31.25, 34.79, "", False),
    ("dimona", ["דימונה"], "דימונה", 31.07, 35.03, "", False),
    ("eilat", ["אילת"], "אילת", 29.56, 34.95, "", False),
    ("kiryat-shmona", ["קריית שמונה", "קרית שמונה"], "קריית שמונה", 33.21, 35.57, "", False),
    ("metula", ["מטולה"], "מטולה", 33.28, 35.58, "", False),
    ("nahariya", ["נהריה"], "נהריה", 33.01, 35.10, "", False),
    ("haifa", ["חיפה"], "חיפה", 32.79, 34.99, "", False),
    ("golan", ["רמת הגולן", "הגולן"], "רמת הגולן", 33.00, 35.75, "", False),
    ("hermon", ["החרמון"], "החרמון", 33.42, 35.86, "", False),
    ("tel-aviv", ["תל אביב", "תל-אביב"], "תל אביב", 32.08, 34.78, "", False),
    ("ben-gurion", ["נתב\"ג", "נמל התעופה בן גוריון"], "נתב\"ג", 32.00, 34.88, "", False),
    ("jerusalem", ["ירושלים"], "ירושלים", 31.77, 35.21, "", False),
    ("netanya", ["נתניה"], "נתניה", 32.33, 34.86, "", False),
    ("hadera", ["חדרה"], "חדרה", 32.44, 34.92, "", False),
    ("herzliya", ["הרצליה"], "הרצליה", 32.16, 34.84, "", False),
    ("petah-tikva", ["פתח תקווה", "פתח תקוה"], "פתח תקווה", 32.09, 34.89, "", False),
    ("ramat-gan", ["רמת גן"], "רמת גן", 32.07, 34.82, "", False),
    ("bnei-brak", ["בני ברק"], "בני ברק", 32.08, 34.83, "", False),
    ("holon", ["חולון", "בת ים"], "חולון ובת ים", 32.01, 34.77, "", False),
    ("rishon", ["ראשון לציון"], "ראשון לציון", 31.97, 34.79, "", False),
    ("lod-ramla", ["לוד", "רמלה"], "לוד ורמלה", 31.94, 34.88, "", False),
    ("modiin", ["מודיעין"], "מודיעין", 31.90, 35.01, "", False),
    ("umm-al-fahm", ["אום אל-פחם", "אום אל פחם"], "אום אל-פחם", 32.52, 35.15, "", False),
    ("nazareth", ["נצרת"], "נצרת", 32.70, 35.30, "", False),
    ("acre", ["עכו"], "עכו", 32.93, 35.08, "", False),
    ("tiberias", ["טבריה"], "טבריה", 32.79, 35.53, "", False),
    ("safed", ["צפת"], "צפת", 32.97, 35.50, "", False),
    ("kiryat-gat", ["קריית גת", "קרית גת"], "קריית גת", 31.61, 34.76, "", False),
    ("ofakim-netivot", ["אופקים", "נתיבות"], "אופקים ונתיבות", 31.36, 34.55, "", False),
    ("rahat", ["רהט"], "רהט", 31.39, 34.75, "", False),
    # Syria
    ("damascus", ["דמשק"], "דמשק", 33.51, 36.29, "syria", False),
    ("aleppo", ["חלב"], "חלב", 36.20, 37.13, "syria", True),
    ("homs", ["חומס"], "חומס", 34.73, 36.71, "syria", False),
    ("latakia", ["לטקיה", "לאד'קיה"], "לטקיה", 35.52, 35.78, "syria", False),
    ("daraa", ["דרעא"], "דרעא", 32.62, 36.10, "syria", False),
    ("quneitra", ["קוניטרה"], "קוניטרה", 33.13, 35.82, "syria", False),
    ("sweida", ["סווידא", "א-סווידא"], "א-סווידא", 32.71, 36.57, "syria", False),
    ("tartus", ["טרטוס"], "טרטוס", 34.89, 35.89, "syria", False),
    # Yemen and the Red Sea
    ("sanaa", ["צנעא"], "צנעא", 15.37, 44.19, "yemen", False),
    ("hodeidah", ["חודיידה", "חודידה", "אל-חודיידה"], "חודיידה", 14.80, 42.95, "yemen", False),
    ("aden", ["עדן"], "עדן", 12.79, 45.03, "yemen", True),
    ("bab-el-mandeb", ["באב אל-מנדב", "באב אל מנדב"], "באב אל-מנדב", 12.60, 43.40, "yemen", False),
    ("red-sea", ["הים האדום"], "הים האדום", 20.00, 38.80, "yemen", False),
    # Gulf, Egypt, Jordan, Iraq, Turkey
    ("doha", ["דוחא", "קטאר", "קטר"], "קטאר", 25.29, 51.53, "", False),
    ("uae", ["איחוד האמירויות", "האמירויות", "אבו דאבי", "דובאי"], "איחוד האמירויות", 24.45, 54.38, "", False),
    ("riyadh", ["ריאד", "סעודיה", "ערב הסעודית"], "ערב הסעודית", 24.71, 46.68, "", False),
    ("bahrain", ["בחריין"], "בחריין", 26.07, 50.55, "", False),
    ("kuwait", ["כווית"], "כווית", 29.37, 47.98, "", False),
    ("baghdad", ["בגדאד", "עיראק"], "עיראק", 33.31, 44.36, "", False),
    ("cairo", ["קהיר", "מצרים"], "מצרים", 30.04, 31.24, "", False),
    ("sinai", ["סיני"], "סיני", 29.50, 33.80, "", False),
    ("amman", ["עמאן", "ממלכת ירדן"], "ירדן", 31.95, 35.93, "", False),
    ("ankara", ["אנקרה", "טורקיה", "ארדואן"], "טורקיה", 39.93, 32.86, "", False),
    ("cyprus", ["קפריסין"], "קפריסין", 35.13, 33.43, "", False),
    # Russia and Ukraine
    ("kyiv", ["קייב", "קייג'"], "קייב", 50.45, 30.52, "russia-ukraine", False),
    ("kharkiv", ["חרקוב", "חארקיב"], "חרקוב", 49.99, 36.23, "russia-ukraine", False),
    ("odesa", ["אודסה"], "אודסה", 46.48, 30.72, "russia-ukraine", False),
    ("donbas", ["דונבאס", "דונייצק", "דונצק"], "דונבאס", 48.00, 37.80, "russia-ukraine", False),
    ("crimea", ["קרים", "חצי האי קרים"], "קרים", 45.00, 34.10, "russia-ukraine", True),
    ("zaporizhzhia", ["זפוריז'יה", "זפורוז'יה"], "זפוריז'יה", 47.84, 35.14, "russia-ukraine", False),
    ("moscow", ["מוסקבה"], "מוסקבה", 55.75, 37.62, "russia-ukraine", False),
]

# Where a story goes when it names no place: the middle of its arena.
ARENA_CENTRE = {
    "iran": ("iran", "איראן", 32.40, 53.70),
    "lebanon": ("lebanon", "לבנון", 33.70, 35.85),
    "gaza": ("gaza", "רצועת עזה", 31.43, 34.39),
    "yemen": ("yemen", "תימן", 15.50, 46.50),
    "syria": ("syria", "סוריה", 34.80, 38.90),
    "judea-samaria": ("judea-samaria", "יהודה ושומרון", 32.00, 35.25),
    "russia-ukraine": ("ukraine", "אוקראינה", 49.00, 32.00),
}
# Arena names the model writes that have no arena page but still have a place on the map
EXTRA_ARENA_CENTRE = {
    "המפרץ": ("gulf", "המפרץ", 26.00, 51.80),
    "מצרים וירדן": ("cairo", "מצרים", 30.04, 31.24),
}

_PREFIX = "[ובלמהשכ]{0,3}"


def _pattern(names):
    alts = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(rf"(?<![א-ת]){_PREFIX}(?:{alts})(?![א-ת])")


_COMPILED = [(p, _pattern(p[1])) for p in PLACES]


def _first(text, story_arenas, strict_ok):
    best = None
    for p, rx in _COMPILED:
        key, _, label, lat, lon, arena, strict = p
        if strict and arena not in story_arenas:
            continue
        if not strict_ok(p):
            continue
        m = rx.search(text)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), (key, label, lat, lon))
    return best[1] if best else None


def locate(story, story_arenas):
    """(place key, Hebrew label, lat, lon), or None when the story has no place on the map
    (Israeli domestic politics, or the US only)."""
    title = " ".join([story.get("title", ""), story.get("tag", "")])
    hit = _first(title, story_arenas, lambda p: True)
    if hit:
        return hit
    body = " ".join([story.get("summary_center", ""), story.get("common", "")])
    # in the summary, only trust places of the story's own arena (a Lebanon story may mention Jerusalem)
    hit = _first(body, story_arenas, lambda p: (p[5] in story_arenas) if story_arenas else True)
    if hit:
        return hit
    for a in story_arenas:
        if a in ARENA_CENTRE:
            return ARENA_CENTRE[a]
    if story.get("arena") == "מצרים וירדן" and re.search(r"(?<![א-ת])ירדן(?![א-ת])", title + " " + body):
        return ("amman", "ירדן", 31.95, 35.93)
    if story.get("arena") in EXTRA_ARENA_CENTRE:
        return EXTRA_ARENA_CENTRE[story["arena"]]
    return None
