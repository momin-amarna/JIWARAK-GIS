# Sources and license notices

This package is prepared for academic review. No public software license is granted here for the project's own code. Keep third-party attribution with the relevant files. The model archive is a separate distribution. Installed software and Python wheels retain their own license terms.

## Data

- **Geography.** © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), via [Geofabrik](https://download.geofabrik.de/asia/israel-and-palestine.html), 9 December 2026. The adapted spatial database in `data/geo.feature-*.csv.gz` is available under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). The files form one ordered snapshot with UTF-8 PostgreSQL CSV columns as defined in `app/sql/001_core.sql`. Geometry is stored as EWKB in geographic and projected coordinates. The study area is based on relation 4733525. Relations 3791783, 3791784 and 3791785 provide exploratory A/B/C geometry. The projection includes selected public classification, identity, place and name fields. Contact and operator tags are omitted. Phone numbers embedded in four names are excluded from the shared projection. Identifiers and geometry are retained.
- **Population.** Palestinian Central Bureau of Statistics (PCBS), [2017 census, book 2498, table 8](https://www.pcbs.gov.ps/Downloads/book2498.pdf) and [indicator 701](https://microdata.pcbs.gov.ps/statisticsIndicatorsTables.aspx?lang=en&table_id=701). The attributed aggregate series in `data/stats.population.csv.gz` retain published geographic units. Census counts and projections are distinct. Refer to the [PCBS dissemination policy](https://pcbs.gov.ps/Portals/_Rainbow/Documents/PCBS-SHORT%20VERSION-Dissemination%20Policy.pdf). No microdata are included.

### Documents and page references

- **Document retrieval.** The packaged indexes represent short Arabic summaries with physical page references, including PCBS [2498](https://www.pcbs.gov.ps/Downloads/book2498.pdf) and [2460](https://www.pcbs.gov.ps/Downloads/book2460.pdf). Original document hashes in `docs/core_snapshot_manifest.json` identify upstream inputs. Runtime does not need the PDFs or the source GeoPackage.
- **Planning.** Orhan Niksic, Nur Nasser Eddin and Massimiliano Cali, World Bank, [Area C and the Future of the Palestinian Economy, p. 43](https://documents1.worldbank.org/curated/en/257131468140639464/pdf/Area-C-and-the-future-of-the-Palestinian-economy.pdf#page=43), [CC BY 3.0 IGO](https://creativecommons.org/licenses/by/3.0/igo/). The project's Arabic summary is an adaptation. The World Bank does not endorse it.
- **Registration.** Palestinian Ministry of Finance, [Second Real Estate Registration Project, Stakeholder Engagement Plan, p. 4](https://documents1.worldbank.org/curated/en/099052225065079533/pdf/P507514-f8ca1b82-6b46-468c-921e-5a9b13c7b3c7.pdf#page=4). A factual summary and citation are included. The source document is excluded. See the [repository terms](https://www.worldbank.org/ext/en/legal/terms-conditions/reproduction-and-use).

## Components

- The project owner supplied the JIWARAK GIS logo for this application. No separate reuse license is granted.

- [Leaflet 1.9.4](https://leafletjs.com/) is bundled with its [BSD-2-Clause notice](var/web/leaflet/LICENSE). The facility symbols are inline SVG paths in the local interface.
- The separate model archive contains the pinned Ollama packages for [Qwen3-4B](https://huggingface.co/Qwen/Qwen3-4B) and [Qwen3-Embedding-0.6B](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B) from the Qwen team under Apache-2.0, with the license text.
- External prerequisites include [Python](https://docs.python.org/3/license.html), [PostgreSQL](https://www.postgresql.org/about/licence/), [PostGIS](https://postgis.net/documentation/faq/license/) and [Ollama 0.40.21](https://github.com/ollama/ollama/releases/tag/v0.40.21). Their installers, runtimes and bundled vendor libraries are excluded.

### Python dependencies

The following declared licenses are taken from the pinned installed Python distributions. Review individual packages for bundled components before redistributing binaries.

| Package | Version | Declared license |
| --- | --- | --- |
| [FastAPI](https://pypi.org/project/FastAPI/0.166.0/) | 0.166.0 | MIT |
| [annotated-doc](https://pypi.org/project/annotated-doc/0.0.7/) | 0.0.7 | MIT |
| [psycopg](https://pypi.org/project/psycopg/3.3.10/) | 3.3.10 | LGPL-3.0-only |
| [psycopg-binary](https://pypi.org/project/psycopg-binary/3.3.10/) | 3.3.10 | LGPL-3.0-only |
| [tzdata](https://pypi.org/project/tzdata/2026.6/) | 2026.6 | Apache-2.0 |
| [annotated-types](https://pypi.org/project/annotated-types/0.8.0/) | 0.8.0 | MIT |
| [anyio](https://pypi.org/project/anyio/4.16.0/) | 4.16.0 | MIT |
| [attrs](https://pypi.org/project/attrs/26.1.0/) | 26.1.0 | MIT |
| [cffi](https://pypi.org/project/cffi/2.1.1/) | 2.1.1 | MIT-0 |
| [click](https://pypi.org/project/click/8.5.1/) | 8.5.1 | BSD-3-Clause |
| [cryptography](https://pypi.org/project/cryptography/51.0.1/) | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| [faiss-cpu](https://pypi.org/project/faiss-cpu/1.16.1/) | 1.16.1 | MIT |
| [h11](https://pypi.org/project/h11/0.16.0/) | 0.16.0 | MIT |
| [httpcore2](https://pypi.org/project/httpcore2/2.18.1/) | 2.18.1 | BSD-3-Clause |
| [httpx2](https://pypi.org/project/httpx2/2.18.1/) | 2.18.1 | BSD-3-Clause |
| [idna](https://pypi.org/project/idna/3.22/) | 3.22 | BSD-3-Clause |
| [jsonschema](https://pypi.org/project/jsonschema/4.26.0/) | 4.26.0 | MIT |
| [jsonschema-specifications](https://pypi.org/project/jsonschema-specifications/2025.9.1/) | 2025.9.1 | MIT |
| [mcp](https://pypi.org/project/mcp/2.3.0/) | 2.3.0 | MIT |
| [mcp-types](https://pypi.org/project/mcp-types/2.3.0/) | 2.3.0 | MIT |
| [numpy](https://pypi.org/project/numpy/2.5.5/) | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| [opentelemetry-api](https://pypi.org/project/opentelemetry-api/1.46.1/) | 1.46.1 | Apache-2.0 |
| [packaging](https://pypi.org/project/packaging/26.4/) | 26.4 | Apache-2.0 OR BSD-2-Clause |
| [pycparser](https://pypi.org/project/pycparser/3.12/) | 3.12 | BSD-3-Clause |
| [pydantic](https://pypi.org/project/pydantic/2.14.4/) | 2.14.4 | MIT |
| [pydantic-core](https://pypi.org/project/pydantic-core/2.50.5/) | 2.50.5 | MIT |
| [pyjwt](https://pypi.org/project/pyjwt/2.15.1/) | 2.15.1 | MIT |
| [python-multipart](https://pypi.org/project/python-multipart/0.0.34/) | 0.0.34 | Apache-2.0 |
| [pywin32](https://pypi.org/project/pywin32/312/) | 312 | PSF |
| [referencing](https://pypi.org/project/referencing/0.37.0/) | 0.37.0 | MIT |
| [rpds-py](https://pypi.org/project/rpds-py/2026.9.1/) | 2026.9.1 | MIT |
| [sse-starlette](https://pypi.org/project/sse-starlette/3.7.1/) | 3.7.1 | BSD-3-Clause |
| [starlette](https://pypi.org/project/starlette/1.10.0/) | 1.10.0 | BSD-3-Clause |
| [truststore](https://pypi.org/project/truststore/0.10.5/) | 0.10.5 | MIT |
| [typing-extensions](https://pypi.org/project/typing-extensions/4.16.0/) | 4.16.0 | PSF-2.0 |
| [typing-inspection](https://pypi.org/project/typing-inspection/0.4.5/) | 0.4.5 | MIT |
| [uvicorn](https://pypi.org/project/uvicorn/0.56.0/) | 0.56.0 | BSD-3-Clause |
