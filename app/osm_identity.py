"""Snapshot-qualified identity links and source-attributed place names."""

from dataclasses import dataclass


SNAPSHOT = "ec7e9be1c646df2fd2ed7b13e176cf5e4602f1d31921873fd2c69c9d0969a5d8"


@dataclass(frozen=True)
class Record:
    feature_id: str
    osm_type: str
    osm_id: str
    fingerprint: str

    def match(self, row):
        return row and (row["source_type"], row["source_id"], row["fingerprint"]) == (
            self.osm_type, self.osm_id, self.fingerprint)


@dataclass(frozen=True)
class Establishment:
    wikidata: str
    amenity: str
    point: Record
    footprint: Record
    corroborating_tags: tuple[tuple[str, str], ...]

    def members(self):
        return (self.point, self.footprint)


# Both pairs have a shared OSM subject and subtype, and the original point is covered by its footprint.
ESTABLISHMENTS = (
    Establishment("Q3457011", "place_of_worship",
                  Record("points:2270", "node", "432271331",
                         "41259dad48fbb19eb65b05eb13e95282fd60c28611422bae6fb2ec8c2012f54e"),
                  Record("multipolygons:148100", "way", "1413254183",
                         "1d087f7fc910ae63224d2ffddf102c32fb34a8a461a99962bd29fd72d0626a0f"),
                  (("religion", "muslim"), ("denomination", "sunni"))),
    Establishment("Q1953449", "public_building",
                  Record("points:2844", "node", "432281102",
                         "8f82eb3c0d54d02542991761b2db2de1e0f973af264a3a3d204f600b09769922"),
                  Record("multipolygons:733", "way", "63150479",
                         "ce82d25d14c0e9dae29165126d0649dc7bca3415b9d71840a288a90e7fbe7ce2"),
                  (("wikipedia", "en:Mukataa"),)),
)
BEITIN = Record("points:432", "node", "332977009",
                "c31090ba7686b253c3390dde6385c9d27f68c6512e57594ccc6bbd65c4148dbf")
BASE_NAME_FIELDS = ("name:ar", "name", "name:en", "alt_name")
EXTRA_NAME_FIELDS = ("alt_name:ar", "alt_name:en", "official_name", "official_name:ar", "official_name:en",
                     "loc_name", "loc_name:ar", "loc_name:en", "short_name", "short_name:ar", "short_name:en")


def records(cursor, ids):
    fields = cursor.execute("""
        SELECT feature_id,source_type,source_id,original_name,tags,encode(sha256(ST_AsEWKB(geom,'NDR')),'hex') AS fingerprint
        FROM geo.feature WHERE feature_id=ANY(%s)
        """, (ids,)).fetchall()
    return {row["feature_id"]: row for row in fields}


def qualified_links(cursor, snapshot):
    if snapshot != SNAPSHOT:
        return {}
    verified = {}
    live = records(cursor, [item.feature_id for link in ESTABLISHMENTS for item in link.members()])
    for link in ESTABLISHMENTS:
        expected_tags = {"wikidata": link.wikidata, "amenity": link.amenity, **dict(link.corroborating_tags)}
        if not all(item.match(row := live.get(item.feature_id)) and
                   all(row["tags"].get(key) == value for key, value in expected_tags.items())
                   for item in link.members()):
            continue
        identity = {"id": f"osm:wikidata:{link.wikidata}", "preferred_feature_id": link.point.feature_id,
                    "preferred_name": live[link.point.feature_id]["original_name"],
                    "members": [{"feature_id": item.feature_id, "osm_type": item.osm_type, "osm_id": item.osm_id}
                                for item in link.members()],
                    "evidence": "shared_osm_subject_and_subtype_with_original_point_containment"}
        verified.update({item.feature_id: identity for item in link.members()})
    return verified


def crosswalk_aliases(cursor, snapshot):
    """The OSM English alias Beitin matches the approved PCBS GIS row for بيتين."""
    if snapshot != SNAPSHOT:
        return {}
    row = records(cursor, [BEITIN.feature_id]).get(BEITIN.feature_id)
    if BEITIN.match(row) and row["tags"].get("wikidata") == "Q2898916" and (
            "Beitin" in row["tags"].get("alt_name:en", "").split(";")):
        return {BEITIN.feature_id: ("بيتين", "pcbs:locality:301765")}
    return {}
