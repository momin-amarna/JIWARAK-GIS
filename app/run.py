"""Start the academic database and the local JIWARAK GIS HTTP server."""

import argparse
import os

import uvicorn

from app.local_model import DEFAULT_MODEL_MODE
from app.pg_runtime import manage


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=("8b-thinking", "4b-thinking", "4b"), default=DEFAULT_MODEL_MODE)
    args = parser.parse_args()
    manage("start")
    os.environ["GEOMIND_MODEL"] = args.model
    uvicorn.run("app.web:app", host="127.0.0.1", port=8765, access_log=False)
