"""Generate synthetic weekly warehouse volumes for the prototype.

ILLUSTRATIVE ONLY - no Maersk data. Output: data/synthetic_weekly_volumes.csv
Columns: week, site, segment, orders, pallets_in, pallets_out, trucks,
         is_holiday, is_payday, typhoon
"""
import json
from pathlib import Path
import numpy as np
import pandas as pd

rng = np.random.default_rng(42)
OUT = Path(__file__).parent / "synthetic_weekly_volumes.csv"

WEEKS = pd.date_range("2024-01-01", "2026-11-23", freq="W-MON")  # 152 weeks to latest actual

# Base weekly orders per site x segment (illustrative scale)
REF = json.loads((Path(__file__).resolve().parent.parent / "shared" / "reference.json").read_text())
SITES = {k: v["volume_scale"] for k, v in REF["sites"].items()}
SEGMENTS = {
    "FMCG": {"base": 900, "dec_peak": 0.45, "payday": 0.10, "pallets_per_order": 1.6},
    "F&B": {"base": 650, "dec_peak": 0.55, "payday": 0.08, "pallets_per_order": 1.3},
    "Healthcare": {"base": 300, "dec_peak": 0.10, "payday": 0.02, "pallets_per_order": 0.8},
    "Retail": {"base": 500, "dec_peak": 0.60, "payday": 0.12, "pallets_per_order": 1.1},
}
# Typhoon exposure by site (Visayas/Luzon higher)
TYPHOON_EXPOSURE = {k: v["typhoon_exposure"] for k, v in REF["sites"].items()}

# PH holidays (week containing the date)
HOLIDAYS = pd.to_datetime([
    "2024-01-01", "2024-03-28", "2024-03-29", "2024-04-09", "2024-05-01", "2024-06-12",
    "2024-08-26", "2024-11-01", "2024-11-30", "2024-12-25", "2024-12-30",
    "2025-01-01", "2025-01-29", "2025-04-17", "2025-04-18", "2025-05-01", "2025-06-12",
    "2025-08-25", "2025-11-01", "2025-11-30", "2025-12-25", "2025-12-30",
    "2026-01-01", "2026-02-17", "2026-04-02", "2026-04-03", "2026-05-01", "2026-06-12",
    "2026-08-31", "2026-11-01", "2026-11-30", "2026-12-25", "2026-12-30",
    "2027-01-01", "2027-02-06", "2027-03-25", "2027-03-26",
])


def calendar_flags(weeks: pd.DatetimeIndex) -> pd.DataFrame:
    """Holiday and payday (15th / month-end inside the week) flags."""
    df = pd.DataFrame({"week": weeks})
    end = weeks + pd.Timedelta(days=6)
    df["is_holiday"] = [int(((HOLIDAYS >= s) & (HOLIDAYS <= e)).any()) for s, e in zip(weeks, end)]
    df["is_payday"] = [
        int(any(d.day == 15 or d.is_month_end for d in pd.date_range(s, e))) for s, e in zip(weeks, end)
    ]
    return df


def typhoon_weeks(weeks: pd.DatetimeIndex) -> np.ndarray:
    """Random typhoon shocks, mostly Jul-Nov. Same national events for all sites."""
    p = np.where(weeks.month.isin([7, 8, 9, 10, 11]), 0.12, 0.01)
    return (rng.random(len(weeks)) < p).astype(int)


def main() -> None:
    cal = calendar_flags(WEEKS)
    storms = typhoon_weeks(WEEKS)
    t = np.arange(len(WEEKS))
    woy = WEEKS.isocalendar().week.to_numpy().astype(float)
    rows = []
    for site, s_scale in SITES.items():
        for seg, p in SEGMENTS.items():
            trend = 1 + 0.0015 * t  # ~8% annual growth
            seasonal = 1 + 0.08 * np.sin(2 * np.pi * woy / 52)
            # December peak ramps up from mid-Nov, then a January dip
            dec = np.where(WEEKS.month == 12, p["dec_peak"], 0)
            dec = dec + np.where((WEEKS.month == 11) & (WEEKS.day >= 15), p["dec_peak"] * 0.5, 0)
            jan_dip = np.where((WEEKS.month == 1) & (WEEKS.day <= 14), -0.15, 0)
            payday = cal["is_payday"].to_numpy() * p["payday"]
            holiday = cal["is_holiday"].to_numpy() * -0.12
            typhoon = storms * -0.30 * TYPHOON_EXPOSURE[site]
            rebound = np.roll(storms, 1) * 0.12 * TYPHOON_EXPOSURE[site]  # catch-up week after
            noise = rng.normal(0, 0.05, len(WEEKS))
            mult = trend * seasonal * (1 + dec + jan_dip + payday + holiday + typhoon + rebound + noise)
            orders = np.maximum(0, p["base"] * s_scale * mult).round()
            pallets_out = (orders * p["pallets_per_order"] * rng.normal(1, 0.03, len(WEEKS))).round()
            # Inbound leads outbound by ~2 weeks (stock build before peak)
            pallets_in = (np.roll(pallets_out, -2) * rng.normal(1.0, 0.04, len(WEEKS))).round()
            pallets_in[-2:] = pallets_out[-2:]
            trucks = np.ceil(pallets_out / 22)  # 22 pallets per truck
            rows.append(pd.DataFrame({
                "week": WEEKS.date, "site": site, "segment": seg, "orders": orders.astype(int),
                "pallets_in": pallets_in.astype(int), "pallets_out": pallets_out.astype(int),
                "trucks": trucks.astype(int), "is_holiday": cal["is_holiday"], "is_payday": cal["is_payday"],
                "typhoon": storms,
            }))
    df = pd.concat(rows, ignore_index=True)
    df.to_csv(OUT, index=False)
    print(f"Wrote {len(df):,} rows, {df.week.min()} to {df.week.max()} -> {OUT.name}")


if __name__ == "__main__":
    main()
