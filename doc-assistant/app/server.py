"""Local server for live mode. Serves the page and calls Claude server-side,
so the API key never reaches the browser.

  ../.venv/bin/uvicorn app.server:app --port 8010     (run from doc-assistant/)
  then open http://localhost:8010/app/

Without this server (plain static hosting) the page runs in demo mode.
"""
import json
import sys
import tempfile
from collections import defaultdict
import csv
from pathlib import Path

from fastapi import FastAPI, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import extract  # noqa: E402
import rag  # noqa: E402

app = FastAPI()
INDEX = rag.BM25(rag.build_chunks())


class Ask(BaseModel):
    question: str


@app.get("/api/health")
def health():
    return {"live": True, "model": rag.MODEL}


@app.post("/api/ask")
def ask(body: Ask):
    passages = INDEX.search(body.question, 4)
    records = rag.find_records(body.question)
    return {"answer": rag.answer_live(body.question, passages, records),
            "passages": passages, "records": [r["dr_number"] for r in records]}


@app.post("/api/extract")
async def extract_upload(file: UploadFile):
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
        tmp.write(await file.read())
    rec = extract.extract_live(Path(tmp.name))
    orders = defaultdict(list)
    with open(ROOT / "corpus" / "expected_orders.csv") as f:
        for row in csv.DictReader(f):
            orders[row["dr_number"]].append(row)
    rec.update(extract.check(rec, orders.get(rec.get("dr_number"), [])))
    return rec


app.mount("/", StaticFiles(directory=ROOT), name="static")
