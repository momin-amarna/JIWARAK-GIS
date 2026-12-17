"""Shared settings, normalization and bounded spatial inputs."""

import json
import re
import unicodedata
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.taxonomy import CATEGORIES, Category as Category

ROOT = Path(__file__).resolve().parents[1]
VAR = ROOT / "var"
CONFIG = json.loads((ROOT / "config/runtime.defaults.json").read_bytes())
DATASET = "osm_geo_core"
STATS = "pcbs_population_core"
CORPUS = "pcbs_documents_core"
Coord = tuple[float, float]
Radius = Annotated[int, Field(ge=1, le=CONFIG["max_radius_m"], strict=True)]
FeatureRef = Annotated[str, Field(pattern=r"^(points|lines|multipolygons|multilinestrings|other_relations):[1-9][0-9]*$")]
PageSize = Annotated[int, Field(ge=1, le=100, strict=True)]
SelectionRevision = Annotated[int, Field(ge=0, le=2**31 - 1, strict=True)]
SearchMode = Literal["nearby", "within"]
ResultUnit = Literal["mapped_record", "establishment"]
DEMO_BBOX = (34.91, 31.75, 35.62, 32.19)
DB_PORT = 55439


DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def search_key(value: str) -> str:
    form = unicodedata.normalize("NFKC", value).casefold().translate(
        str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ـ": ""})
    )
    form = form.translate(DIGITS)
    form = "".join(char for char in form if not unicodedata.combining(char))
    return " ".join(re.findall(r"[^\W_]+", form))


def coordinate(point: Coord) -> Coord:
    lon, lat = point
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("Coordinates must be WGS84 longitude and latitude")
    return point


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class NearbyCursor(Contract):
    """Continue a page only for the same scope, filters and snapshot."""

    query_key: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    distance_m: Annotated[float, Field(ge=0, le=CONFIG["max_radius_m"], strict=True)]
    feature_id: FeatureRef


class Area(Contract):
    kind: Literal["point", "radius", "polygon"]
    center: Coord | None = None
    radius_m: Radius | None = None
    ring: Annotated[list[Coord], Field(min_length=4, max_length=CONFIG["max_polygon_vertices"])] | None = None

    @model_validator(mode="after")
    def validate_shape(self):
        if self.kind == "polygon":
            if self.center is not None or self.radius_m is not None or self.ring is None:
                raise ValueError("Polygon requires only a closed exterior ring")
            if self.ring[0] != self.ring[-1] or len(set(self.ring[:-1])) < 3:
                raise ValueError("Polygon must have three distinct vertices and a closed ring")
            for point in self.ring:
                coordinate(point)
        else:
            if self.center is None or self.ring is not None:
                raise ValueError("Point or radius requires one center")
            if (self.kind == "radius") != (self.radius_m is not None):
                raise ValueError("Radius is required only for a radius area")
            coordinate(self.center)
        return self


def local_connection(role: Literal["import", "runtime"]):
    import psycopg
    secret = json.loads((VAR / "core-db.json").read_bytes())
    return psycopg.connect(
        host="127.0.0.1", port=DB_PORT, dbname="palestine_geomind",
        user=f"geomind_{role}", password=secret[role], connect_timeout=5,
        options=f"-c statement_timeout={CONFIG['db_statement_timeout_ms']}",
    )
