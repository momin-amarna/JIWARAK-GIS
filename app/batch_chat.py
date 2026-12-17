"""Arabic planning for nearest-feature pairs."""

from collections import Counter
import json
import re
from typing import Literal

from app import evidence
from app.batch_nearest import DistanceFilter, DistanceSpec, FeatureSetSpec, OSM_SNAPSHOT
from app.core import Area, CATEGORIES, Category, CONFIG, Contract, PageSize, Radius
from app.local_model import call


EACH = re.compile(r"\b(?:لكل|كل واحد من|لكل سجل من)\b")
NEAREST = re.compile(r"\b[وفب]?(?:ال)?اقرب\b")
PREVIOUS = re.compile(r"\b(?:المجموع[ةه] السابق[ةه]|القائم[ةه] السابق[ةه]|النتائج السابق[ةه]|المجموع[ةه] الحالي[ةه])\b")
FILTER_CHANGE = re.compile(r"\b(?:صفي|صف|تصفية|عتب[ةه]|شرط المساف[ةه]|حد التصفي[ةه]|غير التصفية|الازواج)\b")
OPERATORS = (
    ("lte", r"لا (?:تزيد|تتجاوز)|على الاكثر"),
    ("gte", r"لا (?:تقل|تنخفض)|على الاقل"),
    ("gt", r"تزيد(?: مسافت\w+)? (?:عن|على)|تتجاوز|اكثر من|اكبر من|ابعد من|فوق"),
    ("lt", r"تقل(?: مسافت\w+)? عن|اقل من|ادنى من|تحت"),
    ("eq", r"تساوي|يساوي"),
    ("between", r"بين .+ و"),
)


class BatchDecision(Contract):
    mode: Literal["current", "previous", "filter", "clarify"]
    source_selector: Category | None = None
    target_selector: Category | None = None
    source_radius_m: Radius | None = None
    target_limit_m: Radius | None = None
    distance_filter: DistanceFilter | None = None


class BatchToolChoice(Contract):
    tool: Literal["batch_nearest", "clarify"]


class BatchStart(Contract):
    """Explicit UI selectors, or the last complete set in this conversation."""

    source_selector: Category | None = None
    source_radius_m: Radius | None = None
    target_selector: Category
    target_limit_m: Radius = 1000
    page_size: PageSize = 30
    distance_filter: DistanceFilter | None = None


def new_source(selected, selector, radius):
    if not selected or not selector:
        raise ValueError("Choose a source selector and a valid map selection")
    scope = Area(kind="point", center=selected.center) if selected.kind == "radius" else selected
    radius = radius or selected.radius_m or (1000 if scope.kind == "point" else None)
    return FeatureSetSpec(selector=selector, snapshot_id=OSM_SNAPSHOT, scope=scope, radius_m=radius).model_dump(mode="json")


def explicit_start(request, selected, state):
    prior = state.get("batch_source") or {}
    if request.source_selector is None:
        if not prior or request.source_radius_m is not None:
            raise ValueError("No complete prior set, or its radius was changed")
        source_set = prior["definition"]
    else:
        source_set = new_source(selected, request.source_selector, request.source_radius_m)
    return {"source_set": source_set,
            "target_set": FeatureSetSpec(selector=request.target_selector, snapshot_id=OSM_SNAPSHOT).model_dump(mode="json"),
            "distance": DistanceSpec(max_distance_m=request.target_limit_m).model_dump(mode="json"),
            "distance_filter": request.distance_filter.model_dump(mode="json") if request.distance_filter else None,
            "page_size": request.page_size}


def intent(normalized, state):
    if EACH.search(normalized) and NEAREST.search(normalized):
        return "pair"
    if state.get("batch_active") and FILTER_CHANGE.search(normalized):
        return "filter"
    return None


def roles(normalized, categories):
    each, nearest = EACH.search(normalized), NEAREST.search(normalized)
    if not each or not nearest:
        return set(), set()
    if each.start() < nearest.start():
        return categories(normalized[each.end():nearest.start()]), categories(normalized[nearest.end():])
    return categories(normalized[each.end():]), categories(normalized[nearest.end():each.start()])


def comparison(normalized):
    for key, pattern in OPERATORS:
        if match := re.search(r"\b(?:" + pattern + r")\b", normalized):
            return key, match.start()
    return None, None


def explicit_decision(normalized, distances, state, expected, categories):
    """Bind only explicit roles and unambiguous distance clauses before offering the tool."""
    operator, operator_at = comparison(normalized)
    if expected == "filter":
        previous = (state["batch_active"].get("distance_filter") or {}).get("operator")
        operator = operator or previous
        needed = 2 if operator == "between" else 1
        if operator and len(distances) == needed:
            return BatchDecision(mode="filter", distance_filter=DistanceFilter(
                operator=operator, distance_m=distances[0], end_m=distances[1] if needed == 2 else None))
        return None
    source, target = roles(normalized, categories)
    if len(source) > 1 or len(target) != 1:
        return None
    mode = "previous" if PREVIOUS.search(normalized) else "current"
    if mode == "previous" and not state.get("batch_source"):
        return None
    if mode == "current" and not source:
        return None
    if not FILTER_CHANGE.search(normalized):
        operator = None
    remainder = distances
    distance_filter = None
    if operator:
        nearest = NEAREST.search(normalized)
        count = 2 if operator == "between" else 1
        if not nearest or operator_at <= nearest.start() or len(distances) < count:
            return None
        suffix = normalized[operator_at:]
        units = re.findall(r"\b(?:متر|امتار|كم|كيلومتر|كيلو متر|م)\b", suffix)
        if len(units) != count:
            return None
        tail = distances[-count:]
        distance_filter = DistanceFilter(operator=operator, distance_m=tail[0], end_m=tail[1] if count == 2 else None)
        remainder = distances[:-count]
    if len(remainder) > 1:
        return None
    remaining = int(remainder[0]) if remainder else None
    if mode == "current" and remaining is not None:
        nearest = NEAREST.search(normalized)
        unit = re.search(r"\b(?:متر|امتار|كم|كيلومتر|كيلو متر|م)\b", normalized)
        if not nearest or not unit:
            return None
        source_radius = remaining if unit.start() < nearest.start() else None
    else:
        source_radius = None
    return BatchDecision(mode=mode, source_selector=next(iter(source), None), target_selector=next(iter(target)),
                         source_radius_m=source_radius, target_limit_m=remaining if source_radius is None else None,
                         distance_filter=distance_filter)


def model_decision(question, selected, state, model, think, deadline, repair, bound=None):
    current = state.get("batch_active") or {}
    prior = state.get("batch_source") or {}
    policy = (
        "Extract a typed GIS request in Arabic. For per-source nearest pairing return current when the source "
        "is defined by the current map selection, or previous when reusing an existing complete search set. "
        "For changing only the distance filter on the existing batch return filter. Clarify if unclear. "
        "Extract source and target categories in their respective roles and use integer metres for radii. "
        "Keep the source radius, per-source target limit and comparison filter separate. "
        "For an omitted radius or filter return null. For a filter retain the stated operator and threshold. "
        "The available operators are lt (<), lte (<=), gt (>), gte (>=), eq (=), between (closed range). "
        "Do not invent a source, target, radius or filter. Categories: " + ", ".join(CATEGORIES)
    )
    if repair:
        policy += " Correct the previous output: " + repair[:150]
    context = {"question": question, "map_selection": selected.kind if selected else None,
               "previous_complete_source": (prior.get("definition") or {}).get("selector"),
               "active_batch_filter": current.get("distance_filter"),
               "has_active_batch": bool(current)}
    schema = BatchDecision.model_json_schema()
    if bound is not None:
        schema = BatchToolChoice.model_json_schema()
        policy = ("Choose the registered tool batch_nearest if the Arabic question asks for one closest target "
                  "per source record or for a filter on this paired result. The supplied scope and quantities "
                  "are prevalidated; do not change them. Choose clarify when the operation is unclear.")
        context["validated_operation"] = bound.model_dump(mode="json")
        if repair:
            policy += " Correct the previous choice: " + repair[:120]
    result = call(model, "/api/chat", {
        "stream": False, "think": think, "format": schema,
        "options": {"num_ctx": CONFIG["llm_context_tokens"], "num_predict": 80 if bound else 250,
                    "temperature": 0, "seed": 42},
        "messages": [{"role": "system", "content": policy}, {"role": "user", "content": json.dumps(context, ensure_ascii=False)}],
    }, deadline)
    if not result.get("done") or result.get("done_reason") != "stop":
        raise ValueError("The model did not finish a bounded batch plan")
    content = result["message"]["content"]
    if bound is not None:
        choice = BatchToolChoice.model_validate_json(content)
        decision = bound if choice.tool == "batch_nearest" else BatchDecision(mode="clarify")
    else:
        decision = BatchDecision.model_validate_json(content)
    evidence.record("planner_output", selected_tool="batch_nearest" if decision.mode != "clarify" else None,
                    selected_category=decision.target_selector, thinking=think)
    return decision


def check_filter(normalized, selection, prior, *, follow_up=False):
    expected, _ = comparison(normalized) if follow_up or FILTER_CHANGE.search(normalized) else (None, None)
    if expected is None and prior:
        expected = prior["operator"]
    if selection and selection.operator != expected:
        raise ValueError("Use the stated comparison operator or keep the existing one")
    if not selection and expected:
        raise ValueError("Include the explicitly requested distance filter")


def compile_request(decision, normalized, distances, selected, state, expected, categories):
    if decision.mode == "clarify":
        return None
    active, previous = state.get("batch_active") or {}, state.get("batch_source") or {}
    explicit = []
    parent = None
    selector = decision.distance_filter
    if selector:
        explicit.append(selector.distance_m)
        if selector.end_m is not None:
            explicit.append(selector.end_m)
    if expected == "filter":
        if decision.mode != "filter" or not active or not selector or any((
                decision.source_selector, decision.target_selector, decision.source_radius_m, decision.target_limit_m)):
            raise ValueError("Change only the filter on the active complete batch")
        check_filter(normalized, selector, active.get("distance_filter"), follow_up=True)
        source_set, target_set, distance = (active[key] for key in ("source_set", "target_set", "distance"))
        parent = active["result_id"]
    else:
        if decision.mode not in {"previous", "current"} or not decision.target_selector:
            raise ValueError("Choose the source and target for the required batch")
        source_role, target_role = roles(normalized, categories)
        if len(source_role) > 1 or len(target_role) != 1 or decision.target_selector not in target_role:
            raise ValueError("Preserve the selectors on each side of 'nearest for every'")
        if PREVIOUS.search(normalized) and decision.mode != "previous":
            raise ValueError("Reuse the explicitly named previous complete set")
        if decision.mode == "previous":
            if not previous or decision.source_radius_m is not None:
                raise ValueError("The previous full selector is missing or was redefined")
            source_set = previous["definition"]
            parent = previous["result_id"]
            if decision.source_selector not in (None, source_set["selector"]):
                raise ValueError("Keep the previous source selector")
        else:
            if decision.source_radius_m is not None:
                explicit.append(decision.source_radius_m)
            source_set = new_source(selected, decision.source_selector, decision.source_radius_m)
        if source_role and source_set["selector"] not in source_role:
            raise ValueError("Use the stated source selector")
        if decision.target_limit_m is not None:
            explicit.append(decision.target_limit_m)
        check_filter(normalized, selector, None)
        target_set = FeatureSetSpec(selector=decision.target_selector, snapshot_id=OSM_SNAPSHOT).model_dump(mode="json")
        distance = DistanceSpec(max_distance_m=decision.target_limit_m or 1000).model_dump(mode="json")
    if Counter(explicit) != Counter(distances):
        raise ValueError("Keep every stated distance separate and in metres")
    return {"source_set": source_set, "target_set": target_set, "distance": distance,
            "distance_filter": selector.model_dump(mode="json") if selector else None, "page_size": 30}, parent


def previous_definition(result):
    return FeatureSetSpec(selector=result["category"], scope=result["scope"], radius_m=result["radius_m"],
                          snapshot_id=result["snapshot_sha256"]).model_dump(mode="json")
