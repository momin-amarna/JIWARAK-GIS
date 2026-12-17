"""Queryable OSM service memberships shared by analysis, discovery and display."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Service:
    label: str
    tags: tuple[tuple[str, tuple[str, ...]], ...]
    prefixes: tuple[str, ...] = ()


# Ordered by the subtype shown when a feature appears in the bounded map sample.
# An empty value tuple accepts any populated, positive value for that key.
SERVICES = {
    "hospital": Service("مستشفيات", (("amenity", ("hospital",)), ("healthcare", ("hospital",))),
                        ("مستشفى", "مستشفي", "مستشفيات")),
    "clinic": Service("عيادات", (("amenity", ("clinic",)), ("healthcare", ("clinic",))),
                      ("عيادة", "عياده", "عيادات")),
    "doctor": Service("أطباء", (("amenity", ("doctors", "doctor")), ("healthcare", ("doctor", "doctors"))),
                       ("طبيب", "اطباء")),
    "pharmacy": Service("صيدليات", (("amenity", ("pharmacy",)), ("healthcare", ("pharmacy",))),
                         ("صيدلية", "صيدليه", "صيدليات")),
    "kindergarten": Service("رياض أطفال", (("amenity", ("kindergarten",)),), ("روضة", "روضه")),
    "school": Service("مدارس", (("amenity", ("school",)),), ("مدرسة", "مدرسه", "مدارس")),
    "university": Service("جامعات", (("amenity", ("university",)),), ("جامعة", "جامعه")),
    "college": Service("كليات", (("amenity", ("college",)),), ("كلية", "كليه")),
    "restaurant": Service("مطاعم", (("amenity", ("restaurant",)),), ("مطعم", "مطاعم")),
    "fast_food": Service("وجبات سريعة", (("amenity", ("fast_food",)),)),
    "cafe": Service("مقاهٍ", (("amenity", ("cafe",)),), ("مقهي", "مقاهي")),
    "bank": Service("بنوك", (("amenity", ("bank",)),), ("بنك", "مصرف")),
    "atm": Service("صرّافات آلية", (("amenity", ("atm",)),), ("صراف", "صرافات")),
    "fuel": Service("محطات وقود", (("amenity", ("fuel",)),)),
    "transport": Service("محطات ومواقف نقل", (("public_transport", ("platform", "station", "stop_position")),
                                               ("amenity", ("bus_station", "taxi", "ferry_terminal", "parking")),
                                               ("highway", ("bus_stop",)), ("railway", ("station", "halt", "tram_stop")))),
    "recreation": Service("ترفيه", (("leisure", ("park", "playground", "sports_centre", "pitch",
                                               "stadium", "swimming_pool", "fitness_centre", "garden")),)),
    "worship": Service("دور عبادة", (("amenity", ("place_of_worship",)),)),
    "shopping": Service("متاجر", (("shop", ()),), ("متجر", "محل")),
}
CATEGORIES = {
    "healthcare": "منشآت صحية", "education": "تعليم", "food": "طعام وشراب", "finance": "خدمات مالية",
    **{name: service.label for name, service in SERVICES.items()},
    "road": "مقاطع طرق", "building": "مبانٍ مرسومة", "landuse": "استعمالات أرض مرسومة",
    "place": "أماكن مسمّاة",
}
Category = Literal[*CATEGORIES]
PlaceKind = Literal["settlement", "landmark", "any", *CATEGORIES]
SETTLEMENT_KINDS = ("city", "town", "village", "hamlet", "suburb", "neighbourhood", "quarter")
HEALTHCARE = ("hospital", "clinic", "doctor")
GROUPS = {"healthcare": HEALTHCARE, "education": ("kindergarten", "school", "university", "college"),
          "food": ("restaurant", "fast_food", "cafe"), "finance": ("bank", "atm")}
HEALTH_AMENITIES = tuple(value for name in (*HEALTHCARE, "pharmacy") for value in SERVICES[name].tags[0][1])


def service_filter(category: str) -> tuple[str, tuple]:
    """Build a predicate over the fixed feature alias f using bound tag values."""
    if category in (*HEALTHCARE, "pharmacy"):
        amenity, healthcare = SERVICES[category].tags
        # A recognised health amenity resolves conflicting healthcare tags for subtype counts.
        return ("((f.tags->>'amenity') = ANY(%s::text[]) OR "
                "(coalesce(f.tags->>'amenity','') <> ALL(%s::text[]) AND "
                "(f.tags->>'healthcare') = ANY(%s::text[])))",
                (list(amenity[1]), list(HEALTH_AMENITIES), list(healthcare[1])))
    tests, args = [], []
    for key, values in SERVICES[category].tags:
        if values:
            tests.append("(f.tags->>%s::text) = ANY(%s::text[])")
            args.extend((key, list(values)))
        else:
            tests.append("NULLIF(f.tags->>%s::text,'') NOT IN ('no','vacant','disused','closed')")
            args.append(key)
    return " OR ".join(tests), tuple(args)


def category_filter(category: Category) -> tuple[str, tuple]:
    """Membership applies to individual mapped records, even when several tags match."""
    if category in GROUPS:
        clauses = [service_filter(kind) for kind in GROUPS[category]]
        return "(" + " OR ".join(sql for sql, _ in clauses) + ")", tuple(
            arg for _, args in clauses for arg in args)
    if category == "road":
        return "f.layer IN ('lines','multilinestrings') AND f.source_type='way' AND f.tags ? 'highway'", ()
    if category == "building":
        return "f.layer='multipolygons' AND f.tags->>'building' NOT IN ('','no')", ()
    if category == "landuse":
        return "f.layer='multipolygons' AND NULLIF(f.tags->>'landuse','') IS NOT NULL", ()
    if category == "place":
        return "f.kind='place'", ()
    sql, args = service_filter(category)
    return "(" + sql + ")", args


def service_projection() -> tuple[str, tuple]:
    """Pick one display subtype without excluding other analytical memberships."""
    cases, arguments = [], []
    for category in SERVICES:
        predicate, args = service_filter(category)
        cases.append(f"WHEN {predicate} THEN %s::text")
        arguments.extend((*args, category))
    return "CASE " + " ".join(cases) + " END", tuple(arguments)


PUBLIC_DETAILS = {
    "school": ("school", "school:type", "isced:level", "grades", "gender", "operator", "operator:type"),
    "healthcare": ("healthcare:speciality", "speciality", "emergency", "wheelchair"),
    "shopping": ("shop", "brand", "opening_hours", "wheelchair"),
    "landuse": ("landuse",),
    "general": ("opening_hours", "wheelchair", "cuisine", "public_transport", "amenity", "leisure"),
}


def service_details(category: Category, tags: dict) -> dict[str, str]:
    """Return source fields only; do not expose contacts, addresses or ownership tags."""
    group = "school" if category in (*GROUPS["education"], "education") else (
        "healthcare" if category in (*HEALTHCARE, "healthcare", "pharmacy") else category)
    keys = dict.fromkeys((*PUBLIC_DETAILS["general"], *PUBLIC_DETAILS.get(group, ())))
    return {key: tags[key].strip()[:160] for key in keys
            if isinstance(tags.get(key), str) and tags[key].strip()}
