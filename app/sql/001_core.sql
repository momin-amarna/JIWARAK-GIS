CREATE SCHEMA IF NOT EXISTS geo;
CREATE SCHEMA IF NOT EXISTS stats;
CREATE SCHEMA IF NOT EXISTS catalog;
CREATE TABLE IF NOT EXISTS geo.feature (
    feature_id text PRIMARY KEY, layer text NOT NULL, source_type text,
    source_id text, original_name text NOT NULL, search_name text NOT NULL,
    tags jsonb NOT NULL, kind text, geom geometry(Geometry,4326) NOT NULL,
    geom_m geometry(Geometry,32636) NOT NULL
);
CREATE INDEX IF NOT EXISTS feature_geo_idx ON geo.feature USING gist(geom);
CREATE INDEX IF NOT EXISTS feature_metric_idx ON geo.feature USING gist(geom_m);
CREATE INDEX IF NOT EXISTS feature_kind_idx ON geo.feature(kind);
CREATE INDEX IF NOT EXISTS feature_name_idx ON geo.feature(search_name text_pattern_ops)
    WHERE search_name <> '';
CREATE TABLE IF NOT EXISTS stats.population (
    code text NOT NULL, label text NOT NULL, search_name text NOT NULL, year integer NOT NULL,
    series text NOT NULL CHECK (series IN ('census','projection')), value bigint NOT NULL CHECK (value >= 0),
    source text NOT NULL, url text NOT NULL, page integer,
    PRIMARY KEY (code, year, series)
);
CREATE TABLE IF NOT EXISTS catalog.dataset (
    id text PRIMARY KEY, title text NOT NULL, licence text NOT NULL, coverage text NOT NULL, url text NOT NULL
);
REVOKE ALL ON SCHEMA geo,stats,catalog FROM PUBLIC;
GRANT USAGE ON SCHEMA geo,stats,catalog TO geomind_runtime;
GRANT SELECT ON geo.feature,stats.population,catalog.dataset TO geomind_runtime;
