"""Read-only spatial queries."""

import hashlib
import json
import os
from contextlib import contextmanager

from psycopg.rows import dict_row

from app.osm_identity import BASE_NAME_FIELDS, EXTRA_NAME_FIELDS, crosswalk_aliases, qualified_links
from app import rag
from app.core import (Area, CATEGORIES, CONFIG, CORPUS, DATASET, DEMO_BBOX, STATS, ROOT,
                      Category, NearbyCursor, PageSize, Radius, ResultUnit, SearchMode, SelectionRevision,
                      local_connection, search_key)
from app.evidence import EvidenceCursor, allowed
from app.taxonomy import GROUPS, SERVICES, SETTLEMENT_KINDS, PlaceKind, category_filter, service_details

OSM = {"dataset": DATASET, "title": "OpenStreetMap contributors · Geofabrik",
       "url": "https://www.openstreetmap.org/copyright", "licence": "ODbL 1.0", "snapshot_date": "2026-12-09"}
OSM_SNAPSHOT = next(entry["sha256"] for entry in json.loads(
    (ROOT / "docs/core_snapshot_manifest.json").read_bytes())["files"]
    if entry["path"] == "data/processed/osm_study.gpkg")
COVERAGE = "لقطة OpenStreetMap ضمن حد المحافظة الاستكشافي وهامش ٣ كم داخل نطاق الاستخراج؛ النتائج سجلات مرسومة."
DISPLAY_LIMIT = 120
# Use the same governorate margin and extraction rectangle for every discovery surface.
COVERAGE_SQL = """SELECT ST_Intersection(ST_Transform(ST_Buffer(geom_m,3000),4326),
                                         ST_MakeEnvelope(%s,%s,%s,%s,4326)) AS geom
                  FROM geo.feature
                  WHERE layer='multipolygons' AND source_type='relation' AND source_id='4733525'"""
AREA_SQL = {
    "point": "ST_SetSRID(ST_MakePoint(%s,%s),4326)",
    "radius": "ST_Transform(ST_Buffer(ST_Transform(ST_SetSRID(ST_MakePoint(%s,%s),4326),32636),%s,32),4326)",
    "polygon": "ST_SetSRID(ST_GeomFromGeoJSON(%s),4326)",
}
MEASUREMENTS = {
    "count": ("count(*)", "mapped_records", "سجل مرسوم"),
    "length": ("coalesce(sum(ST_Length(ST_CollectionExtract(ST_Intersection(f.geom_m,a.geom),2))),0)",
               "clipped_road_length", "م"),
}


class OutsideCoverage(ValueError):
    pass


@contextmanager
def read():
    with local_connection("runtime") as db:
        with db.cursor(row_factory=dict_row) as cur:
            yield EvidenceCursor(cur) if allowed(os.environ.get("GEOMIND_EVIDENCE_CASE")) else cur


def source():
    return {"sources": [OSM], "coverage": COVERAGE}


def area_wkb(area: Area, cur):
    if area.kind == "polygon":
        values = (json.dumps({"type": "Polygon", "coordinates": [area.ring]}),)
    else:
        values = (*area.center, area.radius_m) if area.kind == "radius" else area.center
    query = f"""WITH candidate AS (SELECT {AREA_SQL[area.kind]} AS g),
        extent AS (SELECT ST_Buffer(geom_m,3000) AS margin FROM geo.feature
            WHERE layer='multipolygons' AND source_type='relation' AND source_id='4733525')
        SELECT ST_IsValid(g) AS valid, ST_IsEmpty(g) AS empty,
               CASE WHEN ST_IsValid(g) AND NOT ST_IsEmpty(g) THEN
                   ST_CoveredBy(g,ST_MakeEnvelope(%s,%s,%s,%s,4326))
                   AND ST_CoveredBy(ST_Transform(g,32636),extent.margin) ELSE false END AS covered,
               ST_AsBinary(ST_Transform(g,32636)) AS wkb
        FROM candidate,extent"""
    row = cur.execute(query, (*values, *DEMO_BBOX)).fetchone()
    if row is None:
        raise OSError("Coverage geometry is missing from the local snapshot")
    if not row["valid"] or row["empty"]:
        raise ValueError("Invalid or empty selection topology")
    if not row["covered"]:
        raise OutsideCoverage("النطاق يقع خارج حدود البيانات المحققة.")
    return row["wkb"]


def catalog():
    with read() as cur:
        datasets = cur.execute("SELECT id,title,licence,coverage,url FROM catalog.dataset ORDER BY id").fetchall()
    rows = rag.verified_rows()
    if rows:
        datasets.append({"id": CORPUS, "title": "مقتطفات موثقة من الجهاز المركزي للإحصاء الفلسطيني",
                         "licence": "Attribution required", "url": "https://www.pcbs.gov.ps/",
                         "coverage": "مجموعة محلية محدودة من صفحات التعداد؛ لا تمثل كل منشورات الجهاز."})
        for row in rows:
            if row["id"] in {rag.PLANNING_ID, rag.REGISTRATION_ID}:
                datasets.append({key: row[key] for key in ("id", "title", "licence", "url", "publisher")}
                                | {"coverage": row["heading"]})
    return {"status": "ok", "datasets": datasets, "categories": CATEGORIES, "category_groups": GROUPS}


NAMED_SERVICE_PREFIXES = {word: selector for selector, service in SERVICES.items()
                          for prefix in service.prefixes for word in (prefix, "ال" + prefix)}


def collapse_settlement_representations(cursor, rows):
    exact = [row for row in rows if row["name_match"]["quality"] == "exact"]
    points = [row for row in exact if row["source_type"] == "node" and row["kind"] in SETTLEMENT_KINDS]
    if len(exact) < 2 or len(points) != 1:
        return rows
    point = points[0]["id"]
    others = [row["id"] for row in exact if row["id"] != point]
    # A shared subject plus containment distinguishes a representation from a namesake.
    linked = cursor.execute("""SELECT f.feature_id FROM geo.feature f,geo.feature p
             WHERE f.feature_id=ANY(%s) AND p.feature_id=%s AND ST_Covers(f.geom,p.geom)
               AND f.layer='multipolygons'
               AND coalesce(p.tags->>'wikidata','') ~ '^Q[0-9]+$'
               AND p.tags->>'wikidata'=f.tags->>'wikidata'""",
                            (others, point)).fetchall()
    covered = {row["feature_id"] for row in linked}
    return [row for row in rows if row["id"] not in covered]


def merge_place_links(rows, verified):
    representatives = {}
    for row in rows:
        link = verified.get(row["id"])
        if not link:
            representatives[row["id"]] = row
            continue
        row["establishment"] = link
        prior = representatives.get(link["id"])
        if not prior or (row["name_match"]["quality"] == prior["name_match"]["quality"]
                         and row["id"] == link["preferred_feature_id"]):
            representatives[link["id"]] = row
    return list(representatives.values())


def place_search(query: str, kind: PlaceKind = "any"):
    full_key = key = search_key(query)
    if not 2 <= len(key) <= 140:
        raise ValueError("Expected a place name")
    prefix, _, name = key.partition(" ")
    selector = NAMED_SERVICE_PREFIXES.get(prefix)
    if selector and kind in {"any", "landmark", selector} and len(name) >= 2:
        kind, key = selector, name
    if kind == "any":
        predicate, params = "TRUE", ()
    elif kind == "settlement":
        predicate, params = "(f.tags->>'place') = ANY(%s::text[])", (list(SETTLEMENT_KINDS),)
    elif kind == "landmark":
        predicate = "f.kind IS DISTINCT FROM 'road' AND NOT coalesce((f.tags->>'place') = ANY(%s::text[]),false)"
        params = (list(SETTLEMENT_KINDS),)
    else:
        predicate, params = category_filter(kind)
    candidate_kind = "coalesce(f.tags->>'place',f.kind,'landmark')"
    kind_args = ()
    if kind in SERVICES:
        candidate_kind, kind_args = "%s::text", (kind,)
    with read() as cur:
        reviewed = crosswalk_aliases(cur, OSM_SNAPSHOT)
        # The current Windows database collation does not include Arabic in POSIX alnum.
        rows = cur.execute(f"""WITH extent AS MATERIALIZED ({COVERAGE_SQL}),
          trusted_alias AS (SELECT * FROM unnest(%s::text[],%s::text[],%s::text[]) AS v(id,name,field)),
          found AS (
            SELECT feature_id AS id, original_name AS name, source_type,source_id,
                   {candidate_kind} AS kind,
                   left(coalesce(nullif(f.tags->>'addr:city',''), f.tags->>'is_in:city'),80) AS locality,
                   left(f.tags->>'addr:suburb',80) AS district,
                   ST_AsGeoJSON(ST_PointOnSurface(f.geom),6)::json AS point,
                   matched.field,matched.value,matched.exact,
                   CASE WHEN f.tags->>'place' IN ('city','town','village') THEN 0 WHEN f.kind='road' THEN 2 ELSE 1 END AS priority
            FROM geo.feature f,extent
            CROSS JOIN LATERAL (
                SELECT field,value,norm IN (%s,%s) AS exact
                FROM (
                    SELECT field, trim(part) AS value, precedence
                    FROM unnest(%s::text[]) WITH ORDINALITY n(field,precedence)
                    CROSS JOIN LATERAL regexp_split_to_table(left(f.tags->>field,800),';') parts(part)
                    UNION ALL
                    SELECT v.field,v.name,100 FROM trusted_alias v WHERE v.id=f.feature_id
                ) aliases
                CROSS JOIN LATERAL (
                    SELECT trim(regexp_replace(translate(
                        regexp_replace(lower(normalize(aliases.value,NFKC)),'[ً-ٰٟـ]','','g'),
                        'أإآٱى٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹','ااااي01234567890123456789'),
                        '[^[:alnum:]À-ÖØ-öø-ÿĀ-žء-يٮ-ۓۺ-ۼݐ-ݿࢠ-ࣿא-ת]+',' ','g')) AS norm
                ) canonical
                WHERE position(%s in (' ' || norm || ' '))>0
                ORDER BY exact DESC,precedence,length(value),value LIMIT 1
            ) matched
            WHERE (position(%s in (' ' || search_name || ' '))>0 OR f.tags ?| %s::text[] OR
                   f.feature_id=ANY(%s::text[]))
              AND f.geom && extent.geom
              AND ST_Covers(extent.geom,ST_PointOnSurface(f.geom)) AND ({predicate})
        ) SELECT id,name,source_type,source_id,kind,point,field,value,exact,locality,district FROM found
        ORDER BY exact DESC,priority,length(value),id LIMIT 12""",
                           (*DEMO_BBOX, list(reviewed), [v[0] for v in reviewed.values()],
                            [v[1] for v in reviewed.values()], *kind_args, full_key, key,
                            [*BASE_NAME_FIELDS, *EXTRA_NAME_FIELDS], f" {key} ", f" {key} ",
                            list(EXTRA_NAME_FIELDS), list(reviewed), *params)).fetchall()
        truncated = len(rows) == 12
        for row in rows:
            row["name_match"] = {"quality": "exact" if row.pop("exact") else "partial",
                                 "source": row.pop("field"), "value": row.pop("value")}
        rows = collapse_settlement_representations(cur, rows)
        rows = merge_place_links(rows, qualified_links(cur, OSM_SNAPSHOT)) if rows else rows
        if len(rows) > 1:
            # Bound the spatial join to visible candidates. A/B/C are not municipalities.
            areas = cur.execute("""
                SELECT f.feature_id, a.source_id, a.original_name
                FROM geo.feature f JOIN geo.feature a ON a.layer='multipolygons'
                  AND ((a.source_type='relation' AND a.source_id='4733525') OR
                       (a.tags->>'boundary'='administrative' AND a.tags->>'admin_level'='8'))
                  AND ST_Covers(a.geom,ST_PointOnSurface(f.geom))
                WHERE f.feature_id=ANY(%s) ORDER BY f.feature_id,a.feature_id""",
                ([r["id"] for r in rows[:9]],)).fetchall()
            for row in rows[:9]:
                row["admin_areas"] = list(dict.fromkeys(
                    "محافظة رام الله والبيرة" if a["source_id"] == "4733525" else a["original_name"]
                    for a in areas if a["feature_id"] == row["id"] and a["original_name"]))
    for row in rows:
        row["center"] = row.pop("point")["coordinates"]
    return {"status": "ok" if rows else "empty", "candidates": rows[:9], "truncated": truncated or len(rows) > 9,
            **({} if rows else {"message": "لا توجد سجلات مطابقة للاسم والنوع داخل نطاق لقطة الخريطة."}),
            **source()}


def resolve_place(feature_id):
    with read() as cur:
        row = cur.execute(f"""WITH extent AS MATERIALIZED ({COVERAGE_SQL})
                  SELECT feature_id AS id, original_name AS name,
                         ST_AsGeoJSON(ST_PointOnSurface(f.geom),6)::json AS point,
                         ST_Covers(extent.geom,ST_PointOnSurface(f.geom)) AS covered
                  FROM geo.feature f,extent WHERE feature_id=%s""",
                          (*DEMO_BBOX, feature_id)).fetchone()
    if not row:
        return {"status": "empty", **source()}
    if not row["covered"]:
        raise OutsideCoverage("المكان يقع خارج حدود البيانات المحققة.")
    return {"status": "ok", "place": {"id": row["id"], "name": row["name"],
                                       "center": row["point"]["coordinates"]}, **source()}


def point_distance(a, b):
    points = [Area(kind="point", center=coord) for coord in (a, b)]
    with read() as cur:
        first, second = [area_wkb(point, cur) for point in points]
        row = cur.execute("""SELECT ST_Distance(ST_GeomFromWKB(%s,32636),
                                      ST_GeomFromWKB(%s,32636)) AS value""", (first, second)).fetchone()
    return metric(row["value"], "straight_line_distance", "م",
                  "ST_Distance EPSG:32636 بين نقطتين ممثلتين")


def buffer(center, radius_m):
    selection = Area(kind="radius", center=center, radius_m=radius_m)
    with read() as cur:
        wkb = area_wkb(selection, cur)
        row = cur.execute("""SELECT ST_AsGeoJSON(ST_Transform(ST_GeomFromWKB(%s,32636),4326),6)::json AS geometry""",
                          (wkb,)).fetchone()
    return {"status": "ok", "area": selection.model_dump(mode="json"), "geometry": row["geometry"],
            "method": "ST_Buffer EPSG:32636", **source()}


def metric(value, name, unit, method):
    return {"status": "ok", "metrics": [{"key": name, "value": value, "unit": unit}],
            "method": method, **source()}


def measure(area: Area, metric_name, category=None):
    if area.kind == "point":
        raise ValueError("Area measurements require a radius or polygon")
    if metric_name == "length" and category not in (None, "road"):
        raise ValueError("Clipped length requires the road selector")
    with read() as cur:
        wkb = area_wkb(area, cur)
        if metric_name == "area":
            row = cur.execute("SELECT ST_Area(ST_GeomFromWKB(%s,32636)) AS value", (wkb,)).fetchone()
            result = metric(row["value"], "area", "م²", "ST_Area EPSG:32636")
            if area.kind == "polygon":
                result["area_dunum"] = row["value"] / 1000
        else:
            expression, key, unit = MEASUREMENTS[metric_name]
            selector = "road" if metric_name == "length" else category
            if selector is None:
                raise ValueError("Count requires a category")
            predicate = relation(selector)
            filters, filter_args = category_filter(selector)
            row = cur.execute(f"""WITH a AS (SELECT ST_GeomFromWKB(%s,32636) AS geom)
                SELECT {expression} AS value FROM geo.feature f,a
                WHERE {filters} AND f.geom_m && a.geom AND {predicate}""", (wkb, *filter_args)).fetchone()
            method = "ST_Intersection/ST_Length EPSG:32636" if metric_name == "length" else predicate
            result = metric(row["value"], key, unit, method)
            result["category"] = selector
        result["area"] = area.model_dump(mode="json")
        result["geometry"] = cur.execute("""SELECT ST_AsGeoJSON(ST_Transform(
                          ST_GeomFromWKB(%s,32636),4326),6)::json AS value""", (wkb,)).fetchone()["value"]
    return result


def relation(category):
    # The analytical references count building/facility representative points and clip road ways.
    return ("ST_Intersects(f.geom_m,a.geom)" if category in ("road", "landuse")
            else "ST_Covers(a.geom,ST_PointOnSurface(f.geom_m))")


def as_feature(row):
    return {"type": "Feature", "geometry": row["geometry"],
            "properties": {key: value for key, value in row.items() if key != "geometry"}}


def feature_selection(area: Area, category):
    if area.kind == "point":
        raise ValueError("Feature selection requires a radius or polygon")
    condition = relation(category)
    filters, filter_args = category_filter(category)
    # A road or land-use area can intersect the selection while its own representative point is outside.
    representative = ("ST_Transform(ST_PointOnSurface(ST_Intersection(f.geom_m,a.geom)),4326)"
                      if category in ("road", "landuse") else "ST_PointOnSurface(f.geom)")
    with read() as cur:
        wkb = area_wkb(area, cur)
        args = (wkb, *filter_args)
        aggregate = cur.execute(f"""WITH a AS (SELECT ST_GeomFromWKB(%s,32636) AS geom)
            SELECT (SELECT count(*) FROM geo.feature f WHERE {filters} AND f.geom_m && a.geom AND {condition}) AS n,
                   ST_AsGeoJSON(ST_Transform(a.geom,4326),6)::json AS geometry FROM a""", args).fetchone()
        rows = cur.execute(f"""WITH a AS (SELECT ST_GeomFromWKB(%s,32636) AS geom)
           SELECT feature_id AS id,original_name AS name,source_type,source_id,kind,
             ST_AsGeoJSON({representative},6)::json AS geometry
           FROM geo.feature f,a WHERE {filters} AND f.geom_m && a.geom AND {condition}
           ORDER BY feature_id LIMIT %s""", (*args, DISPLAY_LIMIT)).fetchall()
    total = aggregate["n"]
    result = metric(total, "mapped_records", "سجل مرسوم", condition)
    return {**result, "category": category, "area": area.model_dump(mode="json"),
            "geometry": aggregate["geometry"], "features": [as_feature(row) for row in rows],
            "total_matching_records": total, "truncated": total > len(rows)}


def nearby_features(scope: Area, category: Category, radius_m: Radius = 1000,
                    page_size: PageSize = 30, cursor: NearbyCursor | None = None,
                    selection_revision: SelectionRevision = 0, search_mode: SearchMode = "nearby",
                    result_unit: ResultUnit = "mapped_record") -> dict:
    """Page all mapped records using exact metric order and an independent total."""
    if scope.kind == "radius":
        raise ValueError("Choose a point or polygon as the distance anchor")
    if search_mode == "within" and scope.kind != "polygon":
        raise ValueError("Containment needs a polygon")
    if not 1 <= page_size <= 100 or not 1 <= radius_m <= CONFIG["max_radius_m"]:
        raise ValueError("Outside the supported page size or radius")
    if result_unit == "establishment" and category in {"road", "landuse", "building"}:
        raise ValueError("Establishment groups apply only to facility or place selectors")
    scope_payload = scope.model_dump(mode="json")
    parameters = [OSM_SNAPSHOT, scope_payload, category, radius_m, selection_revision, search_mode]
    if result_unit == "establishment":
        parameters.append(result_unit)
    clause, category_args = category_filter(category)
    geometry_distance = scope.kind == "polygon" or category in ("road", "landuse")
    target = "f.geom_m" if geometry_distance else "ST_PointOnSurface(f.geom_m)"
    method = ("أقصر مسافة مستقيمة بين هندسة النطاق وهندسة المعلم" if scope.kind == "polygon"
              else "مسافة مستقيمة من نقطة التحديد إلى هندسة المعلم" if geometry_distance
              else "مسافة مستقيمة من نقطة التحديد إلى النقطة الممثلة للمعلم")
    after = "WHERE (distance_m, id) > (%s::double precision, %s::text)" if cursor else ""
    page_args = (cursor.distance_m, cursor.feature_id) if cursor else ()
    cursor_check = "coalesce(bool_or(distance_m=%s AND id=%s),false)" if cursor else "true"
    candidates, first_args = "ST_DWithin(f.geom_m,anchor.g,%s)", (radius_m,)
    predicate, last_args = f"ST_DWithin({target},anchor.g,%s)", (radius_m,)
    if search_mode == "within":
        candidates, first_args = "f.geom_m && anchor.g", ()
        predicate = ("ST_Intersects(f.geom_m,anchor.g)" if category in ("road", "landuse")
                     else "ST_Covers(anchor.g,ST_PointOnSurface(f.geom_m))")
        method, last_args = "السجلات المطابقة داخل المضلع", ()
    with read() as cur:
        wkb = area_wkb(scope, cur)
        if search_mode == "nearby":
            coverage_check = cur.execute(f"""WITH coverage_wgs AS ({COVERAGE_SQL}),
                coverage AS (SELECT ST_Transform(geom,32636) AS g FROM coverage_wgs),
                origin AS (SELECT ST_GeomFromWKB(%s,32636) AS g)
            SELECT ST_Covers(coverage.g,origin.g) AND
                   ST_Distance(ST_Boundary(coverage.g),origin.g) >= %s AS covered
            FROM coverage,origin""", (*DEMO_BBOX, wkb, radius_m)).fetchone()
            if coverage_check is None or not coverage_check["covered"]:
                raise OutsideCoverage("نطاق البحث يتجاوز تغطية لقطة البيانات؛ اختر نطاقًا أصغر.")
        links = qualified_links(cur, OSM_SNAPSHOT) if category not in {"road", "landuse", "building"} else {}
        if result_unit == "establishment":
            parameters.append({key: link["id"] for key, link in links.items()})
        query_key = hashlib.sha256(json.dumps(
            parameters, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode()).hexdigest()
        if cursor and cursor.query_key != query_key:
            raise ValueError("Page cursor does not belong to the current selection")
        rows = cur.execute(f"""WITH anchor AS (SELECT ST_GeomFromWKB(%s,32636) AS g),
            linked AS (SELECT * FROM unnest(%s::text[],%s::text[]) AS x(id,group_id)),
            matches AS MATERIALIZED (
                SELECT f.feature_id AS id, ST_Distance(anchor.g,{target}) AS distance_m
                FROM geo.feature f,anchor
                WHERE {candidates} AND ({clause}) AND {predicate}
            ), ranked AS MATERIALIZED (
                SELECT m.*,row_number() OVER (
                    PARTITION BY coalesce(l.group_id,m.id) ORDER BY m.distance_m,m.id) AS member_order
                FROM matches m LEFT JOIN linked l USING(id)
            ), eligible AS (
                SELECT id,distance_m FROM ranked WHERE %s='mapped_record' OR member_order=1
            ), page AS MATERIALIZED (
                SELECT id,distance_m FROM eligible {after} ORDER BY distance_m,id LIMIT %s
            ), tally AS (SELECT count(*) AS total, {cursor_check} AS cursor_valid FROM eligible)
            SELECT tally.total,tally.cursor_valid,(SELECT count(*) FROM matches) AS mapped_records,
                   (SELECT count(*) FROM ranked WHERE member_order=1) AS establishment_groups,
                   p.id,p.distance_m,f.original_name AS name,f.kind,f.source_type,f.source_id,
                   f.tags, ST_AsGeoJSON(ST_Transform(link.segment,4326),8)::json AS line,
                   ST_AsGeoJSON(ST_Transform(ST_EndPoint(link.segment),4326),8)::json AS geometry
            FROM tally CROSS JOIN anchor LEFT JOIN page p ON TRUE
            LEFT JOIN geo.feature f ON f.feature_id=p.id
            LEFT JOIN LATERAL (SELECT ST_ShortestLine(anchor.g,{target}) AS segment) link ON p.id IS NOT NULL
            ORDER BY p.distance_m,p.id""",
            (wkb, list(links), [link["id"] for link in links.values()], *first_args, *category_args, *last_args,
             result_unit, *page_args, page_size + 1, *page_args)).fetchall()
    if not rows[0]["cursor_valid"]:
        raise ValueError("Page cursor does not identify a matching record")
    total = rows[0]["total"]
    mapped_records = rows[0]["mapped_records"]
    establishment_groups = rows[0]["establishment_groups"]
    matches = [row for row in rows if row["id"] is not None]
    features = []
    for row in matches[:page_size]:
        details = service_details(category, row.pop("tags"))
        row.pop("total")
        row.pop("cursor_valid")
        row.pop("mapped_records")
        row.pop("establishment_groups")
        if link := links.get(row["id"]):
            row["establishment"] = link
            if result_unit == "establishment" and not row["name"]:
                row["original_name"] = row["name"]
                row["name"] = link["preferred_name"]
        row.update(category=category, details=details)
        features.append(as_feature(row))
    next_cursor = None
    if len(matches) > page_size:
        last = matches[page_size - 1]
        next_cursor = NearbyCursor(query_key=query_key, distance_m=last["distance_m"],
                                   feature_id=last["id"]).model_dump(mode="json")
    return {"status": "ok" if features else "empty", "scope": scope_payload, "category": category,
            "selection_revision": selection_revision, "snapshot_sha256": OSM_SNAPSHOT, "query_key": query_key,
            "radius_m": radius_m if search_mode == "nearby" else None, "search_mode": search_mode,
            "total_matching_records": mapped_records, "total_results": total,
            "total_establishment_groups": establishment_groups, "result_unit": result_unit, "features": features,
            "next_cursor": next_cursor, "method": f"{method} · EPSG:32636",
            "distance_unit": "م", **source(),
            **({"coverage": COVERAGE + " يجمع العرض الروابط المثبتة فقط، وتبقى السجلات الأخرى مستقلة."}
               if result_unit == "establishment" else {})}


def nearest(center, category, max_distance_m):
    geometry_distance = category in ("road", "landuse")
    expression = "f.geom_m" if geometry_distance else "ST_PointOnSurface(f.geom_m)"
    representation = "هندسة المعلم" if geometry_distance else "النقطة الممثلة للمعلم"
    filters, filter_args = category_filter(category)
    with read() as cur:
        area_wkb(Area(kind="radius", center=center, radius_m=max_distance_m), cur)
        rows = cur.execute(f"""WITH a AS (SELECT ST_Transform(ST_SetSRID(ST_MakePoint(%s,%s),4326),32636) AS g)
              SELECT feature_id AS id,original_name AS name,source_type,source_id,kind,
                    ST_Distance({expression},a.g) AS distance_m,
                    ST_AsGeoJSON(ST_Transform(ST_ClosestPoint({expression},a.g),4326),6)::json AS geometry
              FROM geo.feature f,a WHERE {filters} AND ST_DWithin(f.geom_m,a.g,%s)
              AND ST_DWithin({expression},a.g,%s)
              ORDER BY distance_m,feature_id LIMIT 3""",
              (*center, *filter_args, max_distance_m, max_distance_m)).fetchall()
    return {"status": "ok" if rows else "empty", "features": [as_feature(row) for row in rows],
            "category": category, "search_radius_m": max_distance_m,
            **({} if rows else {"message": f"لم يُعثر على معالم من فئة {CATEGORIES[category]} ضمن {max_distance_m:,} مترًا."}),
            "method": f"ST_DWithin/ST_Distance EPSG:32636 إلى {representation}", **source()}


def statistics(location, year, series):
    key = search_key(location)
    if not key:
        raise ValueError("Expected published geography")
    with read() as cur:
        rows = cur.execute("""SELECT code,label,year,series,value,source,url,page
            FROM stats.population WHERE year=%s AND series=%s
            AND (code=%s OR search_name=%s OR search_name LIKE %s OR search_name LIKE %s OR search_name LIKE %s)
            ORDER BY code LIMIT 9""",
            (year, series, location, key, key + " | %", "% | " + key, "% | " + key + " | %")).fetchall()
    for row in rows:
        row.update({"unit": "شخص", "indicator": "population", "dataset": STATS})
    return {"status": "ok" if len(rows) == 1 else "needs_clarification" if rows else "empty",
            "observations": rows, "method": "مطابقة جغرافيا ومؤشر وسنة ونوع سلسلة منشورة"}
