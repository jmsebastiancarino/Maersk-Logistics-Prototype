# Maersk PH Operations Assistant – Capstone Prototype

Prototype for an AIM MAIDA 2027 capstone pitch to Maersk Philippines. It shows AI as a layer on top of existing systems: it joins a demand forecast, haulier performance and scanned delivery paperwork to answer the questions an operations supervisor asks on a Monday.

> **Synthetic data only.** Every figure, site volume, client, consignee, haulier, document and agreement is generated or written for illustration. No Maersk data is used. The Maersk-branded pages are for local demos only and are not an official Maersk tool.

## What it answers

| Question | Where | How |
|---|---|---|
| How busy will each site be over the next 12 weeks? | Demand & capacity | LightGBM weekly forecast with an 80% range, against a "same week last year" baseline |
| How many staff, trucks and dock doors do we need? | This week, Demand & capacity | Forecast converted with stated planning assumptions |
| Which haulier should carry peak-week volume? | This week, Demand & capacity | Haulier scorecard from receipts, with flags from the haulier agreement; peak-week truck plan with a surge limit |
| Which delivery receipts need action? | Delivery paperwork | AI reads scanned receipts, checks them against the sales order, sends low-confidence reads to a person |
| What do the rules say, and what's the deadline? | Ask | Search over the SOP and agreements (RAG), answers cite the section; receipt questions apply the client's own rules |

## Results on the synthetic data

| Measure | Result | Notes |
|---|---|---|
| Forecast error, 12-week holdout (pallets out, all sites) | **5.5%** vs 9.4% baseline | MAPE; about 41% lower error |
| Ask box: number questions | **11/11** routed and exact | Figures come from data, not from the language model |
| Ask box: rule questions | **16/17** right section in top 3 | Miss: keyword search doesn't link "sign" to "signature" (embeddings would) |
| Receipt exception detection | Pending a live run | Demo mode simulates the AI reads, so its 100% only tests the rules |

## The scenario built into the data

- December peak: all 4 sites go above 95% handling capacity in the first weeks of the forecast (Cebu up to 117%).
- **Bayside Haulage is designed to be the weaker haulier**: exceptions on 33% of trips, on-time 85%, unsigned 11%. Two flags under the haulier agreement mean its peak-week share is cut by up to half.
- At Cebu, the only other haulier can grow by at most 50%, so some Bayside trucks stay. The plan points to needing another haulier there.
- One client (Luntian Foods) has a 4:00 PM delivery window, stricter than the 5:00 PM standard, so the rules catch late deliveries that a generic check would miss.

## Structure

| Folder | Contents |
|---|---|
| `shared/reference.json` | Sites, capacities, hauliers, clients and every planning assumption, used by all parts |
| `data/`, `model/` | Synthetic weekly volumes and the LightGBM forecast |
| `doc-assistant/` | Synthetic receipt scans, knowledge base (SOP, agreements), extraction and retrieval pipelines ([README](doc-assistant/README.md)) |
| `ops-assistant/` | Joins (scorecard, truck plan, workload), the Ask logic and its tests, and the combined app |
| `wireframe/` | The first forecast-only wireframes (greyscale and branded) |

## Run

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run_all.sh                         # rebuilds all data, outputs and tests (no API calls)
python3 -m http.server 8030          # then open http://localhost:8030/ops-assistant/app/
```

`run_all.sh` is deterministic: running it again reproduces every file exactly.

### Live mode (optional, costs money)

Put `ANTHROPIC_API_KEY=...` in `doc-assistant/.env` (git-ignored). Then:

- `.venv/bin/python doc-assistant/pipeline/extract.py --live` has Claude read all 80 scans and measures real exception precision and recall.
- `cd ops-assistant/app && ../../.venv/bin/uvicorn server:app --port 8020`, then open `http://localhost:8020/ops-assistant/app/`. Claude writes Ask answers from the same facts and passages, and is told never to change a figure.

## Assumptions to check with Maersk PH

All in `shared/reference.json`:

- 240 pallet moves per worker per week; 22 pallets per truck; 60 truck slots per dock door per week; 2 drops per truck
- Weekly handling capacity per site (Calamba 9,500 pallet moves; others scaled)
- Paperwork minutes per receipt: 6 manual, 1 when the AI read is clean, 5 when it needs review
- Haulier rules: on-time below 90%, unsigned above 10%, exceptions above network average; 2 flags to shift, 50% share cut, 50% surge limit
