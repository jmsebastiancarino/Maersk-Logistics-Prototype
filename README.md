# Maersk Logistics Prototype – Warehouse Demand Forecasting

Wireframe prototype for an AIM MAIDA 2027 capstone pitch to Maersk Philippines.

**Question it answers:** How many orders, pallets and trucks will each warehouse handle over the next 12 weeks, and what does that mean for staffing and capacity?

> **Synthetic data only.** All figures are generated for illustration. No Maersk data is used. Site names are illustrative.

## Structure

| Folder | Contents |
|---|---|
| `data/` | Synthetic data generator and outputs |
| `model/` | Forecast model (seasonal-naive baseline vs LightGBM) |
| `wireframe/` | Single-page HTML wireframe that reads `forecast_output.json` |

## Run

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python data/generate_synthetic_data.py
.venv/bin/python model/forecast.py
cd wireframe && python3 -m http.server 8000   # open http://localhost:8000
```

## Approach

1. **Data:** 3 years of weekly volumes for 4 sites × 4 client segments, with trend, payday weeks, December peak, PH holidays, typhoon disruptions and noise.
2. **Model:** a seasonal-naive baseline (same week last year, a stand-in for the current Excel method) against LightGBM using lag, calendar, holiday and typhoon features. The last 12 weeks are held out to measure accuracy (MAPE). Then 12 weeks are forecast with an 80% interval.
3. **Actions:** forecasts are converted into headcount, truck slots and pallet capacity use, based on the assumptions stated in `model/forecast.py`.
