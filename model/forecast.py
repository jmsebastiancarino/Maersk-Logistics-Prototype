"""Weekly demand forecast: seasonal-naive baseline vs LightGBM.

Direct 12-week forecast: every feature uses lags >= 12 weeks, so one model
covers the whole horizon without feeding predictions back in.
Output: data/forecast_output.json (read by the wireframe).
"""
import json
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "data"))
from generate_synthetic_data import calendar_flags  # noqa: E402

H = 12  # forecast horizon and holdout length (weeks)
MEASURES = ["orders", "pallets_in", "pallets_out", "trucks"]
HISTORY_WEEKS = 52

# --- Planning assumptions (illustrative) ---------------------------------
REF = json.loads((ROOT / "shared" / "reference.json").read_text())
PALLETS_PER_WORKER_WEEK = REF["planning"]["pallets_per_worker_week"]
TRUCK_SLOTS_PER_DOCK_WEEK = REF["planning"]["truck_slots_per_dock_week"]
WEEKLY_HANDLING_CAPACITY = {k: v["weekly_handling_capacity"] for k, v in REF["sites"].items()}
ASSUMPTIONS = {
    "pallets_per_worker_week": PALLETS_PER_WORKER_WEEK,
    "truck_slots_per_dock_week": TRUCK_SLOTS_PER_DOCK_WEEK,
    "pallets_per_truck": REF["planning"]["pallets_per_truck"],
    "weekly_handling_capacity": WEEKLY_HANDLING_CAPACITY,
}
FEATURE_LABELS = {
    "lag52": "Same week last year", "lag12": "Recent volume (12 wks ago)",
    "roll_12_15": "Recent volume (12 wks ago)", "woy": "Seasonality (week of year)",
    "month": "Seasonality (week of year)", "is_december": "December peak",
    "is_holiday": "Public holidays", "is_payday": "Payday weeks", "typhoon": "Typhoon disruption",
    "t": "Growth trend", "site": "Site", "segment": "Client segment",
}


def add_features(df: pd.DataFrame, y: str) -> pd.DataFrame:
    df = df.sort_values(["site", "segment", "week"]).copy()
    g = df.groupby(["site", "segment"])[y]
    df["lag12"] = g.shift(H)
    df["lag52"] = g.shift(52)
    df["roll_12_15"] = g.transform(lambda s: s.shift(H).rolling(4).mean())
    df["woy"] = df.week.dt.isocalendar().week.astype(int)
    df["month"] = df.week.dt.month
    df["is_december"] = (df.month == 12).astype(int)
    df["t"] = (df.week - df.week.min()).dt.days // 7
    for c in ["site", "segment"]:
        df[c] = df[c].astype("category")
    return df


FEATS = ["lag12", "lag52", "roll_12_15", "woy", "month", "is_december",
         "is_holiday", "is_payday", "typhoon", "t", "site", "segment"]


def fit(train: pd.DataFrame, y: str, alpha=None) -> lgb.LGBMRegressor:
    params = dict(n_estimators=400, learning_rate=0.03, num_leaves=15,
                  min_child_samples=10, subsample=0.9, subsample_freq=1, verbose=-1)
    if alpha is not None:
        params.update(objective="quantile", alpha=alpha)
    m = lgb.LGBMRegressor(**params)
    m.fit(train[FEATS], train[y])
    return m


def mape(a, f) -> float:
    a, f = np.asarray(a, float), np.asarray(f, float)
    return float(np.mean(np.abs(a - f) / np.maximum(a, 1)) * 100)


def main() -> None:
    raw = pd.read_csv(ROOT / "data" / "synthetic_weekly_volumes.csv", parse_dates=["week"])
    last = raw.week.max()
    future_weeks = pd.date_range(last + pd.Timedelta(weeks=1), periods=H, freq="W-MON")
    cal = calendar_flags(future_weeks)
    future = (cal.assign(key=1)
              .merge(raw[["site", "segment"]].drop_duplicates().assign(key=1), on="key")
              .drop(columns="key").assign(typhoon=0))  # typhoons unknown ahead: assume none

    rows, importance = [], {}
    for y in MEASURES:
        full = pd.concat([raw, future.assign(**{m: np.nan for m in MEASURES})], ignore_index=True)
        df = add_features(full, y).dropna(subset=["lag52"])
        hist = df[df.week <= last]
        cut = last - pd.Timedelta(weeks=H)
        train, test = hist[hist.week <= cut], hist[hist.week > cut]

        # Backtest on the last 12 actual weeks
        bt = fit(train, y)
        test = test.assign(model=bt.predict(test[FEATS]).clip(0), baseline=test["lag52"])

        # Refit on all history, forecast next 12 weeks with an 80% interval
        fut = df[df.week > last].copy()
        fut["model"] = fit(hist, y).predict(fut[FEATS]).clip(0)
        fut["p10"] = fit(hist, y, 0.1).predict(fut[FEATS]).clip(0)
        fut["p90"] = fit(hist, y, 0.9).predict(fut[FEATS]).clip(0)
        fut["p10"] = np.minimum(fut.p10, fut.model)
        fut["p90"] = np.maximum(fut.p90, fut.model)

        imp = pd.Series(bt.booster_.feature_importance("gain"), index=FEATS)
        imp = imp.groupby(imp.index.map(FEATURE_LABELS)).sum()
        importance[y] = (imp / imp.sum() * 100).round(1).sort_values(ascending=False).to_dict()

        recent = hist[hist.week > last - pd.Timedelta(weeks=HISTORY_WEEKS)]
        for part, kind in [(recent, "actual"), (test, "backtest"), (fut, "forecast")]:
            out = part[["week", "site", "segment"]].copy()
            out["measure"], out["kind"] = y, kind
            out["actual"] = part[y] if kind != "forecast" else np.nan
            for c in ["model", "baseline", "p10", "p90"]:
                out[c] = part[c] if c in part else np.nan
            rows.append(out)

    long = pd.concat(rows, ignore_index=True)
    long["site"] = long.site.astype(str)
    long["segment"] = long.segment.astype(str)

    # Pre-aggregate every filter combination (incl. "All") so the page needs no maths.
    # Note: summing p10/p90 across series overstates the interval width - fine for a wireframe.
    series = {}
    vals = ["actual", "model", "baseline", "p10", "p90"]
    for site in ["All sites", *sorted(long.site.unique())]:
        for seg in ["All segments", *sorted(long.segment.unique())]:
            sub = long
            if site != "All sites":
                sub = sub[sub.site == site]
            if seg != "All segments":
                sub = sub[sub.segment == seg]
            for (measure, kind), grp in sub.groupby(["measure", "kind"]):
                agg = grp.groupby("week")[vals].sum(min_count=1).reset_index()
                key = f"{site}|{seg}|{measure}"
                entry = series.setdefault(key, {})
                entry[kind] = [
                    {"week": w.strftime("%Y-%m-%d"),
                     **{v: (None if pd.isna(r[v]) else round(float(r[v]), 1)) for v in vals}}
                    for w, r in zip(agg.week, agg.to_dict("records"))
                ]
                if kind == "backtest":
                    entry["mape_model"] = round(mape(agg.actual, agg.model), 1)
                    entry["mape_baseline"] = round(mape(agg.actual, agg.baseline), 1)

    payload = {
        "generated_from": "synthetic data - illustrative only",
        "last_actual_week": last.strftime("%Y-%m-%d"),
        "horizon_weeks": H,
        "sites": sorted(raw.site.unique()),
        "segments": sorted(raw.segment.unique()),
        "measures": MEASURES,
        "assumptions": ASSUMPTIONS,
        "drivers": importance,
        "calendar": [{"week": w.strftime("%Y-%m-%d"), "is_holiday": int(h), "is_payday": int(p)}
                     for w, h, p in zip(cal.week, cal.is_holiday, cal.is_payday)],
        "series": series,
    }
    out = ROOT / "data" / "forecast_output.json"
    out.write_text(json.dumps(payload, separators=(",", ":")))
    (ROOT / "wireframe" / "forecast_output.json").write_text(out.read_text())  # copy for the page

    print(f"Wrote {out.name} ({out.stat().st_size/1e3:.0f} KB)")
    for m in MEASURES:
        e = series[f"All sites|All segments|{m}"]
        print(f"  {m:12s} MAPE model {e['mape_model']:5.1f}%  vs baseline {e['mape_baseline']:5.1f}%")


if __name__ == "__main__":
    main()
