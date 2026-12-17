# جِوارك GIS — JIWARAK GIS

اعرف المكان قبل أن تختاره.

JIWARAK GIS is an Arabic, local-first spatial assistant for Ramallah and Al-Bireh Governorate. Choose a location or draw a polygon to explore nearby services, compare distances, measure coverage and find the nearest facility for each feature in a group.

The RTL Leaflet interface talks to FastAPI. Qwen3 selects typed tools over local MCP. PostGIS executes bounded spatial queries with a read-only role. FAISS retrieves reviewed Arabic summaries with page citations. SQLite preserves conversations and map state on this computer.

## Windows x64 setup

If setup fails, stop and retain the error. Do not delete the cluster, credentials or history, or repeat initialization over existing files. Back up the installation after a clean stop. Check the path, port and database roles before any manual recovery. Use a separate empty folder and a free project port for a fresh installation.

Use a writable private folder on a local disk. The reference environment uses Python 3.14.11 x64, PostgreSQL 14.24 with PostGIS 3.6.2 under `C:\Program Files\PostgreSQL\14`, Ollama 0.40.21 and 16 GB RAM. Use a normal Windows account. Allow at least 12 GB free for extracted assets, setup and database files.

1. Extract the Windows Ollama distribution with `ollama.exe` and its companion `lib` directory under `var\tools\ollama-v0.40.21\`. Keep the standalone Ollama service closed.
2. Extract the separate `JIWARAK-Qwen-models.zip` into this project root. Check that `var\ollama\models\manifests` and `var\ollama\models\blobs` exist. Use the supplied Qwen3 4B Q4_K_M and Qwen3 Embedding 0.6B Q8_0 models.
3. Run these commands once from the project root in PowerShell. The dependency install needs access to the pinned wheels. For a local wheel directory, add `--no-index --find-links C:\wheels` to the pip command.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.txt
.\.venv\Scripts\python.exe -m app.pg_runtime init
.\.venv\Scripts\python.exe -m app.pg_runtime start
.\.venv\Scripts\python.exe -m app.import_data
```

The first two database commands create and start a private PostgreSQL cluster on 127.0.0.1:55439. The importer checks file hashes and PostGIS availability, creates the database and roles, then loads 355,204 spatial records, 891 population rows and two catalog entries. Confirm all three counts. Never repeat initialization or import on an existing installation.

## Run

If another copy is running, stop its web server and its own database first. Each installation keeps its own data and conversation history. Never copy credentials between folders.

After setup, double-click `START.cmd` or run the command below. Both start this installation's database if needed. Use the tested non-thinking 4B mode. The separate model archive does not include the optional 8B model.

```powershell
.\.venv\Scripts\python.exe -m app.run --model 4b
```

Open [the application](http://127.0.0.1:8765/) in a modern browser. Select a point and use a service shortcut, or ask **ما عدد سكان محافظة رام الله والبيرة حسب تعداد 2017؟**. Use the direct tools for advanced analysis. The model uses port 11434 temporarily and requires at least 5.2 GiB of commit headroom and 4 GiB of available RAM before loading. If a guard stops a request, free resources and retry.

Check [health](http://127.0.0.1:8765/api/health) for a PostGIS version, read-only access and a verified document index. Model readiness is checked on demand. After requests finish, press Ctrl+C in the server window, then stop this installation's database from the project root.

```powershell
.\.venv\Scripts\python.exe -m app.pg_runtime stop
```

Keep generated files in `var` private. They include database credentials, local conversations and runtime diagnostics. Only the packaged Leaflet assets and FAISS indexes belong in version control there.

## Runtime settings

`config/runtime.defaults.json` includes descriptive values. Changing these entries alone does not change runtime behavior.

- The local runner enforces the provider, endpoint, model lifecycle and network policy (`llm_provider`, `llm_base_url`, `llm_reference_model`, `llm_max_concurrent_requests`, `llm_max_loaded_models`, `llm_allow_cloud`, `allow_external_runtime_network`).
- SQL and map code define the coordinate systems and map limits (`storage_srid`, `measurement_srid`, `max_map_features_per_response`).
- The planner allows up to nine steps per plan, including at most four analytical steps. Retrieval searches the full index and returns up to two passages. `max_total_tool_calls` and `rag_top_k` are descriptive. The application reads limits such as `max_radius_m` and `max_analytic_steps` directly.

## Interpretation

Distances are straight-line measurements in EPSG:32636. The December 2026 OSM snapshot is incomplete by nature. A/B/C overlays are exploratory and cannot establish title, zoning or development rights. Population figures refer to published geographic units. See [sources and licenses](SOURCES.md) for attribution, data scope and distribution limits.
