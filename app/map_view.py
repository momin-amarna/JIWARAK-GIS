"""Display-only, bounded GeoJSON from the existing read-only snapshot."""

import json

from app import abc_zones
from app.core import DEMO_BBOX
from app.geo import COVERAGE_SQL, as_feature, read, source
from app.taxonomy import category_filter, service_projection

MAJOR_ROADS = "'motorway','trunk','primary','secondary','tertiary'"
ROAD_CLASSES = f"{MAJOR_ROADS},'residential','unclassified','living_street','service','track','footway','path','pedestrian'"
LAYERS = {
    "boundary": (8, 1, "f.layer='multipolygons' AND f.source_type='relation' AND f.source_id='4733525'"),
    "abc": (8, 3, ""),
    "landuse": (13, 65, "f.layer='multipolygons' AND f.tags->>'landuse' IN "
                        "('residential','commercial','industrial','retail','farmland','orchard','forest','meadow','grass')"),
    "buildings": (16, 140, category_filter("building")[0]),
    "roads": (11, 130, category_filter("road")[0] + " AND (f.tags->>'highway' IN (" + MAJOR_ROADS + ") OR "
                       "(%s >= 15 AND f.tags->>'highway' IN (" + ROAD_CLASSES + ")) OR "
                       "(%s >= 13 AND f.tags->>'highway' IN ('residential','unclassified','living_street')))"),
    "labels": (10, 140, ""),
    "services": (14, 90, "service.subtype IS NOT NULL"),
}
MAX_FEATURE_BYTES = 420_000
LABEL_SAMPLE = """
    SELECT 'labels' AS map_layer, feature_id, geom, tags, original_name, kind,
           source_type, source_id, NULL::text AS service_subtype, label_kind
    FROM (
        SELECT named.*, row_number() OVER (PARTITION BY label_kind ORDER BY center_distance, feature_id) AS position
        FROM (
            SELECT DISTINCT ON (classified.label_kind, lower(btrim(label.name)))
                f.feature_id, f.geom, f.tags, f.original_name, f.kind, f.source_type, f.source_id,
                classified.label_kind, ST_Distance(f.geom, ST_Centroid(box.g)) AS center_distance
            FROM geo.feature f CROSS JOIN box CROSS JOIN (SELECT %s AS detail) z
            CROSS JOIN LATERAL (SELECT coalesce(nullif(btrim(f.tags->>'name:ar'),''),f.original_name) AS name) label
            CROSS JOIN LATERAL (SELECT CASE
                WHEN f.layer IN ('points','multipolygons') AND f.tags->>'place' IN ('city','town','village')
                    THEN f.tags->>'place'
                WHEN z.detail >= 13 AND f.layer IN ('points','multipolygons')
                    AND f.tags->>'place' IN ('hamlet','isolated_dwelling','locality')
                    THEN 'locality'
                WHEN z.detail >= 13 AND f.layer IN ('points','multipolygons')
                    AND f.tags->>'place' IN ('suburb','neighbourhood','quarter','borough')
                    THEN 'neighbourhood'
                WHEN z.detail >= 14 AND (f.tags->>'junction'='roundabout' OR f.tags->>'highway'='mini_roundabout')
                    THEN 'roundabout'
                WHEN z.detail >= 15 AND f.layer IN ('lines','multilinestrings') AND f.source_type='way'
                    AND f.tags ? 'highway' THEN 'street' END AS label_kind) classified
            WHERE NOT ST_IsEmpty(box.g) AND f.geom && box.g AND classified.label_kind IS NOT NULL
                AND btrim(label.name) <> '' AND ST_Intersects(f.geom,box.g)
            ORDER BY classified.label_kind, lower(btrim(label.name)),
                     center_distance, f.feature_id
        ) named
    ) ranked
    WHERE position <= CASE label_kind WHEN 'street' THEN 62 WHEN 'roundabout' THEN 16 ELSE 10 END
    ORDER BY CASE label_kind WHEN 'city' THEN 0 WHEN 'town' THEN 1 WHEN 'village' THEN 2
                 WHEN 'roundabout' THEN 3 WHEN 'neighbourhood' THEN 4 WHEN 'locality' THEN 5 ELSE 6 END, position
"""


def viewport(bounds, zoom, layers):
    west, south, east, north = bounds
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("Invalid viewport")
    span = max(east - west, north - south)
    # Matching zoom and geographic span prevents a zoom-18 world request from selecting every building.
    detail = min(zoom, 12 if span > .4 else 14 if span > .12 else 15 if span > .06 else 20)
    queries = []
    args = [*DEMO_BBOX, *bounds]
    for layer, (minimum, cap, predicate) in LAYERS.items():
        if layer == "abc" or layer not in layers or detail < minimum:
            continue
        if layer == "labels":
            queries.append(f"({LABEL_SAMPLE})")
            args.append(detail)
            continue
        priority = {"roads": f"(f.tags->>'highway' IN ({MAJOR_ROADS})) DESC, ST_Length(f.geom_m) DESC, "}
        subtype = "NULL::text"
        service_join = ""
        if layer == "services":
            service_sql, service_args = service_projection()
            subtype = "service.subtype"
            service_join = f"CROSS JOIN LATERAL (SELECT {service_sql} AS subtype) service"
            args.extend(service_args)
        # Select the bounded sample before clipping and serializing its display geometries.
        queries.append(f"""(SELECT '{layer}' AS map_layer,f.feature_id,f.geom,f.tags,
                            f.original_name,f.kind,f.source_type,f.source_id,{subtype} AS service_subtype,
                            NULL::text AS label_kind
                            FROM geo.feature f {service_join} CROSS JOIN box
            WHERE NOT ST_IsEmpty(box.g) AND f.geom && box.g AND ({predicate})
                AND ST_Intersects(f.geom,box.g)
            ORDER BY {priority.get(layer, '')}f.feature_id LIMIT %s)""")
        args.extend([detail] * predicate.count("%s"))
        args.append(cap + 1)
    abc_enabled = "abc" in layers and detail >= LAYERS["abc"][0]
    if not queries and not abc_enabled:
        return {"type": "FeatureCollection", "features": [], "truncated": False, **source()}

    tolerance = .00010 if detail <= 12 else .000035 if detail <= 14 else .000008
    sampled = " UNION ALL ".join(queries)
    with read() as cur:
        rows = cur.execute(f"""WITH extent AS MATERIALIZED ({COVERAGE_SQL}),
            box AS MATERIALIZED (SELECT ST_Intersection(geom,ST_MakeEnvelope(%s,%s,%s,%s,4326)) AS g FROM extent),
            sample AS MATERIALIZED ({sampled}),
            display AS (SELECT sample.*, CASE WHEN map_layer='labels' THEN ST_PointOnSurface(ST_Intersection(geom,box.g))
                WHEN map_layer='services' THEN ST_PointOnSurface(geom)
                ELSE ST_SimplifyPreserveTopology(ST_CollectionExtract(ST_Intersection(geom,box.g),
                    CASE WHEN map_layer='roads' THEN 2 ELSE 3 END),%s) END AS shape FROM sample,box)
            SELECT feature_id AS id,left(coalesce(nullif(btrim(tags->>'name:ar'),''),original_name),160) AS name,
                map_layer,label_kind,kind,source_type,source_id,service_subtype,left(tags->>'highway',40) AS highway,
                left(tags->>'landuse',40) AS landuse,left(tags->>'building',40) AS building,
                left(tags->>'place',40) AS place, left(tags->>'junction',40) AS junction,
                CASE WHEN NOT ST_IsEmpty(shape) AND ST_NPoints(shape) <= 1600
                           AND ST_Covers(box.g,CASE WHEN map_layer IN ('labels','services') THEN shape
                                                   ELSE ST_PointOnSurface(shape) END)
                     THEN ST_AsGeoJSON(shape,6)::json END AS geometry
            FROM display,box""", (*args, tolerance)).fetchall() if queries else []
        abc_rows, abc_cut, abc_status = abc_zones.map_features(cur, bounds, detail) if abc_enabled else ([], False, None)
    rows.extend({**item["properties"], "geometry": item["geometry"]} for item in abc_rows)
    # Draw labelled places and services before spending the shared budget on dense footprints.
    order = {name: rank for rank, name in enumerate(("boundary", "abc", "labels", "services", "roads", "landuse", "buildings"))}
    rows.sort(key=lambda row: order[row["map_layer"]])
    features, counts, used = [], {}, 0
    truncated = abc_cut
    for row in rows:
        layer = row["map_layer"]
        counts[layer] = counts.get(layer, 0) + 1
        if counts[layer] > LAYERS[layer][1] or row["geometry"] is None:
            truncated = True
            continue
        feature = as_feature({key: value for key, value in row.items() if value is not None})
        size = len(json.dumps(feature, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1
        if used + size > MAX_FEATURE_BYTES:
            truncated = True
            continue
        used += size
        features.append(feature)
    return {"type": "FeatureCollection", "features": features, "truncated": truncated, **source(),
            **({"abc_status": abc_status, "abc_source": abc_zones.provenance()} if abc_status else {})}
