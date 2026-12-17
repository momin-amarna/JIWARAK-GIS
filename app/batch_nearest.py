"""Pair every feature in a complete bounded selector with its exact nearest target."""

import hashlib
import json
from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.core import Area, Category, CONFIG, Contract, DATASET, DEMO_BBOX, FeatureRef, PageSize, Radius, SelectionRevision
from app.geo import COVERAGE_SQL, OSM_SNAPSHOT, OutsideCoverage, area_wkb, read, source
from app.taxonomy import category_filter


Snapshot = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Representation = Literal["representative_point", "feature_geometry"]
Metres = Annotated[float, Field(ge=0, le=CONFIG["max_radius_m"], strict=True)]
GEOMETRY_CATEGORIES = {"road", "landuse"}
MAX_SOURCES = 150
MAX_TARGETS_PER_SOURCE = 2500


class FeatureSetSpec(Contract):
    """Complete selector; a point plus radius uses exact metric neighborhood membership."""

    dataset_id: Literal["osm_geo_core"] = DATASET
    snapshot_id: Snapshot
    selector: Category
    scope: Area | None = None
    radius_m: Radius | None = None

    @model_validator(mode="after")
    def check_scope(self):
        if self.scope is None and self.radius_m is not None:
            raise ValueError("A radius needs an anchor")
        if self.scope and (self.scope.kind == "radius" or self.scope.kind == "point" and self.radius_m is None):
            raise ValueError("Use a point and explicit radius, or a polygon")
        return self


class DistanceSpec(Contract):
    max_distance_m: Radius
    source_representation: Representation | None = None
    target_representation: Representation | None = None
    exclude_same_identity: bool = True


class DistanceFilter(Contract):
    operator: Literal["lt", "lte", "gt", "gte", "eq", "between"]
    distance_m: Metres
    end_m: Metres | None = None

    @model_validator(mode="after")
    def check_range(self):
        if self.operator == "between":
            if self.end_m is None or self.end_m < self.distance_m:
                raise ValueError("Expected an ordered closed range")
        elif self.end_m is not None:
            raise ValueError("Only a range takes a second bound")
        return self


class BatchCursor(Contract):
    query_key: Snapshot
    feature_id: FeatureRef


def default_representation(selector):
    return "feature_geometry" if selector in GEOMETRY_CATEGORIES else "representative_point"


def represented(alias, representation):
    geom = f"{alias}.geom_m"
    return geom if representation == "feature_geometry" else f"ST_PointOnSurface({geom})"


def set_predicate(spec, anchor):
    category, values = category_filter(spec.selector)
    if not spec.scope:
        return category, values
    geom = represented("f", default_representation(spec.selector))
    if spec.radius_m is not None:
        if spec.scope.kind == "polygon":
            geom = "f.geom_m"  # A nearby polygon list uses shortest geometry-to-polygon distance.
        return (f"({category}) AND ST_DWithin(f.geom_m,{anchor},%s) AND ST_DWithin({geom},{anchor},%s)",
                (*values, spec.radius_m, spec.radius_m))
    coverage = f"ST_Intersects(f.geom_m,{anchor})" if spec.selector in GEOMETRY_CATEGORIES else f"ST_Covers({anchor},{geom})"
    return f"({category}) AND f.geom_m && {anchor} AND {coverage}", values


def checked_scope(spec, cursor):
    if spec.scope is None:
        return None
    shape = area_wkb(spec.scope, cursor)
    covered = cursor.execute(f"""
        WITH cov AS ({COVERAGE_SQL}), scope AS (SELECT ST_GeomFromWKB(%s,32636) AS g)
        SELECT ST_Covers(ST_Transform(cov.geom,32636),scope.g) AND
               ST_Distance(ST_Boundary(ST_Transform(cov.geom,32636)),scope.g) >= %s AS valid
        FROM cov,scope
        """, (*DEMO_BBOX, shape, spec.radius_m or 0)).fetchone()
    if not covered or not covered["valid"]:
        raise OutsideCoverage("يتجاوز تعريف المجموعة حدود البيانات المحققة. اختر نطاقًا أصغر.")
    return shape


def filter_predicate(selection):
    if selection is None:
        return "TRUE", ()
    if selection.operator == "between":
        return "row_status='matched' AND distance_m BETWEEN %s AND %s", (selection.distance_m, selection.end_m)
    operator = {"lt": "<", "lte": "<=", "gt": ">", "gte": ">=", "eq": "="}[selection.operator]
    return f"row_status='matched' AND distance_m {operator} %s", (selection.distance_m,)


def descriptor_key(source_set, target_set, distance, selection, revision):
    payload = [1, source_set.model_dump(mode="json"), target_set.model_dump(mode="json"),
               distance.model_dump(mode="json"), selection.model_dump(mode="json") if selection else None, revision]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def pair_query(source_sql, target_sql, source_geom, target_geom, filter_sql):
    return f"""
        WITH fields AS (SELECT ST_GeomFromWKB(%s::bytea,32636) AS source_anchor,
                ST_GeomFromWKB(%s::bytea,32636) AS target_anchor,%s::double precision AS lim,
                %s::boolean AS exclude_same),
        scope_wgs AS MATERIALIZED ({COVERAGE_SQL}),
        coverage AS MATERIALIZED (SELECT
            ST_Transform(geom,32636) AS geom,ST_Boundary(ST_Transform(geom,32636)) AS edge FROM scope_wgs),
        source_rows AS MATERIALIZED (
            SELECT f.feature_id AS source_id,f.source_type AS source_object_type,f.source_id AS source_object_id,
                   f.original_name AS source_name,{source_geom} AS source_geom
            FROM geo.feature f,fields q WHERE {source_sql} LIMIT %s
        ),
        admitted AS (SELECT count(*) AS source_count FROM source_rows),
        source_coverage AS MATERIALIZED (
            SELECT s.*, (q.target_anchor IS NOT NULL OR
                   (ST_Covers(c.geom,s.source_geom) AND ST_Distance(c.edge,s.source_geom)>=q.lim)) AS complete
            FROM source_rows s,coverage c,fields q,admitted a WHERE a.source_count<=%s
        ),
        pairs AS MATERIALIZED (
            SELECT s.*,t.*,CASE WHEN NOT s.complete THEN 'partial_coverage'
                    WHEN t.target_id IS NULL THEN 'unmatched_within_limit' ELSE 'matched' END AS row_status
            FROM source_coverage s CROSS JOIN fields q LEFT JOIN LATERAL (
                WITH targets AS MATERIALIZED (
                    SELECT f.feature_id AS target_id,f.source_type AS target_object_type,
                           f.source_id AS target_object_id,f.original_name AS target_name,{target_geom} AS target_geom
                    FROM geo.feature f
                    WHERE s.complete AND ST_DWithin(f.geom_m,s.source_geom,q.lim)
                      AND ST_DWithin({target_geom},s.source_geom,q.lim)
                      AND (NOT q.exclude_same OR (f.feature_id<>s.source_id AND
                           (f.source_id IS NULL OR s.source_object_id IS NULL OR
                            (f.source_type,f.source_id) IS DISTINCT FROM (s.source_object_type,s.source_object_id))))
                      AND ({target_sql}) LIMIT %s
                )
                SELECT targets.*,count(*) OVER() AS candidate_count,ST_Distance(s.source_geom,target_geom) AS distance_m
                FROM targets ORDER BY distance_m,target_object_type COLLATE "C",target_object_id COLLATE "C",
                     target_id COLLATE "C" LIMIT 1
            ) t ON TRUE
        ),
        filtered AS MATERIALIZED (SELECT * FROM pairs WHERE {filter_sql}),
        totals AS (SELECT count(*) FILTER (WHERE row_status='matched') AS matched,
                          count(*) FILTER (WHERE row_status='unmatched_within_limit') AS unmatched,
                          count(*) FILTER (WHERE row_status='partial_coverage') AS partial,
                          coalesce(max(candidate_count),0) AS largest_target_set FROM pairs),
        page AS (SELECT * FROM filtered WHERE (%s::text IS NULL OR source_id COLLATE "C"> %s::text)
                 ORDER BY source_id COLLATE "C" LIMIT %s)
        SELECT admitted.source_count,totals.*,(SELECT count(*) FROM filtered) AS filtered_total,
               (%s::text IS NULL OR EXISTS(SELECT 1 FROM filtered WHERE source_id=%s::text)) AS valid_cursor,
               p.source_id,p.source_object_type,p.source_object_id,p.source_name,p.target_id,p.target_object_type,
               p.target_object_id,p.target_name,p.distance_m,p.row_status,
               ST_AsGeoJSON(ST_Transform(coalesce(ST_StartPoint(segment.g), ST_PointOnSurface(p.source_geom)),4326),8)::json AS origin,
               ST_AsGeoJSON(ST_Transform(ST_EndPoint(segment.g),4326),8)::json AS target,
               ST_AsGeoJSON(ST_Transform(segment.g,4326),8)::json AS line
        FROM totals,admitted LEFT JOIN page p ON TRUE
        LEFT JOIN LATERAL (SELECT ST_ShortestLine(p.source_geom,p.target_geom) AS g) segment ON p.target_id IS NOT NULL
        ORDER BY p.source_id COLLATE "C"
    """


def batch_nearest(source_set: FeatureSetSpec, target_set: FeatureSetSpec, distance: DistanceSpec,
                  distance_filter: DistanceFilter | None = None, page_size: PageSize = 30,
                  cursor: BatchCursor | None = None, selection_revision: SelectionRevision = 0):
    """Return exact pairs, complete-set accounting and a bounded display page."""
    if source_set.scope is None:
        raise ValueError("A batch source set requires a bounded scope")
    if source_set.snapshot_id != OSM_SNAPSHOT or target_set.snapshot_id != OSM_SNAPSHOT:
        return {"status": "unsupported", "message": "تعريف المجموعة يعود إلى لقطة بيانات مختلفة."}
    key = descriptor_key(source_set, target_set, distance, distance_filter, selection_revision)
    if cursor and key != cursor.query_key:
        raise ValueError("Cursor does not belong to this batch")
    source_repr = distance.source_representation or default_representation(source_set.selector)
    target_repr = distance.target_representation or default_representation(target_set.selector)
    source_sql, source_args = set_predicate(source_set, "q.source_anchor")
    target_sql, target_args = set_predicate(target_set, "q.target_anchor")
    filter_sql, filter_args = filter_predicate(distance_filter)
    marker = cursor.feature_id if cursor else None
    query = pair_query(source_sql, target_sql, represented("f", source_repr), represented("f", target_repr), filter_sql)
    with read() as cur:
        source_anchor = checked_scope(source_set, cur)
        target_anchor = checked_scope(target_set, cur)
        rows = cur.execute(query, (source_anchor, target_anchor, distance.max_distance_m, distance.exclude_same_identity,
                                  *DEMO_BBOX, *source_args, MAX_SOURCES + 1, MAX_SOURCES,
                                  *target_args, MAX_TARGETS_PER_SOURCE + 1, *filter_args,
                                  marker, marker, page_size + 1, marker, marker)).fetchall()
    first = rows[0]
    if first["source_count"] > MAX_SOURCES or first["largest_target_set"] > MAX_TARGETS_PER_SOURCE:
        return {"status": "unsupported", "reason": "batch_budget_exceeded",
                "message": "تجاوزت المجموعة حد التحليل المحلي. ضيّق نطاق المجموعة أو مسافة البحث.",
                "max_sources": MAX_SOURCES, "max_targets_per_source": MAX_TARGETS_PER_SOURCE}
    if not first["valid_cursor"]:
        raise ValueError("Unknown or filtered batch cursor")
    fields = ("source_id", "source_name", "source_object_type", "source_object_id", "target_id", "target_name",
              "target_object_type", "target_object_id", "distance_m", "row_status", "origin", "target", "line")
    page_rows = [{field: row[field] for field in fields} for row in rows[:page_size] if row["source_id"] is not None]
    next_cursor = BatchCursor(query_key=key, feature_id=page_rows[-1]["source_id"]).model_dump(mode="json") if (
        len(rows) > page_size and page_rows) else None
    return {"status": "ok" if page_rows else "empty", "kind": "batch_nearest", "rows": page_rows,
            "total_sources": first["source_count"], "matched_sources": first["matched"],
            "unmatched_sources": first["unmatched"], "partial_sources": first["partial"],
            "filtered_total": first["filtered_total"], "returned_rows": len(page_rows),
            "analysis_complete": first["partial"] == 0, "source_set_complete": True,
            "truncated": next_cursor is not None, "next_cursor": next_cursor, "query_key": key,
            "selection_revision": selection_revision, "snapshot_sha256": OSM_SNAPSHOT,
            "source_set": source_set.model_dump(mode="json"), "target_set": target_set.model_dump(mode="json"),
            "distance": distance.model_dump(mode="json"),
            "distance_filter": distance_filter.model_dump(mode="json") if distance_filter else None,
            "representations": {"source": source_repr, "target": target_repr}, "measurement_srid": 32636,
            "distance_unit": "م", "method": "ربط كل سجل بأقرب هدف بمسافة مستقيمة في EPSG:32636", **source()}
