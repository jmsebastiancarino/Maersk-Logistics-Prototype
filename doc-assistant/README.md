# Delivery Paperwork Assistant (prototype)

Reads scanned delivery receipts / proof of delivery (DR/POD) into structured data, flags exceptions against the sales order, and answers questions from the SOPs and client and haulier agreements with cited sections (RAG).

> **Synthetic documents only.** The 3PL, clients, consignees, hauliers and agreements are fictional. No Maersk data.

## Pieces

| Path | What it does |
|---|---|
| `corpus/generate_scans.py` | Makes 40 scanned-looking DRs (handwritten quantities, Taglish remarks, stamps, unsigned copies), `expected_orders.csv` (the order system) and `ground_truth.json` (for evaluation) |
| `kb/` | Knowledge base: delivery SOP, two client agreements, haulier terms |
| `pipeline/extract.py` | Claude vision reads each scan into a fixed schema with per-field confidence, then rule checks flag shortage, damage, late (client-specific windows), unsigned, and >10% escalations. Fields below 80% confidence go to human review |
| `pipeline/rag.py` | Splits the KB by section, BM25 retrieval, answers grounded in retrieved passages plus any DR named in the question. Includes a 17-question retrieval test (hit@1, hit@3) |
| `app/index.html` | Interface: Inbox (scan beside extracted fields), Ask the SOPs, Summary (haulier exception rates, retrieval test) |
| `app/server.py` | Local FastAPI server for live mode; keeps the API key server-side |

## Run

From the repo root (venv from the main README):

```bash
cd doc-assistant
../.venv/bin/python corpus/generate_scans.py
../.venv/bin/python pipeline/extract.py          # demo mode (simulated reads, no API cost)
../.venv/bin/python pipeline/rag.py              # build chunks + retrieval test
python3 -m http.server 8010                      # demo: open http://localhost:8010/app/
```

### Live mode (calls Claude, costs money)

1. Put `ANTHROPIC_API_KEY=...` in `doc-assistant/.env` (git-ignored), or run `ant auth login`.
2. `../.venv/bin/python pipeline/extract.py --live` reads all 40 scans with Claude and measures real exception precision and recall against `ground_truth.json`.
3. `../.venv/bin/uvicorn app.server:app --port 8010` and open `http://localhost:8010/app/`: questions are answered by Claude from the cited passages.

## Demo mode vs live mode

| | Demo | Live |
|---|---|---|
| Extraction | Simulated from known values with realistic misreads (labelled) | Claude reads the image |
| Retrieval | Same BM25 in the browser | Same BM25 on the server |
| Answers | Assembled from the top passage and DR record, no language model | Claude writes the answer with citations |
| Metrics | Retrieval hit@k is real; extraction accuracy pending | All real |
