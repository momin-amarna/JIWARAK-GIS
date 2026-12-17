"""Exploratory OSM A/B/C classification for one qualified local snapshot."""

import json

from app.core import Area, SelectionRevision
from app.geo import OSM, OSM_SNAPSHOT, as_feature, read


SNAPSHOT_UTC = "2026-12-09T21:20:55Z"
CLASSES = ("A", "B", "C")
LABELS = {"A": "أ", "B": "ب", "C": "ج"}
# Stable import identities and NDR EWKB fingerprints from the live/source comparison.
RELATIONS = (
    ("A", "multipolygons:72", "3791783", 85,
     "47315aafa4e2678e3be0a8b7dbbbdc313c715d137729c09921730b93e3c9b219",
     "5c2e039a669491b1613c4c877a839964ff348024321fa6f496d701cd9aa4faf4"),
    ("B", "multipolygons:73", "3791784", 107,
     "5297764fe119a6c0dc7476df5e616c652961c8a75ed1dd8eb7692999f12ecc26",
     "7c3eb7061c6596fdac915de59ebd7d45b87fe807f9a466bda72abf1b78ea7646"),
    ("C", "multipolygons:74", "3791785", 184,
     "087bf204315d28f18ff13dfa29fb8f9db801c9ec07ad50a0cb86b9b4a2870dcd",
     "d859e52f79e3bd04e5259a6f107dbfde78745e1ce58b9d6ad766f5e14eafa9ad"),
    ("governorate", "multipolygons:150", "4733525", 31,
     "5a9bf1b449e014fe8c925e2ab9b1badebe86ebb4f8850b0573780c1e258cc04b",
     "df5dfb4aed820a64159ff1e8d5653c98c2cc6476a1af84ab55008a5d6ce1e15e"),
)
FEATURE_IDS = tuple(row[1] for row in RELATIONS)
NOTICE = ("تصنيف استكشافي داخل حد محافظة رام الله والبيرة في لقطة OpenStreetMap عبر Geofabrik "
          "بتاريخ 9 ديسمبر 2026. © مساهمو OpenStreetMap، ODbL 1.0. "
          "لا يثبت حدودًا رسمية أو ملكية أو صلاحية بناء.")
AREA_EPSILON_M2 = 0.0001


def provenance():
    return {"snapshot_sha256": OSM_SNAPSHOT, "snapshot_utc": SNAPSHOT_UTC, "measurement_srid": 32636,
            "exchange_srid": 4326, "area_unit": "m²",
            "relations": {label: {"id": relation, "version": version}
                          for label, _, relation, version, _, _ in RELATIONS},
            "contributors_source_tag": "geomolg.ps", "coverage": NOTICE,
            "sources": [{**OSM, "title": "OpenStreetMap · تصنيف أ/ب/ج الاستكشافي"}]}


def qualified(cursor):
    rows = cursor.execute("""
        SELECT feature_id,source_id,encode(sha256(ST_AsEWKB(geom,'NDR')),'hex') AS geographic,
               encode(sha256(ST_AsEWKB(geom_m,'NDR')),'hex') AS projected
        FROM geo.feature
        WHERE feature_id=ANY(%s) AND layer='multipolygons' AND source_type='relation'
        """, (list(FEATURE_IDS),)).fetchall()
    actual = {(item["feature_id"], item["source_id"], item["geographic"], item["projected"]) for item in rows}
    return actual == {(feature, relation, geographic, projected)
                      for _, feature, relation, _, geographic, projected in RELATIONS}


def classify_point(cursor, scope):
    row = cursor.execute("""
        WITH point AS (SELECT ST_SetSRID(ST_MakePoint(%s,%s),4326) AS geom),
        checked AS (
            SELECT feature_id, ST_Covers(f.geom,p.geom) AS covers,
                   ST_Contains(f.geom,p.geom) AS interior,
                   ST_Distance(ST_Boundary(f.geom_m),ST_Transform(p.geom,32636)) AS edge_m
            FROM geo.feature f,point p WHERE feature_id=ANY(%s)
        )
        SELECT array_agg(feature_id ORDER BY feature_id) FILTER (WHERE covers) AS matches,
               array_agg(feature_id ORDER BY feature_id) FILTER (WHERE interior) AS interior,
               bool_or(covers) FILTER (WHERE feature_id=%s) AS in_study_area,
               min(edge_m) FILTER (WHERE feature_id <> %s) AS boundary_distance_m
        FROM checked
        """, (*scope.center, list(FEATURE_IDS), FEATURE_IDS[-1], FEATURE_IDS[-1])).fetchone()
    matches = [label for label, identifier in zip(CLASSES, FEATURE_IDS[:3], strict=True)
               if identifier in (row["matches"] or ()) and row["in_study_area"]]
    interiors = [identifier for identifier in (row["interior"] or ()) if identifier in FEATURE_IDS[:3]]
    classifications = ("outside" if not row["in_study_area"] else "unknown" if not matches else
                       "conflict" if len(interiors) > 1 else "shared_boundary" if len(matches) > 1 else
                       "boundary" if not interiors else "classified")
    return {"status": "ok", "classification": {"kind": "point", "state": classifications,
            "classes": matches, "boundary_distance_m": row["boundary_distance_m"] if row["in_study_area"] else None},
            "method": "ST_Covers في WGS84 لعضوية النقطة، مع فصل الحد والتداخل"}


def display_shape(expression):
    simplified = f"ST_SimplifyPreserveTopology(ST_CollectionExtract({expression},3),2)"
    return (f"CASE WHEN ST_Area({expression}) > 0 AND ST_NPoints({simplified}) <= 1500 "
            f"THEN ST_AsGeoJSON(ST_Transform({simplified},4326),7)::json END")


POLYGON_QUERY = f"""
    WITH submitted AS (SELECT ST_SetSRID(ST_GeomFromGeoJSON(%s),4326) AS geom),
    valid AS MATERIALIZED (
        SELECT ST_Transform(geom,32636) AS geom FROM submitted WHERE ST_IsValid(geom) AND NOT ST_IsEmpty(geom)
    ),
    study AS MATERIALIZED (
        SELECT v.geom AS total, ST_Intersection(v.geom,f.geom_m) AS inside
        FROM valid v,geo.feature f WHERE feature_id=%s AND ST_IsValid(v.geom)
    ),
    clipped AS MATERIALIZED (
        SELECT f.feature_id,s.total,s.inside,ST_Intersection(s.inside,f.geom_m) AS part
        FROM geo.feature f,study s WHERE f.feature_id=ANY(%s)
    ),
    parts AS (
        SELECT a.total,a.inside,a.part AS a,b.part AS b,c.part AS c
        FROM clipped a,clipped b,clipped c WHERE (a.feature_id,b.feature_id,c.feature_id)=(%s,%s,%s)
    ),
    accounting AS (
        SELECT *,ST_UnaryUnion(ST_Collect(ARRAY[a,b,c])) AS covered,
               ST_UnaryUnion(ST_Collect(ARRAY[ST_Intersection(a,b),ST_Intersection(a,c),
                                            ST_Intersection(b,c)])) AS conflict
        FROM parts
    ),
    exclusive AS (
        SELECT *,ST_Difference(a,conflict) AS a_only,ST_Difference(b,conflict) AS b_only,
                 ST_Difference(c,conflict) AS c_only
        FROM accounting
    ),
    presentation AS (
        SELECT e.*, {display_shape('a_only')} AS a_view,{display_shape('b_only')} AS b_view,
               {display_shape('c_only')} AS c_view FROM exclusive e
    )
    SELECT ST_Area(total) AS total,ST_Area(a_only) AS "A",ST_Area(b_only) AS "B",ST_Area(c_only) AS "C",
           ST_Area(conflict) AS conflict,ST_Area(ST_Difference(inside,covered)) AS unknown,
           ST_Area(ST_Difference(total,inside)) AS outside,
           ARRAY[NOT ST_IsEmpty(a) AND ST_Area(a)=0,NOT ST_IsEmpty(b) AND ST_Area(b)=0,
                 NOT ST_IsEmpty(c) AND ST_Area(c)=0] AS touches,
           a_view,b_view,c_view FROM presentation
"""


def classify_polygon(cursor, scope):
    geometry = json.dumps({"type": "Polygon", "coordinates": [scope.ring]})
    row = cursor.execute(POLYGON_QUERY, (geometry, FEATURE_IDS[-1], list(FEATURE_IDS[:3]), *FEATURE_IDS[:3])).fetchone()
    if not row or not row["total"]:
        raise ValueError("Invalid or zero area")
    total = row["total"]
    shares = {key: row[key] if row[key] > AREA_EPSILON_M2 else 0.0 for key in (*CLASSES, "conflict", "unknown", "outside")}
    if abs(sum(shares.values()) - total) > max(6 * AREA_EPSILON_M2, total * 1e-12):
        raise ArithmeticError("Partition does not reconcile with selection area")
    features = [as_feature({"id": f"abc-{key}", "abc_class": key, "name": f"منطقة {LABELS[key]}",
                            "geometry": row[f"{key.lower()}_view"]})
                for key in CLASSES if row[f"{key.lower()}_view"] is not None]
    return {"status": "ok", "classification": {
        "kind": "polygon", "total_area_m2": total, "area_epsilon_m2": AREA_EPSILON_M2,
        "shares": {key: {"area_m2": value, "percent": 100 * value / total} for key, value in shares.items()},
        "touches_only": [key for key, contact in zip(CLASSES, row["touches"], strict=True) if contact],
        "display_truncated": any(shares[key] and row[f"{key.lower()}_view"] is None for key in CLASSES),
    }, "features": features,
        "method": "تقاطع في EPSG:32636. المقام كامل المضلع المقدم، ومساحات التصنيفات حصرية."}


def classify(scope: Area, selection_revision: SelectionRevision = 0):
    """Fail closed on snapshot drift; classify points and bounded submitted polygons."""
    if scope.kind not in {"point", "polygon"}:
        raise ValueError("ABC requires a point or polygon")
    try:
        with read() as cursor:
            if not qualified(cursor):
                return {"status": "error", "message": "تعذر تأكيد بصمة طبقة أ/ب/ج في قاعدة المشروع."}
            payload = classify_point(cursor, scope) if scope.kind == "point" else classify_polygon(cursor, scope)
    except ArithmeticError:
        return {"status": "error", "message": "تعذر التحقق من اتساق مساحات التصنيف."}
    return {**payload, **provenance(), "selection_revision": selection_revision}


def map_features(cursor, bounds, detail):
    """Viewport-only display. Simplification never reaches analytical queries."""
    if not qualified(cursor):
        return [], False, "unavailable"
    tolerance = .00045 if detail <= 11 else .00013 if detail <= 13 else .000025
    rows = cursor.execute("""
        WITH box AS (
            SELECT ST_Intersection(g.geom,ST_MakeEnvelope(%s,%s,%s,%s,4326)) AS geom
            FROM geo.feature g WHERE g.feature_id=%s
        ),
        clipped AS (
            SELECT f.feature_id,ST_SimplifyPreserveTopology(
                ST_CollectionExtract(ST_Intersection(f.geom,box.geom),3),%s) AS shape
            FROM geo.feature f,box
            WHERE f.feature_id=ANY(%s) AND ST_Intersects(f.geom,box.geom)
        )
        SELECT feature_id, CASE WHEN NOT ST_IsEmpty(shape) AND ST_NPoints(shape)<=3200
               THEN ST_AsGeoJSON(shape,6)::json END AS geometry FROM clipped ORDER BY feature_id
        """, (*bounds, FEATURE_IDS[-1], tolerance, list(FEATURE_IDS[:3]))).fetchall()
    by_id = dict(zip(FEATURE_IDS[:3], CLASSES, strict=True))
    features = [as_feature({"id": row["feature_id"], "abc_class": by_id[row["feature_id"]],
                            "name": f"منطقة {LABELS[by_id[row['feature_id']]]}", "map_layer": "abc",
                            "geometry": row["geometry"]}) for row in rows if row["geometry"] is not None]
    return features, len(features) != len(rows), "available"
