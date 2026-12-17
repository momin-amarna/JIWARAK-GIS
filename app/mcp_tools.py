"""Local MCP tools."""

from typing import Annotated, Any, Literal

import psycopg
from mcp.server.mcpserver import MCPServer
from pydantic import Field

from app import abc_zones, batch_nearest as pairing, geo
from app.core import Area, Category, Coord, FeatureRef, NearbyCursor, PageSize, Radius, ResultUnit, SearchMode, SelectionRevision
from app.rag import find_passages
from app.taxonomy import PlaceKind

server = MCPServer("palestine-geomind-core", version="0.1")
Text = Annotated[str, Field(min_length=2, max_length=140)]
Question = Annotated[str, Field(min_length=2, max_length=500)]
Year = Annotated[int, Field(strict=True, ge=2017, le=2026)]
Envelope = dict[str, Any]


def execute(operation, *args):
    try:
        return operation(*args)
    except geo.OutsideCoverage as exc:
        return {"status": "unsupported", "message": str(exc)}
    except ValueError:
        return {"status": "invalid_input", "message": "معاملات التحليل غير صالحة. تحقق من الاسم أو نطاق التحديد."}
    except (psycopg.Error, OSError):
        return {"status": "error", "message": "مصدر البيانات المحلي غير متاح حاليًا."}


@server.tool()
def catalog_list() -> Envelope:
    """List local datasets, rights, coverage and selectors."""
    return execute(geo.catalog)


@server.tool()
def place_search(query: Text, kind: PlaceKind = "any") -> Envelope:
    """Find named geographic candidates. Query is the exact named place or road mention."""
    return execute(geo.place_search, query, kind)


@server.tool()
def place_resolve(feature_id: FeatureRef) -> Envelope:
    """Resolve one explicitly selected candidate to a WGS84 representative point."""
    return execute(geo.resolve_place, feature_id)


@server.tool()
def make_buffer(center: Coord, radius_m: Radius) -> Envelope:
    """Create a bounded circle around a WGS84 point. Uses a projected buffer in metres."""
    return execute(geo.buffer, center, radius_m)


@server.tool()
def feature_search(area: Area, category: Category) -> Envelope:
    """Return a bounded map sample and a complete mapped-record count within a circle or polygon."""
    return execute(geo.feature_selection, area, category)


@server.tool()
def nearby_features(scope: Area, category: Category, radius_m: Radius = 1000, page_size: PageSize = 30,
                    cursor: NearbyCursor | None = None, selection_revision: SelectionRevision = 0,
                    search_mode: SearchMode = "nearby", result_unit: ResultUnit = "mapped_record") -> Envelope:
    """Page exact mapped records or collapse reviewed establishment links before paging."""
    return execute(geo.nearby_features, scope, category, radius_m, page_size, cursor, selection_revision, search_mode, result_unit)


@server.tool()
def nearest(center: Coord, category: Category, max_distance_m: Radius = 3000) -> Envelope:
    """Find closest mapped features by straight-line distance in metres within the bounded radius."""
    return execute(geo.nearest, center, category, max_distance_m)


@server.tool()
def classify_abc(scope: Area, selection_revision: SelectionRevision = 0) -> Envelope:
    """Classify the current point or polygon with the qualified exploratory OSM A/B/C snapshot."""
    return execute(abc_zones.classify, scope, selection_revision)


@server.tool()
def batch_nearest(source_set: pairing.FeatureSetSpec, target_set: pairing.FeatureSetSpec,
                  distance: pairing.DistanceSpec, distance_filter: pairing.DistanceFilter | None = None,
                  page_size: PageSize = 30, cursor: pairing.BatchCursor | None = None,
                  selection_revision: SelectionRevision = 0) -> Envelope:
    """Pair every mapped source record in a complete set with the nearest eligible target."""
    return execute(pairing.batch_nearest, source_set, target_set, distance, distance_filter,
                   page_size, cursor, selection_revision)


@server.tool()
def straight_distance(a: Coord, b: Coord) -> Envelope:
    """Measure straight-line distance in metres between two WGS84 representative points."""
    return execute(geo.point_distance, a, b)


@server.tool()
def measure(area: Area, metric: Literal["count", "length", "area"], category: Category | None = None) -> Envelope:
    """Count mapped records, measure area in square metres or clip and sum road length in metres."""
    return execute(geo.measure, area, metric, category)


@server.tool()
def spatial_compare(first: Area, second: Area, category: Category) -> Envelope:
    """Compare complete mapped-record counts for the same selector in two bounded areas."""
    left = execute(geo.measure, first, "count", category)
    right = execute(geo.measure, second, "count", category)
    if left["status"] != "ok":
        return left
    if right["status"] != "ok":
        return right
    for result, label in ((left, "first_area"), (right, "second_area")):
        result["metrics"][0]["key"] = label
    return {"status": "ok", "metrics": [*left["metrics"], *right["metrics"]],
            "category": category, "geometries": [left["geometry"], right["geometry"]],
            "method": left["method"], **geo.source()}


@server.tool()
def statistics_lookup(location: Text, year: Year, series: Literal["census", "projection"]) -> Envelope:
    """Get a published population for one original geography and a single explicit series/year."""
    return execute(geo.statistics, location, year, series)


@server.tool()
def statistics_compare(location_a: Text, year_a: Year, location_b: Text, year_b: Year,
                       series: Literal["census", "projection"]) -> Envelope:
    """Compare two population observations within the same published series; no spatial allocation."""
    left = execute(geo.statistics, location_a, year_a, series)
    right = execute(geo.statistics, location_b, year_b, series)
    if left["status"] != "ok":
        return left
    if right["status"] != "ok":
        return right
    return {"status": "ok", "observations": [*left["observations"], *right["observations"]],
            "difference": {"value": right["observations"][0]["value"] - left["observations"][0]["value"],
                           "unit": "شخص", "direction": "second_minus_first"},
            "method": "مقارنة قيم منشورة من السلسلة نفسها"}


@server.tool()
def document_search(query: Question) -> Envelope:
    """Retrieve reviewed local census, land registration and planning passages with physical PDF pages."""
    return execute(find_passages, query)


if __name__ == "__main__":
    server.run(transport="stdio")
