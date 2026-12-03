#!/usr/bin/env bash
# Rebuild every synthetic dataset, model output and test result, in order.
# Demo mode only: makes no API calls. Run from the repo root after setting up .venv.
set -euo pipefail
cd "$(dirname "$0")"
PY=.venv/bin/python

echo "1/7 Synthetic weekly volumes";      $PY data/generate_synthetic_data.py
echo "2/7 Demand forecast";               $PY model/forecast.py
echo "3/7 Synthetic delivery receipts";   rm -f doc-assistant/corpus/scans/*.jpg; $PY doc-assistant/corpus/generate_scans.py
echo "4/7 Read receipts (demo mode)";     $PY doc-assistant/pipeline/extract.py | tail -1
echo "5/7 Knowledge base + retrieval test"; $PY doc-assistant/pipeline/rag.py
echo "6/7 Join forecast and paperwork";   $PY ops-assistant/pipeline/joins.py | head -4
echo "7/7 Ask box test";                  node ops-assistant/pipeline/eval_ask.mjs
echo "Done. Serve the repo root (python3 -m http.server 8030) and open /ops-assistant/app/"
