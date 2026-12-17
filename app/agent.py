"""Bounded model planning, real MCP execution and grounded Arabic rendering."""

import asyncio
import json
import re
import sys
import time
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal
from uuid import uuid4

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import MCPError
from jsonschema import Draft202012Validator
from pydantic import Field, ValidationError, model_validator

from app import batch_chat, evidence
from app.core import Area, CATEGORIES, CONFIG, DIGITS, Category, Contract, FeatureRef, ResultUnit, ROOT, VAR, search_key
from app.local_model import ModelUnavailable, call
from app.rag import DOCUMENT_REQUEST, PROJECT_TOPIC, decline_document_request
from app.taxonomy import PlaceKind

AR_METRICS = {
    "area": "مساحة النطاق", "mapped_records": "السجلات المطابقة",
    "clipped_road_length": "طول مقاطع الطرق داخل النطاق",
    "straight_line_distance": "المسافة المستقيمة", "first_area": "عدد سجلات النطاق الأول",
    "second_area": "عدد سجلات النطاق الثاني",
}
AR_SERIES = {"census": "تعداد", "projection": "إسقاط سكاني"}
StepId = Annotated[str, Field(pattern=r"^s[1-9]$")]
TOOL_HINTS = {
    "place_search": "query=only the stated name; kind=settlement, a service category, road, landmark or any",
    "place_resolve": "feature_id from an explicitly selected candidate",
    "make_buffer": "center=@s1.center or @context.center or @selected.center, radius_m=integer",
    "nearest": "center=reference, category, max_distance_m<=3000",
    "straight_distance": "a,b = coordinate references from separate place searches",
    "feature_search": "area=@s2.area or @selected.area or @context.area, category",
    "nearby_features": "scope=@selected.area, @selected.center, @context.area, @context.center or @s1.center; category; radius_m=metres; search_mode=nearby or within for polygon containment; page_size=1 only for closest",
    "measure": "area=reference, metric=count|area|length, category for count",
    "classify_abc": "scope=@selected.area; exploratory OSM A/B/C only, never permissions or ownership",
    "batch_nearest": "typed complete source and target selectors, distance and optional complete-pair filter",
    "spatial_compare": "first=area reference, second=area reference, category",
    "statistics_lookup": "location=name or governorate, year 2017..2026, series=census|projection",
    "statistics_compare": "location_a, year_a, location_b, year_b, series=census|projection",
    "document_search": "query=original question",
    "catalog_list": "no args",
}
COORD_FIELDS = {"a", "b", "center"}
AREA_FIELDS = {"area", "first", "second"}
# Fields the executor can bind from each tool's actual successful result.
TOOL_REFERENCES = {
    "place_search": "center", "place_resolve": "center",
    "make_buffer": "area", "measure": "area", "feature_search": "area",
}
TOOL_LABELS = {
    "place_search": "البحث عن المكان", "place_resolve": "تحديد المكان",
    "make_buffer": "إنشاء النطاق", "nearest": "إيجاد أقرب معلم",
    "feature_search": "البحث والعدّ داخل النطاق", "straight_distance": "قياس المسافة المستقيمة",
    "nearby_features": "عرض الخدمات المرتبة حسب المسافة",
    "measure": "القياس", "spatial_compare": "المقارنة المكانية",
    "classify_abc": "التصنيف الاستكشافي أ/ب/ج",
    "batch_nearest": "ربط أقرب هدف لكل معلم",
    "statistics_lookup": "استرجاع الإحصاءات", "statistics_compare": "مقارنة الإحصاءات",
    "document_search": "البحث في الوثائق", "catalog_list": "استعراض المصادر",
}
REGULATORY = re.compile(r"تنظيم قانوني|التنظيم القانوني|تصنيف قانوني|ترخيص بناء|استعمال قانوني")
ABC_INTENT = re.compile(r"\b(?:تصنيف اوسلو|(?:ال)?منطق[ةه] [ابجabc]|abc|a b c|ا (?:او |و)?ب (?:او |و)?ج)\b")
ABC_OFFICIAL = re.compile(r"\b(?:الرسمي[ةه]?|رسمي[ةه]?|معتمد[ةه]?|الملكي[ةه]|ملكي[ةه]|سند)\b")
ROUTE = re.compile(r"\b(?:ال)?مسار\b|\bكيف (?:اوصل|اروح|اصل|بدي اوصل)\b|\b(?:اتجاهات|ارشادات) (?:الوصول|الطريق)\b")
TRAVEL_MODE = re.compile(
    r"\b(?:(?:ال|لل|بال)?مشي|مشيا|ماشيا|سيرا|مترجلا|على (?:الاقدام|القدمين|رجلي)|بالسيارة|بالباص)\b"
)
TRAVEL_MEASURE = re.compile(r"\b(?:مده|مدة|وقت|زمن|دقائق|دقيق[ةه]|ساع[ةه]|ساعات|كم|قديش|مسافه|مسافة|مسار|طريق|"
                            r"تستغرق|بتوخذ|بتاخد|رحلة|رحله)\b")
POPULATION = re.compile(r"\b(?:السكان|سكان\w*|عدد الناس|كم (?:شخصا?|نسم[ةه])|الكثافة السكانية|الكثافه السكانيه)\b")
DRAWN_AREA = re.compile(r"\b(?:المضلع|مضلع|الدايرة|الدائرة|رسم\w*|المرسوم\w*|حددت(?:ها|ه)|التحديد)\b")
WITHIN_AREA = re.compile(r"\b(?:جو[اة]?\w*|داخل\w*|ضمنه[ام]?|فيها|سكان(?:ها|ه)|هالمنطقة|هالمنطقه|النطاق المحدد)\b")
DISTANCE_TEXT = re.compile(
    r"(?<![0-9])([-−]?[0-9]+(?:[.,٫٬][0-9]+)*)\s*(كيلو\s*متر|كم\b|أمتار|امتار|متر|م\b)"
)
DISTANCE_WORDS = {
    r"\b(?:الف متر|كيلومتر واحد|كيلو متر واحد)\b": 1000.0,
    r"\b(?:الفا متر|كيلومترين|كيلو مترين)\b": 2000.0,
    r"\b(?:نصف كيلومتر|نصف كيلو متر)\b": 500.0,
}
DOCUMENT_TOPIC = re.compile(r"بطالة|عاطل|تعريف التعداد|مفهوم التعداد|منهجي"
                            r"|تصنيف التجمع|انواع التجمع|صنف.{0,24}التجمع")
LOCATIVE = re.compile(r"\b(?:وين|وينها|وينه|اين|فين|دلني|ورجيني|ورجني|فرجيني|فرجني|ارني)\b|\b(?:ما|حدد|اظهر) موقع\b")
ANALYSIS_INTENT = re.compile(
    r"\b(?:اقرب|ابعد|كم|قديش|عدد|احسب\w*|احصي\w*|قارن\w*|مقارن\w*|مساف\w*|مساح\w*|"
    r"طول|نصف قطر|نطاق|دائرة|دايرة|مضلع|حول|بين|ضمن|داخل|جنب|بجانب|ب?القرب|(?:ال)?قريب\w*|تعداد|سكان\w*)\b"
)
SELECTORS = {
    "building": r"مبان\w*|مبني|بنايات?", "school": r"مدارس|مدرسة|مدرسه",
    "pharmacy": r"صيدلي(?:ات|ة|ه)", "healthcare": r"منشا[ةهت] (?:ال)?صحي[ةه]|مراكز (?:ال)?صحي[ةه]|مركز (?:ال)?صحي|مرافق (?:ال)?صحي[ةه]",
    "clinic": r"عياد(?:ات|ة|ه)", "hospital": r"مستشف(?:ي|يات)", "doctor": r"طبيب|اطباء",
    "kindergarten": r"روض(?:ة|ه|ات)|رياض الاطفال", "university": r"جامع(?:ات|ة|ه)", "college": r"كلي(?:ات|ة|ه)",
    "education": r"مرافق تعليمي(?:ة|ه)|مؤسسات تعليمي(?:ة|ه)",
    "road": r"طرق|طريق|شوارع|شارع", "landuse": r"استعمالات الارض|استخدامات الارض", "restaurant": r"مطاعم|مطعم",
    "cafe": r"مقهي|مقاهي", "fast_food": r"وجبات سريعة", "bank": r"بنوك|بنك|مصارف|مصرف",
    "atm": r"صرافات الية|صراف الي|صرافات|صراف", "shopping": r"متاجر|متجر|محلات|محل",
    "fuel": r"محطات الوقود|محطة وقود|محطات وقود", "transport": r"محطات النقل|محطة حافلات|محطات حافلات|مواقف",
    "recreation": r"حدائق|حديق(?:ة|ه)|ملاعب|ملعب|مرافق ترفيهي(?:ة|ه)", "worship": r"دور العبادة|مساجد|مسجد",
}
NEAR_INTENT = re.compile(r"\b[وفب]?(?:ال)?اقرب\b")
VICINITY_INTENT = re.compile(r"\b(?:بالقرب|قريب\w*|القريب\w*|حول|بجوار)\b")
COUNT_INTENT = re.compile(r"\b(?:عدد|عد|احص\w*|احسب\w*|كم|قديش)\b")
LIST_INTENT = re.compile(r"\b(?:اعرض\w*|عرض|ورجيني|فرجيني|اظهر|وين|فين|اين|حدد|اذكر|بين|ارني|اسرد|قائمة)\b")
SCOPE_INTENT = re.compile(r"\b(?:المضلع|مضلع|الدائرة|الدايرة|داخل|ضمن|النطاق|التحديد|بنفس)\b")
# A map reference or a repeated scope is not a geographic name.
PREVIOUS_SCOPE_TEXT = (r"(?:ب?نفس (?:النطاق|نصف القطر|المسافة)|"
                       r"(?:النطاق|نصف القطر) (?:نفسه|السابق|ذاته)|المسافة (?:نفسها|السابقة|ذاتها))")
CURRENT_MAP_TEXT = (r"موقعي|نقطتي|التحديد الحالي|نقط[ةه] التحديد|المضلع المحدد|"
                    r"(?:الموقع|المكان|المركز) (?:المحدد|الحالي|المختار)|"
                    r"النقط[ةه] (?:المحدد[ةه]|الحالي[ةه]|المختار[ةه])|موضع (?:التحديد|العلام[ةه])|موقع العلام[ةه]")
NAMED_ANCHOR = re.compile(r"\b(?:حول|قرب|من|الي|الى|بجانب|بجوار|جنب|في (?:بلدة|مدينة|قرية)|في)\s+"
                          r"(?!(?:موقعي|النقطة|النقطه|نقطة|نقطتي|هالنقطة|تحديدي|هاي|هذي|هذه|هون|هنا|المكان|"
                          r"المركز|الخريطة|اللي|التحديد|الدائرة|الدايرة|دائرة|المضلع|نطاق|النطاق|المنطقة|"
                          r"الرسم|رسمتي|حدود|فضلك|[0-9]+|" + CURRENT_MAP_TEXT + "|" + PREVIOUS_SCOPE_TEXT + r")\b)(?P<name>.+)")
CURRENT_MAP = re.compile(r"\b(?:" + CURRENT_MAP_TEXT + r")\b")
PREVIOUS_SCOPE = re.compile(r"\b(?:" + PREVIOUS_SCOPE_TEXT + r")\b")
COMPOUND_INTENT = re.compile(r"\b(?:قارن\w*|مقارن\w*|مساحة|المساحة|طول|السكان|تعداد)\b")
STRAIGHT_INTENT = re.compile(r"\b(?:بخط مستقيم|خط مستقيم|المسافة المستقيمة|المسافه المستقيمه)\b")
STAT_COMPARE = re.compile(r"\b(?:قارن\w*|مقارن\w*|فرق|الفرق|تغير|التغير)\b")


def named_lookup_intent(normalized):
    if ANALYSIS_INTENT.search(normalized) or NEAR_INTENT.search(normalized) or PREVIOUS_SCOPE.search(normalized):
        return False
    if LOCATIVE.search(normalized):
        return True
    phrase = lookup_name_phrase(normalized)
    return bool(named_service_kind(phrase) and not NAMED_ANCHOR.search(phrase)
                and len(requested_categories(phrase)) == 1)


@dataclass(frozen=True)
class SpatialRequest:
    category: str
    operation: str
    reference: str | None
    metres: int | None = None
    named_anchor: bool = False
    anchor_text: str | None = None
    default_radius: int = 1000
    within: bool = False


def requested_categories(question):
    return {key for key, pattern in SELECTORS.items()
            if re.search(r"\b(?:[وبف])?(?:ال)?(?:" + pattern + r")\b", question)}


def target_categories(question):
    """Separate the requested services from a following geographic name."""
    match = NAMED_ANCHOR.search(question)
    if match and named_anchor_text(question):
        targets = requested_categories(question[:match.start()])
        if targets:
            return targets
    return requested_categories(question)


def named_anchor_text(question):
    match = NAMED_ANCHOR.search(question)
    if not match:
        return None
    name = re.split(r"\s+(?:ضمن|داخل|في نطاق|بنصف|علي الخريط[ةه]|لو سمحت|من فضلك)\b", match["name"], maxsplit=1)[0]
    return unqualified_anchor(name) or None


def unqualified_anchor(name):
    return re.sub(r"^(?:مدينة|مدينه|قرية|قريه|بلدة|بلده)\s+", "", search_key(name)).strip()


def same_anchor(first, second):
    if first.get("kind") == "polygon" or second.get("kind") == "polygon":
        return first.get("kind") == second.get("kind") and first.get("ring") == second.get("ring")
    return first.get("center") is not None and first["center"] == second.get("center")


def spatial_request(question, distances, selected, state):
    """Recognize explicit single outcomes and resolve only map or saved geometry references."""
    if COMPOUND_INTENT.search(question) or len(distances) > 1 or (not distances and named_lookup_intent(question)):
        return None
    categories = target_categories(question)
    repeats_scope = bool(PREVIOUS_SCOPE.search(question))
    if not categories and (repeats_scope or distances and re.search(
            r"\b(?:خلي\w*|غير|غيّر|عدل|زد|وسع|قلل|نفس|النطاق|نصف القطر)\b", question)):
        categories = {state["category"]} if state.get("category") in CATEGORIES else set()
    if len(categories) != 1:
        return None
    category = categories.pop()
    use_area = bool(repeats_scope or distances or SCOPE_INTENT.search(question) or VICINITY_INTENT.search(question)
                    or named_anchor_text(question))
    operation = "nearest" if NEAR_INTENT.search(question) else (
        "count" if (use_area or selected and selected.kind != "point") and COUNT_INTENT.search(re.sub(r"(?<=\d)\s*كم\b", "", question)) else
        "display" if (use_area or selected and not LOCATIVE.search(question))
        and (repeats_scope or LIST_INTENT.search(question) or distances or VICINITY_INTENT.search(question)) else None)
    if not operation:
        return None
    refs = references(selected, state)
    prefix = "selected" if selected else "context"
    area = refs.get(prefix + ".area")
    shape = area.value["kind"] if area else None
    anchor_text = named_anchor_text(question)
    named_anchor = bool(anchor_text)
    if named_anchor:
        prefix = None
    distance = int(distances[0]) if distances else None
    field = "area" if shape == "polygon" or shape == "radius" and operation == "count" and distance is None else "center"
    reference = f"{prefix}.{field}" if prefix and f"{prefix}.{field}" in refs else None
    last_page = state.get("nearby_page") or {}
    previous_scope = last_page.get("scope") or state.get("area") or {}
    active_scope = area.value if area else {"center": state.get("center")}
    reuse_radius = (not selected or repeats_scope) and same_anchor(active_scope, previous_scope)
    previous_radius = (last_page.get("radius_m") or previous_scope.get("radius_m")) if reuse_radius else None
    default_radius = 1000 if named_anchor else (area.value.get("radius_m") if area else None) or previous_radius or 1000
    within = shape == "polygon" and not named_anchor and operation == "display" and distance is None and bool(
        SCOPE_INTENT.search(question) and not VICINITY_INTENT.search(question))
    return SpatialRequest(category, operation, reference, distance, named_anchor, anchor_text, default_radius, within)


def unsupported_reason(normalized, has_area, *, exploratory_abc=False):
    if POPULATION.search(normalized) and (
        DRAWN_AREA.search(normalized) or (has_area and WITHIN_AREA.search(normalized))
    ):
        return "لا يمكن تقدير السكان داخل نطاق مرسوم. تتوفر الأعداد المنشورة للتقسيمات الإحصائية الأصلية."
    travel = re.sub(r"\b(?:بدون|من غير|وليس|ليس) (?:مدة |مسافة )?(?:المشي|مشي|سيرا على الاقدام|بالسيارة)\b",
                    "", normalized)
    if ROUTE.search(travel) or (TRAVEL_MODE.search(travel) and TRAVEL_MEASURE.search(travel)):
        return "لا تتوفر شبكة توجيه لحساب مسار الرحلة أو مسافتها أو مدتها. يمكن حساب المسافة المستقيمة فقط."
    if reason := decline_document_request(normalized, exploratory_abc=exploratory_abc):
        return reason
    if exploratory_abc and ABC_OFFICIAL.search(normalized):
        return "المتاح هو تصنيف أ/ب/ج الاستكشافي من OpenStreetMap. لا تتوفر طبقة رسمية مؤهلة."
    if REGULATORY.search(normalized):
        return "هذه العملية غير متاحة في نطاق البيانات المعتمدة."
    return None


class Step(Contract):
    id: StepId
    tool: Annotated[str, Field(min_length=1, max_length=32)]
    args: dict


class Plan(Contract):
    mode: Literal["execute", "clarify", "unsupported"]
    steps: Annotated[list[Step], Field(max_length=9)]


class Shortcut(Contract):
    action: Literal["nearby", "area", "road_length", "next_page", "abc", "batch_start", "batch_filter", "next_batch_page"]
    category: Category | None = None
    result_unit: ResultUnit | None = None
    query_key: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    cursor_id: FeatureRef | None = None
    batch_start: batch_chat.BatchStart | None = None
    batch_filter: batch_chat.DistanceFilter | None = None

    @model_validator(mode="after")
    def validate_arguments(self):
        if ((self.action == "nearby") != (self.category is not None) or
                (self.result_unit is not None and self.action != "nearby") or
                (self.action in {"next_page", "next_batch_page"}) != bool(self.query_key and self.cursor_id) or
                (self.action == "batch_start") != (self.batch_start is not None) or
                (self.action == "batch_filter") != (self.batch_filter is not None) or
                bool(self.query_key) != bool(self.cursor_id)):
            raise ValueError("Shortcut arguments do not match the action")
        return self


class LookupPlan(Plan):
    steps: Annotated[list[Step], Field(max_length=1)]


class LookupDecision(Contract):
    name: Annotated[str, Field(min_length=2, max_length=140)] | None
    kind: PlaceKind


def lookup_name_phrase(question):
    phrase = LOCATIVE.sub(" ", search_key(question)).strip()
    phrase = re.sub(r"^(?:اعرض لي|اعرض|اظهر|حدد|ابحث عن|ابحث لي عن)\s+", "", phrase)
    phrase = re.sub(r"^(?:(?:موقع|عنوان|بلاقي|تقع|بتقع)\s+)+", "", phrase)
    return re.sub(r"\s+(?:(?:على|علي) الخريط[ةه]|عالخريط[ةه]|لو سمحت)$", "", phrase).strip()


def named_service_kind(phrase):
    for kind in SELECTORS:
        if re.match(r"^(?:ال)?(?:" + SELECTORS[kind] + r")\s+\S", phrase):
            return kind
    return None


class SourceDecision(Contract):
    mode: Literal["execute", "clarify", "unsupported"]


class MeasurementDecision(Contract):
    metrics: Annotated[list[Literal["area", "length"]], Field(min_length=1, max_length=2)]


class SpatialDecision(Contract):
    operation: Literal["nearest", "count", "display"]
    category: Category
    tool: Literal["nearby_features", "feature_search", "measure"] | None = None


class AnchoredDecision(SpatialDecision):
    anchor: Annotated[str, Field(min_length=2, max_length=140)]


class NamedPair(Contract):
    first: Annotated[str, Field(min_length=2, max_length=140)]
    second: Annotated[str, Field(min_length=2, max_length=140)]


class StatisticsPair(NamedPair):
    series: Literal["census", "projection"]


class StatisticsSeries(Contract):
    series: Literal["census", "projection"]


def temporal_governorate(question):
    """Recognize one explicit administrative name preceding a temporal qualifier."""
    normalized = search_key(question)
    if len(re.findall(r"\b[بل]?محافظ[ةه]\b", normalized)) != 1:
        return None
    match = re.search(r"\b[بل]?محافظ[ةه]\s+(.+?)\s+(?:لسنتي|لعامي|لعام|للسنتين|للعامين|سنتي|عامي|"
                      r"بين|خلال|في|سنة|عام|20[0-9]{2})\b", normalized)
    return "محافظة " + match[1] if match else None


def statistics_comparison(question):
    if not STAT_COMPARE.search(question) or not re.search(r"\b(?:ال)?(?:سكان\w*|تعداد)\b", question):
        return None
    years = tuple(int(value) for value in re.findall(r"(?<![0-9])20[0-9]{2}(?![0-9])", question))
    if len(years) != 2 or any(not 2017 <= year <= 2026 for year in years):
        return None
    return years, requested_series(question)


def requested_series(normalized):
    flags = (bool(re.search(r"اسقاط|توقع", normalized)), bool(re.search(r"تعداد", normalized)))
    if flags == (True, True):
        return "mixed"
    return "projection" if flags[0] else "census" if flags[1] else None


def validate_statistics_series(plan, normalized):
    """Require the explicitly requested published series before any statistics tool runs."""
    series = requested_series(normalized)
    if series not in {"projection", "census"}:
        return
    for step in plan.steps:
        if step.tool in {"statistics_lookup", "statistics_compare"} and step.args.get("series") != series:
            raise ValueError(f"Use the explicitly requested published series: {series}")


def name_in_question(name, question):
    key = search_key(name)
    return len(key) >= 2 and re.search(r"\b(?:و|ب|ل)?" + re.escape(key) + r"\b", search_key(question)) is not None


def named_pair_plan(pair, question, comparison=None):
    names = (pair.first, pair.second)
    if search_key(names[0]) == search_key(names[1]) or not all(name_in_question(name, question) for name in names):
        raise ValueError("copy the two distinct geographic names from the question")
    steps = [Step(id=f"s{index}", tool="place_search", args={"query": name, "kind": "any"})
             for index, name in enumerate(names, 1)]
    if comparison:
        category, radii = comparison
        steps.extend(Step(id=f"s{index + 2}", tool="make_buffer", args={"center": f"@s{index}.center", "radius_m": radius})
                     for index, radius in enumerate(radii, 1))
        steps.append(Step(id="s5", tool="spatial_compare", args={"first": "@s3.area", "second": "@s4.area", "category": category}))
    else:
        steps.append(Step(id="s3", tool="straight_distance", args={"a": "@s1.center", "b": "@s2.center"}))
    return Plan(mode="execute", steps=steps)


def spatial_plan(request, decision, question=""):
    if (decision.operation, decision.category) != (request.operation, request.category):
        raise ValueError("preserve the requested outcome and category")
    steps = []
    if request.named_anchor:
        anchor = getattr(decision, "anchor", None)
        expected = request.anchor_text or named_anchor_text(search_key(question))
        if not anchor or not expected or unqualified_anchor(anchor) != expected:
            raise ValueError("copy the named anchor from the question")
        steps.append(Step(id="s1", tool="place_search", args={"query": expected, "kind": "any"}))
        reference = "@s1.center"
    else:
        if not request.reference:
            raise ValueError("requested outcome needs an explicit anchor")
        reference = "@" + request.reference
    if decision.tool:
        if request.operation in {"display", "nearest"}:
            if decision.tool != "nearby_features":
                raise ValueError("use nearby_features for an ordered list or the closest result")
            args = {"scope": reference, "category": request.category,
                    "radius_m": request.metres or request.default_radius,
                    "search_mode": "within" if request.within else "nearby"}
            if request.operation == "nearest":
                args["page_size"] = 1
            steps.append(Step(id=f"s{len(steps) + 1}", tool=decision.tool, args=args))
            return Plan(mode="execute", steps=steps)
        if decision.tool not in {"feature_search", "measure"}:
            raise ValueError("use a count tool for the requested count")
        if reference.endswith(".center"):
            step = Step(id=f"s{len(steps) + 1}", tool="make_buffer", args={
                "center": reference, "radius_m": request.metres or request.default_radius})
            steps.append(step)
            reference = f"@{step.id}.area"
        args = {"area": reference, "category": request.category}
        if decision.tool == "measure":
            args["metric"] = "count"
        steps.append(Step(id=f"s{len(steps) + 1}", tool=decision.tool, args=args))
        return Plan(mode="execute", steps=steps)
    if request.operation == "nearest":
        args = {"center": reference, "category": request.category}
        if request.metres is not None:
            args["max_distance_m"] = request.metres
        steps.append(Step(id=f"s{len(steps) + 1}", tool="nearest", args=args))
        return Plan(mode="execute", steps=steps)
    if reference.endswith(".center"):
        if request.metres is None:
            raise ValueError("a radius in metres is required")
        step = Step(id=f"s{len(steps) + 1}", tool="make_buffer", args={"center": reference, "radius_m": request.metres})
        steps.append(step)
        reference = f"@{step.id}.area"
    # Feature search returns a complete count and independent bounded display sample.
    steps.append(Step(id=f"s{len(steps) + 1}", tool="feature_search",
                      args={"area": reference, "category": request.category}))
    return Plan(mode="execute", steps=steps)


@dataclass(frozen=True)
class Reference:
    kind: str
    value: object


def model_plan(question, context, selected, tools, model, think, deadline, repair=None, required_metrics=(), spatial=None,
               comparison=None, statistical=None):
    available = {tool.name: TOOL_HINTS[tool.name] for tool in tools if tool.name in TOOL_HINTS}
    document_source = set(available) == {"document_search"}
    abc_source = set(available) == {"classify_abc"}
    named_lookup = set(available) == {"place_search"}
    policy = (
        "You are a GIS planner for questions in Modern Standard Arabic. Output ONLY the JSON plan. "
        "Preserve exact geographic names from the question. For a named school use place_search "
        "with kind=school. No invented coordinates or facts. "
        "Search named places before using @s1.center. A radius analysis follows place_search, "
        "make_buffer, then measure or feature_search using @s2.area. "
        "Use nearby_features for an ordered list of services around a point or polygon, or within a polygon. "
        "For a selected polygon use @selected.area. For a selected point use @selected.center. "
        "A map selection supersedes prior context. When a place is explicitly named resolve it first. "
        "For a change to a previous radius reuse @context.center, category and name. "
        "Geocode only for spatial operations. Never geocode a region mentioned in a document or "
        "population question: these sources keep their own geography. "
        "For a question about report text, methodology or labour, call document_search first and "
        "pass the original full question as query. For a published population number use "
        "statistics_lookup or statistics_compare. Find the spatial nearest within max_distance_m "
        "using point references. Return unsupported for travel distance, duration or route, zoning, "
        "or population over any user-drawn area. Never substitute a straight-line measurement or "
        "an administrative population figure for those requests. "
        "Allowed selectors: " + ", ".join(CATEGORIES) + ". "
        "Tools and exact argument names: " + json.dumps(available, ensure_ascii=False)
    )
    if repair:
        policy += " Repair the invalid structure: " + repair[:180]
    prior_kind = (context.get("area") or {}).get("kind")
    state = {
        "last_location": context.get("name") if prior_kind != "polygon" else None,
        "last_category": context.get("category"), "last_area_kind": prior_kind,
        "prior_center_available": "context.center" in references(None, context),
        "prior_stats": context.get("stats"),
        "map_selection": selected.kind if selected else None, "question": question,
    }
    normalized = search_key(question)
    if POPULATION.search(normalized) and (series := requested_series(normalized)) in {"projection", "census"}:
        policy += f" The question explicitly requests the {series} population series. Use that exact series."
    if document_source:
        policy = ("Decide whether to search reviewed local reports. Use execute for a clear documentary question "
                  "about a report, census methodology, locality types, labour statistics, real-estate "
                  "registration projects, or historical urban planning. Evidence availability is decided "
                  "by the search tool. Use clarify only when the request is unclear. Do not answer or cite anything.")
        state = {"question": question}
    if abc_source:
        policy = ("Decide whether the original Arabic question asks to explore OSM A/B/C for the selection. "
                  "Use execute for an exploratory classification, unsupported for formal legal decisions, "
                  "and clarify when the requested analysis is unclear. Do not answer or supply any class.")
        state = {"question": question, "selection": selected.kind}
    if named_lookup:
        policy = ("Identify the geographic name in name_phrase. Copy the name itself, including service names, "
                  "without words asking for its location. Use settlement for a city, town or village, school or "
                  "pharmacy or the requested subtype for named services, road for named roads, and any when unsure. "
                  "Use name=null when unclear.")
        state = {"name_phrase": lookup_name_phrase(question), "last_location": state["last_location"]}
        explicit_kind = named_service_kind(state["name_phrase"])
        if repair:
            policy += " Repair the invalid structure: " + repair[:180]
    spatial_schema = spatial and (spatial.reference or spatial.named_anchor)
    named_pair = bool(comparison or STRAIGHT_INTENT.search(normalized) and not selected and not document_source)
    if statistical:
        years, series = statistical
        temporal = temporal_governorate(question)
        policy = ("Extract original published administrative geography for a population comparison. "
                  "Keep full names, for example a governorate with a two-part name is one geography. "
                  "When there is one geography and two years, copy the full geography into both fields. "
                  "Use the explicitly requested statistical series.")
        state = {"question": question, "years": years, "requested_series": series}
        if temporal:
            policy = "Identify the published population series requested for the given governorate and years."
            state["official_geography"] = temporal
        if repair:
            policy += " Correct the previous output: " + repair[:140]
        schema = (StatisticsSeries if temporal else StatisticsPair).model_json_schema()
        if series:
            schema["properties"]["series"]["enum"] = [series]
    elif named_pair:
        policy = ("Extract the two named places in their original order from the Arabic question. "
                  "Copy each place name only, without connecting words or units.")
        state = {"question": question}
        schema = NamedPair.model_json_schema()
    elif spatial_schema:
        policy = ("Select the category and MCP tool for the stated operation in the Arabic question. "
                  "The operation is already stated. Use nearby_features for ordered display or closest; "
                  "use measure or feature_search for count. Respect the requested category. "
                  "Categories: " + json.dumps(CATEGORIES, ensure_ascii=False))
        if repair:
            policy += " The previous answer did not match the explicit request. " + repair[:100]
        state = {"question": question, "selection": spatial.reference, "previous_category": context.get("category"),
                 "required_outcome": spatial.operation, "requested_category": spatial.category}
        if spatial.named_anchor:
            policy += " Copy the named geographic anchor exactly from the question, separate from the selector."
            state["anchor_phrase"] = spatial.anchor_text
        schema = (AnchoredDecision if spatial.named_anchor else SpatialDecision).model_json_schema()
        schema["required"].remove("operation")
        schema["properties"].pop("operation")
        schema["properties"]["tool"] = {"type": "string", "enum": [
            tool for tool in ("nearby_features", "feature_search", "measure") if tool in available]}
        schema["required"].append("tool")
    elif required_metrics:
        policy = ("Use the verified list of requested measurements for this selected area. "
                  "Units such as square metres and dunums describe one area measurement. "
                  "Return each listed metric exactly once.")
        state = {"question": question, "selection": selected.kind, "required_metrics": required_metrics}
        schema = MeasurementDecision.model_json_schema()
        schema["properties"]["metrics"].update(items={"enum": list(required_metrics), "type": "string"},
                                                minItems=len(required_metrics), maxItems=len(required_metrics),
                                                uniqueItems=True)
    elif document_source or abc_source:
        schema = SourceDecision.model_json_schema()
    elif named_lookup:
        schema = LookupDecision.model_json_schema()
        if explicit_kind:
            schema["properties"]["kind"]["enum"] = [explicit_kind]
    else:
        schema = Plan.model_json_schema()
        schema["$defs"]["Step"]["properties"]["tool"]["enum"] = list(available)
    response = call(model, "/api/chat", {
        "stream": False, "think": think, "format": schema,
        "options": {"num_ctx": CONFIG["llm_context_tokens"],
                    "num_predict": 160 if (document_source or abc_source or required_metrics or spatial_schema
                                           or named_pair or statistical or named_lookup) else 1400,
                    "temperature": 0, "seed": 42},
        "messages": [{"role": "system", "content": policy},
                     {"role": "user", "content": json.dumps(state, ensure_ascii=False)}],
    }, deadline)
    if not response.get("done") or response.get("done_reason") != "stop":
        evidence.record("model_incomplete", reason=response.get("done_reason"))
        raise ValueError("The model did not finish a bounded plan")
    try:
        proposal = json.loads(response["message"]["content"])
    except json.JSONDecodeError:
        evidence.record("planner_invalid_json")
        raise
    proposed_category = proposal.get("category") if isinstance(proposal, dict) else None
    evidence.record("planner_output", selected_tool=proposal.get("tool") if isinstance(proposal, dict) else None,
                    selected_category=proposed_category if isinstance(proposed_category, str) and
                    proposed_category in CATEGORIES else None,
                    context_tokens=CONFIG["llm_context_tokens"],
                    thinking=think, input_tokens=response.get("prompt_eval_count"), output_tokens=response.get("eval_count"))
    if statistical:
        if temporal:
            decision = StatisticsSeries.model_validate(proposal)
            first = second = temporal
        else:
            decision = StatisticsPair.model_validate(proposal)
            first, second = decision.first, decision.second
        if series and decision.series != series or not all(name_in_question(name, question) for name in (first, second)):
            raise ValueError("preserve the published geography and series")
        governorates = re.findall(r"\b[بلو]?محافظ[ةه]\b", search_key(question))
        if len(governorates) == 1:
            labels = [re.sub(r"^محافظ[ةه] ", "", search_key(name)) for name in (first, second)]
            if labels[0] != labels[1]:
                raise ValueError("keep a single governorate's full name together for both years")
        return Plan(mode="execute", steps=[Step(id="s1", tool="statistics_compare", args={
            "location_a": first, "year_a": years[0], "location_b": second, "year_b": years[1], "series": decision.series})])
    if named_pair:
        return named_pair_plan(NamedPair.model_validate(proposal), question, comparison)
    if spatial_schema:
        decision_type = AnchoredDecision if spatial.named_anchor else SpatialDecision
        if not isinstance(proposal, dict) or "operation" in proposal:
            raise ValueError("return the tool and category without redefining the operation")
        proposal["operation"] = spatial.operation
        return spatial_plan(spatial, decision_type.model_validate(proposal), question)
    if required_metrics:
        decision = MeasurementDecision.model_validate(proposal)
        if sorted(decision.metrics) != sorted(required_metrics):
            raise ValueError("Include every explicitly requested metric exactly once")
        return Plan(mode="execute", steps=[
            Step(id=f"s{i}", tool="measure", args={"metric": metric, "area": "@selected.area"})
            for i, metric in enumerate(decision.metrics, 1)
        ])
    if abc_source:
        decision = SourceDecision.model_validate(proposal)
        steps = [Step(id="s1", tool="classify_abc", args={"scope": "@selected.area"})] if decision.mode == "execute" else []
        return Plan(mode=decision.mode, steps=steps)
    if document_source:
        decision = SourceDecision.model_validate(proposal)
        steps = [Step(id="s1", tool="document_search", args={"query": question})] if decision.mode == "execute" else []
        return Plan(mode=decision.mode, steps=steps)
    if named_lookup:
        lookup = LookupDecision.model_validate(proposal)
        if not lookup.name:
            return LookupPlan(mode="clarify", steps=[])
        allowed_phrase = state["name_phrase"] or state["last_location"] or ""
        if not name_in_question(lookup.name, allowed_phrase):
            raise ValueError("copy the actual geographic name from name_phrase")
        qualified = re.match(r"^(?:قرية|قريه|بلدة|بلده|مدينة|مدينه)\s+(.+)", lookup.name)
        name = qualified[1] if qualified else lookup.name
        settlement = qualified or re.match(r"^(?:قرية|قريه|بلدة|بلده|مدينة|مدينه)\s+", allowed_phrase)
        kind = "settlement" if settlement else explicit_kind or lookup.kind
        return LookupPlan(mode="execute", steps=[Step(id="s1", tool="place_search",
                                                     args={"query": name, "kind": kind})])
    return Plan.model_validate(proposal)


def validate_plan(plan, registered, distances=(), inputs=None, *, allow_cursor=False):
    if (plan.mode == "execute") != bool(plan.steps):
        raise ValueError("execute mode requires steps; other modes require an empty list")
    available_ids = {"selected", "context"}
    available_refs = set(inputs or ())
    analytic = 0
    for step in plan.steps:
        if step.id in available_ids or step.tool not in TOOL_HINTS or step.tool not in registered:
            raise ValueError("unknown tool or repeated reference")
        schema = registered[step.tool].input_schema
        if step.tool == "nearest" and len(distances) == 1 and "max_distance_m" not in step.args:
            step.args["max_distance_m"] = int(distances[0])
        if set(step.args) - set(schema["properties"]) or set(schema.get("required", [])) - set(step.args):
            raise ValueError(f"argument names must match {step.tool}")
        analytic += step.tool not in {"place_search", "place_resolve", "catalog_list"}
        if analytic > CONFIG["max_analytic_steps"]:
            raise ValueError("analysis budget exceeded")
        for arg, value in step.args.items():
            wanted = "center" if arg in COORD_FIELDS else "area" if arg in AREA_FIELDS else None
            if arg == "scope" and step.tool == "nearby_features":
                wanted = "scope"
            if arg == "scope" and step.tool == "classify_abc":
                if value != "@selected.area":
                    raise ValueError("ABC requires the active map selection")
                wanted = "area"
            if arg == "cursor" and not allow_cursor:
                raise ValueError("page cursors must come from an explicit continuation")
            if wanted:
                match = re.fullmatch(r"@(\w+)\.(center|area)", value) if isinstance(value, str) else None
                if match is None or wanted not in {"scope", match[2]} or value[1:] not in available_refs:
                    raise ValueError(f"{arg} requires an available {wanted} reference")
            elif isinstance(value, str) and value.startswith("@"):
                raise ValueError("unexpected argument reference")
            else:
                definition = {**schema["properties"][arg], "$defs": schema.get("$defs", {})}
                if (arg in {"year", "year_a", "year_b"} and isinstance(value, str)
                        and re.fullmatch(r"[0-9]{4}", value)):
                    value = step.args[arg] = int(value)
                problem = next(Draft202012Validator(definition).iter_errors(value), None)
                if problem is not None:
                    raise ValueError(f"{step.tool}.{arg} must satisfy {problem.validator}: "
                                     f"{problem.validator_value}")
            if arg in {"radius_m", "max_distance_m"} and distances and value not in distances:
                raise ValueError("use the requested distance in metres")
        available_ids.add(step.id)
        if field := TOOL_REFERENCES.get(step.tool):
            available_refs.add(f"{step.id}.{field}")


def validate_outcome(plan, requested):
    """Bind the requested operation to its exact category, anchor and distance before MCP execution."""
    if not requested or plan.mode != "execute":
        return
    required = "@" + requested.reference if requested.reference else None
    anchor_step = None
    if requested.named_anchor:
        anchors = [step for step in plan.steps if step.tool == "place_search" and requested.anchor_text
                   and search_key(step.args.get("query", "")) == search_key(requested.anchor_text)]
        if len(anchors) == 1:
            anchor_step = anchors[0].id
            required = f"@{anchor_step}.center"
    expected_radius = requested.metres or requested.default_radius
    if required is None:
        raise ValueError(f"requested outcome is {requested.operation} for {requested.category}")
    for step in plan.steps:
        args = step.args
        if args.get("category") != requested.category:
            continue
        support = {step.id, anchor_step}
        if step.tool == "nearby_features" and requested.operation in {"display", "nearest"}:
            correct = (args.get("scope") == required and args.get("radius_m", 1000) == expected_radius and
                       args.get("search_mode", "nearby") == ("within" if requested.within else "nearby") and
                       (args.get("page_size", 30) == 1 if requested.operation == "nearest"
                        else args.get("page_size", 30) > 1))
        elif step.tool == "nearest" and requested.operation == "nearest":
            correct = args.get("center") == required and args.get("max_distance_m", 3000) == expected_radius
        elif requested.operation == "count" and (step.tool == "feature_search" or
                step.tool == "measure" and args.get("metric") == "count"):
            if required.endswith(".area"):
                correct = args.get("area") == required and requested.metres is None
            else:
                buffers = [parent for parent in plan.steps if parent.tool == "make_buffer"
                           and args.get("area") == f"@{parent.id}.area" and parent.args.get("center") == required
                           and parent.args.get("radius_m") == expected_radius]
                correct = len(buffers) == 1
                support.update(parent.id for parent in buffers)
        else:
            continue
        if correct and all(item.id in support for item in plan.steps):
            return
    raise ValueError(f"requested outcome is {requested.operation} for {requested.category}")


def references(selected, state, *, allow_page=False):
    refs = {}
    if allow_page and state.get("nearby_page"):
        refs["page.area"] = Reference("area", state["nearby_page"]["scope"])
    if selected:
        if selected.center:
            refs["selected.center"] = Reference("center", selected.center)
        refs["selected.area"] = Reference("area", selected.model_dump(mode="json"))
        return refs
    area = state.get("area")
    center = None if area and area.get("kind") == "polygon" else state.get("center")
    if center:
        refs["context.center"] = Reference("center", center)
    if area and area.get("center") == center:
        refs["context.area"] = Reference("area", area)
    return refs


def bind_map_selection(state, selected, revision):
    """Invalidate spatial results and candidates when the browser changes its selection."""
    if revision is None:
        return state
    previous = state.get("selection_revision")
    selection = selected.model_dump(mode="json") if selected else None
    if previous is not None and revision <= previous:
        if revision != previous or state.get("map_selection") != selection:
            raise ValueError("Stale map selection")
        return state
    fresh = {key: value for key, value in state.items()
             if key not in {"center", "name", "area", "candidate_ids", "nearby_page", "batch_source", "batch_active"}}
    return {**fresh, "selection_revision": revision, "map_selection": selection}


def shortcut_plan(shortcut, selected, state):
    """Continue the current page or compile an explicit UI action without an LLM."""
    if shortcut.action in {"next_batch_page", "batch_filter"}:
        batch = state.get("batch_active") or {}
        if not batch:
            raise ValueError("No active batch in this conversation")
        tool = "batch_nearest"
        args = {key: batch[key] for key in ("source_set", "target_set", "distance", "distance_filter", "page_size")}
        if shortcut.action == "next_batch_page":
            cursor = batch.get("cursor") or {}
            if (shortcut.query_key, shortcut.cursor_id) != (cursor.get("query_key"), cursor.get("feature_id")):
                raise ValueError("The batch page does not belong to this conversation")
            args["cursor"] = cursor
        else:
            args["distance_filter"] = shortcut.batch_filter.model_dump(mode="json")
    elif shortcut.action == "batch_start":
        tool, args = "batch_nearest", batch_chat.explicit_start(shortcut.batch_start, selected, state)
    elif shortcut.action == "next_page":
        page = state.get("nearby_page") or {}
        cursor = page.get("cursor") or {}
        if (shortcut.query_key, shortcut.cursor_id) != (cursor.get("query_key"), cursor.get("feature_id")):
            raise ValueError("The page no longer belongs to the current selection")
        tool = "nearby_features"
        args = {**page["params"], "scope": "@page.area", "cursor": cursor}
    elif shortcut.action == "nearby" and selected:
        tool = "nearby_features"
        args = {"scope": "@selected.area", "category": shortcut.category, "radius_m": selected.radius_m or 1000}
        if shortcut.result_unit:
            args["result_unit"] = shortcut.result_unit
    elif shortcut.action == "abc":
        if not selected or selected.kind not in {"point", "polygon"}:
            raise ValueError("ABC requires a point or polygon")
        tool, args = "classify_abc", {"scope": "@selected.area"}
    elif selected and selected.kind in {"radius", "polygon"}:
        tool = "measure"
        args = {"area": "@selected.area", "metric": "area" if shortcut.action == "area" else "length"}
    else:
        raise ValueError("Select a point or a valid area before using this shortcut")
    return Plan(mode="execute", steps=[Step(id="s1", tool=tool, args=args)])


def stated_distances(question):
    """Parse explicit distances without dropping a sign or a thousands separator."""
    distances = []
    for number, unit in DISTANCE_TEXT.findall(question):
        kilometres = unit.startswith("كيلو") or unit == "كم"
        number = number.replace("−", "-")
        if "٬" in number:
            if not re.fullmatch(r"-?[0-9]{1,3}(?:٬[0-9]{3})+(?:[.٫][0-9]+)?", number):
                raise ValueError("Invalid thousands grouping")
            number = number.replace("٬", "")
        elif not kilometres and re.fullmatch(r"-?[1-9][0-9]{0,2}(?:,[0-9]{3})+", number):
            number = number.replace(",", "")
        literal = number.replace(",", ".").replace("٫", ".")
        try:
            metres = Decimal(literal + ("e3" if kilometres else ""))
        except InvalidOperation as exc:
            raise ValueError("Invalid distance") from exc
        distances.append(int(metres) if metres == metres.to_integral_value() else metres)
    if distances:
        return tuple(distances)
    normalized = search_key(question)
    return tuple(value for pattern, value in DISTANCE_WORDS.items() for _ in re.finditer(pattern, normalized))


def remember_place(state, center, name):
    center = list(center) if center is not None else None
    if state.get("center") != center or state.get("name") != name:
        state.pop("area", None)
        state.pop("candidate_ids", None)
    elif center is not None and (state.get("area") or {}).get("center") != center:
        state.pop("area", None)
    if center is None:
        state.pop("center", None)
    else:
        state["center"] = center
    if name is None:
        state.pop("name", None)
    else:
        state["name"] = name


def remember_area(state, area):
    center = area.get("center")
    name = state.get("name") if center is not None and state.get("center") == list(center) else None
    remember_place(state, center, name)
    state["area"] = area


def place_choice(query, found):
    places = found["candidates"]
    if any("name_match" in place for place in places):
        exact = [place for place in places if place.get("name_match", {}).get("quality") == "exact"]
        return exact[0] if len(exact) == 1 else None
    if len(places) == 1:
        return places[0]
    exact = [place for place in places if search_key(place["name"]) == search_key(query)]
    places = exact or places
    settlements = [place for place in places if place["kind"] in {"city", "town", "village", "hamlet"}]
    if len(exact) == 1:
        return exact[0]
    if len(settlements) == 1 and not any(place["kind"] in {"road"} for place in exact):
        return settlements[0]
    return None


def public_result(status, answer, **extras):
    return {"status": status, "answer_ar": answer, "metrics": [], "features": [],
            "geometries": [], "citations": [], "trace": [], **extras}


def abc_answer(classification):
    labels = {"A": "أ", "B": "ب", "C": "ج", "unknown": "غير مصنّف",
              "conflict": "تداخل", "outside": "خارج نطاق المحافظة"}
    if classification["kind"] == "point":
        classes = "، ".join(labels[key] for key in classification["classes"])
        return {
            "classified": f"التصنيف الاستكشافي للنقطة: {classes}.",
            "boundary": f"تقع النقطة على حد المنطقة {classes}.",
            "shared_boundary": f"تقع النقطة على حد مشترك بين المناطق {classes}.",
            "conflict": f"تقع النقطة في تداخل مساحي بين المناطق {classes}.",
            "unknown": "النقطة داخل نطاق الدراسة ولا تغطيها أي من المناطق الثلاث.",
            "outside": "النقطة خارج حد المحافظة الاستكشافي.",
        }[classification["state"]]
    total = classification["total_area_m2"]
    shares = classification["shares"]
    lines = [f"المساحة الكلية للتحديد: {total:,.2f} م²."]
    lines.extend(f'{labels[key]}: {row["area_m2"]:,.2f} م² ({row["percent"]:.2f}%).'
                 for key, row in shares.items() if key in {"A", "B", "C"} or row["area_m2"])
    if touches := classification["touches_only"]:
        lines.append("ملامسة حد بلا مساحة مشتركة: " + "، ".join(labels[key] for key in touches) + ".")
    if classification["display_truncated"]:
        lines.append("أشكال العرض محدودة، والمساحات محسوبة من الهندسة الكاملة.")
    return "\n".join(lines)


def batch_features(batch):
    features, targets = [], {}
    for row in batch["rows"]:
        features.append({"type": "Feature", "geometry": row["origin"], "properties": {
            "id": row["source_id"], "name": row["source_name"], "kind": batch["source_set"]["selector"],
            "distance_m": row["distance_m"], "line": row["line"], "batch_source": True}})
        if row["target_id"] and row["target_id"] not in targets:
            targets[row["target_id"]] = {"type": "Feature", "geometry": row["target"], "properties": {
                "id": row["target_id"], "name": row["target_name"], "kind": batch["target_set"]["selector"],
                "batch_target": True}}
    source_ids = {row["source_id"] for row in batch["rows"]}
    features.extend(item for key, item in targets.items() if key not in source_ids)
    return features


def render(results, trace):
    answer = []
    table_lines = set()
    observations = []
    metrics = []
    features = []
    geometries = []
    citations = []
    seen = set()
    seen_counts = set()
    seen_observations = set()
    seen_geometries = set()
    coverage = []
    scope = {}
    page = None
    classification = None
    batch = None
    has_nearby = any(tool == "nearby_features" for tool, _ in results)
    for tool, result in results:
        if result["status"] not in {"ok", "partial"} and not (
                tool in {"nearby_features", "batch_nearest"} and result["status"] == "empty"):
            continue
        sources = list(result.get("sources", []))
        for observation in result.get("observations", []):
            identity = tuple(observation[key] for key in ("dataset", "code", "year", "series"))
            if identity in seen_observations:
                continue
            seen_observations.add(identity)
            line = (f'{observation["label"]}، {AR_SERIES[observation["series"]]} {observation["year"]}: '
                    f'{observation["value"]:,} شخص.')
            answer.append(line)
            table_lines.add(line)
            observations.append({field: observation[field] for field in ("label", "year", "series", "value", "unit")})
            sources.append({"title": observation["source"], "url": observation["url"],
                            "page": observation["page"], "dataset": observation["dataset"]})
        for passage in result.get("passages", []):
            answer.append(passage["excerpt"])
            sources.append(passage)
        if difference := result.get("difference"):
            answer.append(f'الفرق بين القيمة الثانية والأولى: {difference["value"]:+,} شخص.')
        if "area_dunum" in result:
            answer.append(f'المساحة بالدونم: {result["area_dunum"]:,.2f} دونم.')
        if tool == "classify_abc":
            answer.append(abc_answer(result["classification"]))
            classification = {key: result[key] for key in ("classification", "snapshot_sha256", "snapshot_utc",
                                                           "relations", "selection_revision", "measurement_srid")}
        if tool == "batch_nearest":
            batch = {key: value for key, value in result.items() if key not in {"sources", "coverage"}}
            answer.append(f'المصادر: {result["total_sources"]:,}. لها هدف: {result["matched_sources"]:,}. '
                          f'بلا هدف ضمن الحد: {result["unmatched_sources"]:,}. '
                          f'تغطية غير مكتملة: {result["partial_sources"]:,}.')
            answer.append(f'بعد التصفية: {result["filtered_total"]:,} نتيجة. حد البحث عن كل هدف '
                          f'{result["distance"]["max_distance_m"]:,} م.')
            features.extend(batch_features(batch))
        if tool == "nearby_features":
            total = result["total_matching_records"]
            scope.update(area=result["scope"], category=result["category"], radius_m=result["radius_m"])
            page = {key: result[key] for key in ("next_cursor", "query_key", "total_matching_records", "selection_revision")}
            page["total_results"] = result.get("total_results", total)
            page["result_unit"] = result.get("result_unit", "mapped_record")
            category_label = CATEGORIES[result["category"]]
            extent = "داخل المضلع" if result["search_mode"] == "within" else f'ضمن {result["radius_m"]:,} متر'
            if total:
                answer.append(f"{category_label} {extent}: {total:,} سجل مرسوم.")
                if page["result_unit"] == "establishment" and page["total_results"] < total:
                    answer.append(f"بعد ربط التكرارات المؤكدة: {page['total_results']:,} مجموعة. "
                                  "لتحليل كل سجل على حدة، أوقف الدمج من الإعدادات المتقدمة وأعد البحث.")
                answer.append(f"تعرض هذه الصفحة {len(result['features'])}.")
                if len(result["features"]) == 1 and result["features"][0]["properties"].get("line"):
                    geometries.append(result["features"][0]["properties"]["line"])
            else:
                answer.append(f"لم تظهر سجلات مرسومة لفئة {category_label} {extent}.")
        for row in result.get("metrics", []):
            if row["key"] == "mapped_records" and result.get("area"):
                count = (json.dumps(result["area"], sort_keys=True), result.get("category"), row["value"])
                if count in seen_counts:
                    continue
                seen_counts.add(count)
            metrics.append(row)
            value = f'{row["value"]:,}' if isinstance(row["value"], int) else f'{row["value"]:,.2f}'
            if row["key"] == "mapped_records" and result.get("category"):
                category = CATEGORIES[result["category"]]
                area = result.get("area") or {}
                where = "داخل المضلع" if area.get("kind") == "polygon" else (
                    f'ضمن {area["radius_m"]:,} متر من نقطة البحث' if area.get("kind") == "radius" else "داخل النطاق")
                line = (f"لم يُعثر على سجلات لفئة {category} {where}." if row["value"] == 0 else
                        f"{category} {where}: {value} على الخريطة.")
            else:
                line = f'{AR_METRICS[row["key"]]}: {value} {row["unit"]}.'
                table_lines.add(line)
            answer.append(line)
        if result.get("area"):
            scope["area"] = result["area"]
        if result.get("category"):
            scope["category"] = result["category"]
        for item in result.get("features", []):
            data = item["properties"]
            if tool == "nearest":
                name = data["name"] or "معلم بلا اسم في الخريطة"
                line = f'{name}: {data["distance_m"]:,.1f} م بخط مستقيم.'
                if not any("الأقرب من نقطة البحث" in item for item in answer):
                    answer.append(f'الأقرب من نقطة البحث هو {name}، على بعد {data["distance_m"]:,.1f} م بخط مستقيم.')
                answer.append(line)
                table_lines.add(line)
            features.append(item)
        for geometry in ([result["geometry"]] if result.get("geometry") else []) + result.get("geometries", []):
            identity = json.dumps(geometry, sort_keys=True)
            if identity not in seen_geometries:
                seen_geometries.add(identity)
                geometries.append(geometry)
        candidates = result.get("candidates", [])
        if len(candidates) == 1 and len(results) == 1:
            answer.append(f"ظهر موقع {candidates[0]['name']} على الخريطة.")
        for place in ([] if has_nearby else candidates):
            features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": place["center"]},
                             "properties": {field: place[field] for field in ("name", "id", "kind", "source_id")
                                            if field in place}})
        if result.get("place"):
            place = result["place"]
            features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": place["center"]},
                             "properties": {"name": place["name"], "id": place["id"]}})
            answer.append(f"المكان المحدد: {place['name']}.")
            scope["area"] = {"kind": "point", "center": place["center"]}
        if tool == "catalog_list":
            answer.extend(f'{row["title"]}. {row["coverage"]}' for row in result["datasets"])
            sources.extend(result["datasets"])
        if result.get("truncated"):
            coverage.append("تعرض الخريطة عينة محدودة؛ العدد محسوب على كامل التحديد.")
        if result.get("coverage"):
            coverage.append(result["coverage"])
        for item in sources:
            key = (item.get("url"), item.get("page"))
            if key not in seen:
                seen.add(key)
                citations.append({field: item[field] for field in ("title", "url", "page", "dataset", "publisher", "version")
                                  if field in item})
    if not answer and features and all(result["status"] == "ok" for _, result in results):
        answer.append("المواضع المطابقة ظاهرة على الخريطة.")
    if not answer and geometries and all(result["status"] == "ok" for _, result in results):
        answer.append("ظهر نطاق التحليل على الخريطة.")
    status = "ok" if results else "empty"
    for tool, result in results:
        if result["status"] != "ok":
            if tool in {"nearby_features", "batch_nearest"} and result["status"] == "empty":
                status = "empty"
                continue
            reason = result.get("message") or "لم تُرجع الأداة نتيجة مطابقة أو دليلًا كافيًا."
            status = "partial" if answer or features or geometries or result["status"] == "partial" else result["status"]
            label = TOOL_LABELS[tool]
            if result["status"] == "empty" and not answer and not geometries and not features:
                answer.append(reason)
            else:
                answer.append(f"نتيجة جزئية من {label}. {reason}" if result["status"] == "partial"
                              else f"لم يكتمل {label}. {reason}")
    if not answer:
        answer.append("لم أجد سجلات أو دليلًا مطابقًا ضمن المصادر المتاحة.")
    limitations = list(dict.fromkeys(coverage))
    return public_result(status, "\n".join([*answer, *limitations]), metrics=metrics,
                         summary_ar="\n".join(line for line in answer if line not in table_lines),
                         observations=observations, limitations=limitations,
                         features=features[:CONFIG["max_feature_rows_per_response"]],
                         geometries=geometries, citations=citations, trace=trace, scope=scope, page=page,
                         **({"abc": classification} if classification else {}),
                         **({"batch": batch} if batch else {}))


async def run_steps(session, plan, selected, state, deadline, *, allow_page=False, batch_parent=None,
                    merge_confirmed=False):
    refs = references(selected, state, allow_page=allow_page)
    events = []
    results = []
    next_state = dict(state)
    next_state.pop("nearby_page", None)
    resolved_selection = None
    for step in plan.steps:
        params = {}
        for key, value in step.args.items():
            if isinstance(value, str) and value.startswith("@"):
                ref = refs.get(value[1:])
                if ref is None:
                    return public_result("needs_clarification", "حدّد المكان أو النطاق على الخريطة أولًا.",
                                         trace=events), state
                params[key] = ref.value
            else:
                params[key] = value
        if step.tool == "nearby_features":
            if merge_confirmed and not allow_page and params.get("category") not in {"building", "road", "landuse"}:
                params.setdefault("result_unit", "establishment")
            raw_scope = params["scope"]
            scope = Area.model_validate(raw_scope) if isinstance(raw_scope, dict) else Area(kind="point", center=raw_scope)
            if scope.kind == "radius":
                params.setdefault("radius_m", scope.radius_m)
                scope = Area(kind="point", center=scope.center)
            params["scope"] = scope.model_dump(mode="json")
            params["selection_revision"] = next_state.get("selection_revision", 0)
        if step.tool in {"classify_abc", "batch_nearest"}:
            params["selection_revision"] = state.get("selection_revision", 0)
        if step.tool == "place_resolve" and params.get("feature_id") not in state.get("candidate_ids", []):
            return public_result("needs_clarification", "اختر مكانًا من نتائج هذه المحادثة.", trace=events), state
        started = time.monotonic()
        remaining = min(CONFIG["llm_request_timeout_s"], deadline - started)
        if remaining <= 0:
            return public_result("error", "انتهت مهلة الدور.", trace=events), state
        try:
            evidence.record("mcp_call", tool=step.tool, step=step.id, parameters=params)
            reply = await session.call_tool(step.tool, params, read_timeout_seconds=remaining)
            data = reply.structured_content
            if getattr(reply, "is_error", False):
                if any("validation error for" in getattr(block, "text", "") for block in reply.content):
                    data = {"status": "invalid_input", "message": "رفضت الأداة صيغة المدخلات. أعد صياغة الاسم أو التحديد."}
                else:
                    data = {"status": "error", "message": "أبلغت الأداة المحلية عن خطأ أثناء التنفيذ."}
        except (MCPError, AttributeError):
            data = None
        if not isinstance(data, dict) or not isinstance(data.get("status"), str):
            data = {"status": "error", "message": "تعذر تنفيذ الأداة عبر MCP."}
        if step.tool == "classify_abc" and data["status"] == "ok" and (
                data.get("selection_revision") != params["selection_revision"] or
                (data.get("classification") or {}).get("kind") != params["scope"]["kind"]):
            data = {"status": "error", "message": "لم يطابق التصنيف تحديد الخريطة الحالي."}
        if step.tool == "batch_nearest" and data["status"] in {"ok", "empty"}:
            descriptor = ("source_set", "target_set", "distance", "distance_filter", "selection_revision")
            if any(data.get(key) != params.get(key) for key in descriptor):
                data = {"status": "error", "message": "لم تطابق الأزواج تعريف المجموعتين أو التحديد الحالي."}
            else:
                previous = state.get("batch_active") or {}
                continuation = params.get("cursor") and data["query_key"] == previous.get("query_key")
                parent = previous.get("parent_result_id") if continuation else batch_parent
                data.update(result_id=previous["result_id"] if continuation else uuid4().hex, parent_result_id=parent)
                next_state["batch_active"] = {**{key: data[key] for key in descriptor},
                    "cursor": data["next_cursor"], "result_id": data["result_id"], "parent_result_id": parent,
                    "query_key": data["query_key"], "page_size": params.get("page_size", 30)}
        if step.tool == "nearby_features" and data["status"] in {"ok", "empty"}:
            mode = params.get("search_mode", "nearby")
            radius = params.get("radius_m", 1000) if mode == "nearby" else None
            if (data.get("scope"), data.get("category"), data.get("radius_m"), data.get("search_mode"),
                data.get("selection_revision")) != (params["scope"], params["category"], radius, mode,
                                                      params["selection_revision"]) or (
                    data.get("result_unit", "mapped_record") != params.get("result_unit", "mapped_record")):
                data = {"status": "error", "message": "لم تطابق نتيجة الأداة التحديد والفئة ونطاق البحث الحالي."}
            else:
                next_state["nearby_page"] = {
                    "scope": data["scope"], "cursor": data["next_cursor"], "radius_m": radius,
                    "params": {"category": data["category"], "radius_m": params.get("radius_m", 1000),
                               "search_mode": mode, "page_size": params.get("page_size", 30)},
                }
                if params.get("result_unit") == "establishment":
                    next_state["nearby_page"]["params"]["result_unit"] = "establishment"
                # Only reuse a source set if its full membership still matches the display.
                if data.get("total_results") != data["total_matching_records"]:
                    next_state.pop("batch_source", None)
                else:
                    next_state["batch_source"] = {"definition": batch_chat.previous_definition(data),
                                                  "result_id": data["query_key"]}
                area = data["scope"]
                if area["kind"] == "point" and radius is not None:
                    area = {"kind": "radius", "center": area["center"], "radius_m": radius}
                remember_area(next_state, area)
                next_state["category"] = data["category"]
        entry = {"tool": step.tool, "step": step.id, "status": data["status"],
                 "method": data.get("method"), "elapsed_ms": round((time.monotonic() - started) * 1000)}
        events.append(entry)
        evidence.record("mcp_result", tool=step.tool, step=step.id, result=data, elapsed_ms=entry["elapsed_ms"])
        results.append((step.tool, data))
        if data["status"] != "ok":
            break
        if selected and step.tool != "nearby_features" and any(isinstance(value, str) and value.startswith("@selected.")
                            for value in step.args.values()):
            remember_area(next_state, selected.model_dump(mode="json"))
            next_state.pop("candidate_ids", None)
        if step.tool == "place_search":
            consumes = any(f"@{step.id}.center" in following.args.values() for following in plan.steps)
            chosen = place_choice(params["query"], data)
            if chosen:
                refs[f"{step.id}.center"] = Reference("center", chosen["center"])
                if sum(item.tool == "place_search" for item in plan.steps) == 1 and (
                        len(plan.steps) == 1 or consumes):
                    revision = state.get("selection_revision", 0) + 1
                    if revision > 2**31 - 1:
                        return public_result("error", "بلغ التحديد حد التحديثات. ابدأ محادثة جديدة."), state
                    point = Area(kind="point", center=chosen["center"])
                    # Bind before pagination so the server signs the cursor for the new location.
                    next_state = bind_map_selection(next_state, point, revision)
                    resolved_selection = {"selection": next_state["map_selection"], "selection_revision": revision}
                remember_place(next_state, chosen["center"], chosen["name"])
                next_state["candidate_ids"] = [chosen["id"]]
                # Display the same resolved place that downstream tools use.
                results[-1] = (step.tool, {**data, "candidates": [chosen]})
            elif consumes or data["candidates"]:
                shown = render(results, events)
                message = ("وجدت عدة تطابقات. اختر المكان المقصود." if len(data["candidates"]) > 1
                           else "وجدت اسمًا قريبًا. أكّد المكان المقصود.")
                shown.update(status="needs_clarification", answer_ar=message, summary_ar=message,
                             candidates=data["candidates"])
                waiting = {**state, "candidate_ids": [row["id"] for row in data["candidates"]]}
                waiting.pop("nearby_page", None)
                return shown, waiting
        if data.get("place"):
            place = data["place"]
            refs[f"{step.id}.center"] = Reference("center", place["center"])
            remember_place(next_state, place["center"], place["name"])
            next_state.pop("candidate_ids", None)
        if data.get("area"):
            refs[f"{step.id}.area"] = Reference("area", data["area"])
            remember_area(next_state, data["area"])
        if data.get("category"):
            next_state["category"] = data["category"]
        if data.get("observations"):
            row = data["observations"][-1]
            next_state["stats"] = {key: row[key] for key in ("code", "label", "year", "series")}
    result = render(results, events)
    save = result["status"] == "ok" or result["status"] == "empty" and bool(result["page"] or result.get("batch"))
    if save and resolved_selection:
        result["resolved_selection"] = resolved_selection
        result["scope"].setdefault("area", resolved_selection["selection"])
    return result, next_state if save else state


async def turn(question, state, selected, model, think, candidate_id=None, *, shortcut=None, selection_revision=None,
               merge_confirmed=False):
    """Return a grounded error when the MCP SDK wraps a transport failure in task groups."""
    try:
        return await _turn(question, state, selected, model, think, candidate_id,
                           shortcut=shortcut, selection_revision=selection_revision, merge_confirmed=merge_confirmed)
    except ExceptionGroup as group:
        _, unexpected = group.split((MCPError, OSError, TimeoutError))
        if unexpected is not None:
            raise
        evidence.record("mcp_transport_failure")
        return public_result("error", "تعذّر الاتصال بأدوات التحليل المحلية."), state


async def _turn(question, state, selected, model, think, candidate_id=None, *, shortcut=None, selection_revision=None,
                merge_confirmed=False):
    deadline = time.monotonic() + CONFIG["turn_timeout_s"]
    try:
        state = bind_map_selection(state, selected, selection_revision)
    except ValueError:
        return public_result("needs_clarification", "تغيّر تحديد الخريطة. أرسل الطلب مع التحديد الحالي."), state
    direct_plan = None
    allow_page = bool(shortcut and shortcut.action in {"next_page", "next_batch_page"})
    if shortcut:
        try:
            direct_plan = shortcut_plan(shortcut, selected, state)
        except ValueError:
            message = ("هذه الصفحة تخص نتيجة سابقة. اطلب القائمة من التحديد الحالي." if allow_page else
                       "حدّد نقطة أو نطاقًا مناسبًا على الخريطة لاستخدام هذا الاختصار.")
            return public_result("needs_clarification", message), state
    normalized = search_key(question)
    document_only = bool(DOCUMENT_TOPIC.search(normalized) or PROJECT_TOPIC.search(normalized)
                         or DOCUMENT_REQUEST.search(normalized))
    abc_requested = bool(not shortcut and not candidate_id and not document_only and ABC_INTENT.search(normalized))
    batch_request = batch_chat.intent(normalized, state) if not (shortcut or candidate_id or document_only or abc_requested) else None
    prior_kind = (state.get("area") or {}).get("kind")
    if not shortcut and not candidate_id and (reason := unsupported_reason(
            normalized, (selected.kind if selected else prior_kind) in {"polygon", "radius"},
            exploratory_abc=abc_requested)):
        return public_result("unsupported", reason), state
    if abc_requested and (not selected or selected.kind not in {"point", "polygon"}):
        return public_result("needs_clarification", "حدّد نقطة أو ارسم مضلعًا للتصنيف الاستكشافي أ/ب/ج."), state
    try:
        distances = () if shortcut or candidate_id else stated_distances(question.translate(DIGITS))
    except ValueError:
        return public_result("invalid_input", "اكتب المسافة رقمًا واحدًا مع وحدته."), state
    if any(not (0 if batch_request else 1) <= value <= CONFIG["max_radius_m"] for value in distances):
        return public_result("unsupported", "اختر مسافة بين متر واحد و3000 متر لهذا التحليل."), state
    if any(value != int(value) for value in distances):
        return public_result("invalid_input", "اكتب المسافة بأمتار كاملة."), state
    categories = target_categories(normalized) if not (shortcut or candidate_id or abc_requested or batch_request) else set()
    if categories and ANALYSIS_INTENT.search(normalized) and (len(categories) > 1 or
            document_only or (re.search(r"\bمساح[ةه]\b", normalized) and
            (NEAR_INTENT.search(normalized) or COUNT_INTENT.search(normalized) or LIST_INTENT.search(normalized))) or
            (NEAR_INTENT.search(normalized) and COUNT_INTENT.search(normalized) and re.search(r"\bعدد\b", normalized))):
        return public_result("needs_clarification", "يتضمن الطلب أكثر من تحليل. حدّد عملية واحدة أو فئة واحدة حتى لا تُسقط أي نتيجة."), state
    requested = spatial_request(normalized, distances, selected, state) if not (shortcut or candidate_id or abc_requested or batch_request) else None
    statistical = statistics_comparison(normalized) if not (shortcut or candidate_id or abc_requested or batch_request) else None
    if statistical and statistical[1] == "mixed":
        return public_result("needs_clarification", "هل تريد المقارنة ضمن التعداد أم الإسقاطات السكانية؟ القيم من سلسلتين مختلفتين."), state
    comparison = None
    if not selected and 1 <= len(distances) <= 2 and re.search(r"\b(?:قارن\w*|مقارن\w*)\b", normalized):
        if len(categories) == 1 and re.search(r"\b(?:حول|النطاق)\b", normalized):
            comparison = next(iter(categories)), tuple(int(n) for n in (distances if len(distances) == 2 else distances * 2))
    if requested and requested.operation != "nearest" and re.search(r"\b(?:المضلع|مضلع)\b", normalized):
        if (selected.kind if selected else prior_kind) != "polygon":
            return public_result("needs_clarification", "ارسم مضلعًا وأغلقه لأحسب النتيجة داخله."), state
    if requested and requested.operation == "count" and not requested.named_anchor and distances and (
            selected.kind if selected else prior_kind) == "polygon":
        return public_result("needs_clarification", "هل تريد العد داخل المضلع أم عرض الخدمات ضمن مسافة منه؟"), state
    if requested and not requested.reference and not requested.named_anchor:
        return public_result("needs_clarification", "حدّد المكان على الخريطة أو اذكر اسمه في السؤال."), state
    if requested and not selected and not requested.named_anchor and CURRENT_MAP.search(normalized):
        return public_result("needs_clarification", "أعد تحديد النقطة أو المضلع الحالي على الخريطة."), state
    if not categories and not shortcut and not candidate_id and re.search(r"\b(?:ال)?خدمات\b", normalized) and (
            NEAR_INTENT.search(normalized) or VICINITY_INTENT.search(normalized)):
        return public_result("needs_clarification", "ما فئة الخدمات التي تريد عرضها؟ مثل الصيدليات أو المدارس أو المتاجر."), state
    selected_metrics = ()
    if not abc_requested and selected and selected.kind != "point" and not re.search(r"اقرب|عدد|قارن|مقارنة|سكان", normalized):
        selected_metrics = tuple(metric for metric, pattern in (
            ("area", r"مساحة"), ("length", r"طول.{0,35}(?:الطرق|الشوارع|الطريق)"),
        ) if re.search(pattern, normalized))
    identity = evidence.case.get()
    env = {"GEOMIND_EVIDENCE": "1", "GEOMIND_EVIDENCE_CASE": identity} if identity else None
    settings = StdioServerParameters(command=sys.executable, args=["-B", "-m", "app.mcp_tools"], cwd=str(ROOT), env=env)
    VAR.mkdir(exist_ok=True)
    batch_parent = None
    if shortcut and shortcut.action == "batch_filter":
        batch_parent = state["batch_active"]["result_id"]
    if shortcut and shortcut.action == "batch_start" and shortcut.batch_start.source_selector is None:
        batch_parent = state["batch_source"]["result_id"]
    with (VAR / "core-mcp.stderr").open("a", encoding="utf-8") as errors:
        async with stdio_client(settings, errlog=errors) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=CONFIG["llm_request_timeout_s"]) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                if not abc_requested and not (shortcut and shortcut.action == "abc"):
                    tools = [tool for tool in tools if tool.name != "classify_abc"]
                if not batch_request and not (shortcut and shortcut.action in {"batch_start", "batch_filter", "next_batch_page"}):
                    tools = [tool for tool in tools if tool.name != "batch_nearest"]
                if candidate_id is None and direct_plan is None:
                    if document_only:
                        tools = [tool for tool in tools if tool.name == "document_search"]
                    elif abc_requested:
                        tools = [tool for tool in tools if tool.name == "classify_abc"]
                    elif batch_request:
                        tools = [tool for tool in tools if tool.name == "batch_nearest"]
                    elif not requested and not comparison and not statistical and named_lookup_intent(normalized):
                        tools = [tool for tool in tools if tool.name == "place_search"]
                registered = {tool.name: tool for tool in tools}
                if direct_plan:
                    plan = direct_plan
                    validate_plan(plan, registered, inputs=references(selected, state, allow_page=allow_page),
                                  allow_cursor=allow_page)
                    evidence.record("validation", status="accepted", execution="shortcut",
                                    tools=[step.tool for step in plan.steps])
                elif candidate_id:
                    if candidate_id not in state.get("candidate_ids", []):
                        return public_result("needs_clarification", "اختر مكانًا من هذه المحادثة."), state
                    plan = Plan(mode="execute", steps=[Step(id="s1", tool="place_resolve",
                                                           args={"feature_id": candidate_id})])
                else:
                    repair = None
                    for _ in range(CONFIG["max_replans"] + 1):
                        try:
                            if batch_request:
                                bound = batch_chat.explicit_decision(normalized, distances, state, batch_request,
                                                                      requested_categories)
                                proposal = await asyncio.to_thread(batch_chat.model_decision, question, selected, state,
                                                                   model, think, deadline, repair, bound)
                                compiled = batch_chat.compile_request(proposal, normalized, distances, selected, state,
                                                                      batch_request, requested_categories)
                                if compiled is None:
                                    plan = Plan(mode="clarify", steps=[])
                                else:
                                    args, batch_parent = compiled
                                    plan = Plan(mode="execute", steps=[Step(id="s1", tool="batch_nearest", args=args)])
                            else:
                                plan = await asyncio.to_thread(model_plan, question.translate(DIGITS),
                                                           {} if document_only else state,
                                                           None if document_only else selected,
                                                           tools, model, think, deadline, repair, selected_metrics,
                                                           None if document_only else requested,
                                                           None if document_only else comparison,
                                                           None if document_only else statistical)
                            for step in plan.steps:
                                if step.tool == "document_search":
                                    step.args["query"] = question
                            validate_plan(plan, registered, distances, references(selected, state))
                            validate_statistics_series(plan, normalized)
                            validate_outcome(plan, None if document_only else requested)
                            evidence.record("validation", status="accepted", execution="model",
                                            tools=[step.tool for step in plan.steps])
                            break
                        except ModelUnavailable as exc:
                            return public_result(exc.status, str(exc)), state
                        except (ValueError, ValidationError, KeyError) as exc:
                            repair = str(exc)
                            evidence.record("validation", status="rejected", reason=repair[:300])
                    else:
                        if requested and not requested.reference:
                            prompt = ("حدّد نقطة أو اذكر اسم المكان الذي يبدأ منه البحث." if
                                      requested.operation == "nearest" or distances else
                                      "ارسم مضلعًا أو حدّد دائرة على الخريطة لإجراء البحث داخلها.")
                            return public_result("needs_clarification", prompt), state
                        return public_result("invalid_plan", "تعذّر تحديد التحليل المطلوب. اطرح سؤالًا واحدًا وحدّد المكان والفئة."), state
                if plan.mode != "execute":
                    if plan.mode == "clarify":
                        return public_result("needs_clarification", "حدّد اسم المكان أو نوع التحليل أو المصدر المطلوب."), state
                    return public_result("unsupported", "الطلب خارج العمليات أو المصادر المدعومة في العرض المحلي."), state
                result, next_state = await run_steps(session, plan, selected, state, deadline, allow_page=allow_page,
                                                     batch_parent=batch_parent, merge_confirmed=merge_confirmed)
                result["execution"] = "shortcut" if direct_plan else "candidate" if candidate_id else "model"
                return result, next_state
