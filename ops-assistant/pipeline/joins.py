"""Join the demand forecast with delivery paperwork results.

Reads:   data/forecast_output.json                     (12-week forecast by site)
         doc-assistant/app/data/extractions.json       (receipts read + exceptions)
         shared/reference.json                         (sites, hauliers, assumptions)
Writes:  ops-assistant/app/data/ops_summary.json

Three outputs, all per site and week where it applies:
  1. Haulier scorecard   - trips, exception, on-time and unsigned rates, contract flags
  2. Peak-week truck plan - forecast trucks split across hauliers; in peak weeks a haulier
                            with enough contract flags loses part of its share to the others
  3. Paperwork workload  - expected receipts, exceptions, review items and staff hours

Synthetic data only. Rates come from 48 receipts, so treat them as illustrative.
"""
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
REF = json.loads((ROOT / "shared" / "reference.json").read_text())
P = REF["planning"]
RULES = P["haulier_rules"]
MIN = P["paperwork_minutes"]
OUT = ROOT / "ops-assistant" / "app" / "data" / "ops_summary.json"


def rate(n, d):
    return round(n / d, 3) if d else None


def scorecard(records):
    net_rate = sum(bool(r["exceptions"]) for r in records) / len(records)
    rows = {}
    for h in REF["hauliers"]:
        t = [r for r in records if r["haulier"] == h]
        n = len(t)
        c = Counter(e for r in t for e in r["exceptions"])
        exc = rate(sum(bool(r["exceptions"]) for r in t), n)
        on_time = rate(n - c["late"], n)
        unsigned = rate(c["unsigned"], n)
        flags = []
        if on_time is not None and on_time < RULES["min_on_time"]:
            flags.append(f"On-time {on_time:.0%} is below {RULES['min_on_time']:.0%} (HSA-01 §3)")
        if unsigned is not None and unsigned > RULES["max_unsigned"]:
            flags.append(f"Unsigned receipts {unsigned:.0%} are above {RULES['max_unsigned']:.0%} (HSA-01 §5)")
        if exc is not None and exc > net_rate:
            flags.append(f"Exception rate {exc:.0%} is above the network average {net_rate:.0%}")
        action = "shift" if len(flags) >= RULES["flags_to_shift"] else ("watch" if flags else "ok")
        rows[h] = {"trips": n, "exception_rate": exc, "on_time_rate": on_time, "unsigned_rate": unsigned,
                   "shortage": c["shortage"], "damage": c["damage"], "late": c["late"], "unsigned": c["unsigned"],
                   "review_rate": rate(sum(r["status"] == "review" for r in t), n),
                   "by_site": dict(Counter(r["origin_site"] for r in t)),
                   "flags": flags, "action": action}
    return rows, round(net_rate, 3)


def site_shares(records):
    """Each haulier's share of trips at each site, from the receipts."""
    shares = {}
    for site in REF["sites"]:
        c = Counter(r["haulier"] for r in records if r["origin_site"] == site)
        tot = sum(c.values())
        shares[site] = {h: round(n / tot, 3) for h, n in c.items()} if tot else {}
    return shares


def forecast_weeks(fc, site):
    get = lambda m: fc["series"][f"{site}|All segments|{m}"]["forecast"]
    trucks, pin, pout = get("trucks"), get("pallets_in"), get("pallets_out")
    cap = REF["sites"][site]["weekly_handling_capacity"]
    out = []
    for t, i, o in zip(trucks, pin, pout):
        moves = i["model"] + o["model"]
        out.append({"week": t["week"], "trucks": round(t["model"]), "pallet_moves": round(moves),
                    "capacity_use": round(moves / cap, 3),
                    "headcount": -(-round(moves) // P["pallets_per_worker_week"]),
                    "peak": moves / cap > P["peak_capacity_threshold"]})
    return out


def truck_plan(fc, shares, score):
    plan = {}
    for site in REF["sites"]:
        base = shares[site]
        risky = [h for h in base if score[h]["action"] == "shift"]
        others = [h for h in base if h not in risky]
        weeks = []
        for w in forecast_weeks(fc, site):
            alloc = {h: s for h, s in base.items()}
            note = None
            if w["peak"] and risky:
                if others:
                    # Move part of the risky share, but no receiving haulier grows beyond its surge limit
                    want = sum(alloc[h] * RULES["peak_share_cut"] for h in risky)
                    room = sum(base[h] * RULES["max_surge"] for h in others)
                    moved = min(want, room)
                    risky_tot = sum(base[h] for h in risky)
                    for h in risky:
                        alloc[h] -= moved * base[h] / risky_tot
                    o_tot = sum(base[h] for h in others)
                    for h in others:
                        alloc[h] += moved * base[h] / o_tot
                    note = (f"Peak week: move {round(moved * w['trucks'])} trucks from {', '.join(risky)}"
                            + (f"; others at surge limit, {round((want - moved) * w['trucks'])} trucks stay"
                               if want > moved + 1e-9 else ""))
                else:
                    note = f"Peak week: no alternative haulier to {', '.join(risky)} at {site}"
            trucks = {h: round(w["trucks"] * s) for h, s in alloc.items()}
            base_trucks = {h: round(w["trucks"] * s) for h, s in base.items()}
            exp = lambda tr: round(sum(n * P["drops_per_truck"] * (score[h]["exception_rate"] or 0)
                                       for h, n in tr.items()), 1)
            weeks.append(w | {"haulier_trucks": trucks, "baseline_trucks": base_trucks,
                              "expected_exceptions": exp(trucks), "baseline_exceptions": exp(base_trucks),
                              "note": note})
        plan[site] = {"shares": base, "weeks": weeks}
    return plan


def workload(plan, records):
    review_rate = sum(r["status"] == "review" for r in records) / len(records)
    out = {}
    for site, p in plan.items():
        rows = []
        for w in p["weeks"]:
            drs = w["trucks"] * P["drops_per_truck"]
            review = drs * review_rate
            manual_h = drs * MIN["manual_per_dr"] / 60
            ai_h = ((drs - review) * MIN["ai_clean_per_dr"] + review * MIN["ai_review_per_dr"]) / 60
            rows.append({"week": w["week"], "receipts": drs, "expected_exceptions": w["expected_exceptions"],
                         "review_items": round(review), "manual_hours": round(manual_h, 1),
                         "ai_assisted_hours": round(ai_h, 1)})
        out[site] = rows
    return out, round(review_rate, 3)


def open_items(records):
    """Receipts still needing action, by site (all exceptions and reviews in the sample month)."""
    out = defaultdict(lambda: {"exceptions": 0, "review": 0, "escalations": 0})
    for r in records:
        s = out[r["origin_site"]]
        s["exceptions"] += r["status"] == "exception"
        s["review"] += r["status"] == "review"
        s["escalations"] += bool(r["escalate"])
    return dict(out)


def main():
    fc = json.loads((ROOT / "data" / "forecast_output.json").read_text())
    ex = json.loads((ROOT / "doc-assistant" / "app" / "data" / "extractions.json").read_text())
    records = ex["records"]
    score, net = scorecard(records)
    shares = site_shares(records)
    plan = truck_plan(fc, shares, score)
    work, review_rate = workload(plan, records)
    summary = {
        "note": "Synthetic data. Haulier rates come from 48 sample receipts (Nov 2026).",
        "last_actual_week": fc["last_actual_week"],
        "assumptions": P | {"network_exception_rate": net, "review_rate": review_rate},
        "scorecard": score, "truck_plan": plan, "workload": work, "open_items": open_items(records),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(summary, indent=1))

    print(f"Network exception rate {net:.0%}, review rate {review_rate:.0%}")
    for h, s in score.items():
        print(f"  {h:20s} {s['action']:6s} trips {s['trips']:2d}  exc {s['exception_rate']:.0%}  "
              f"on-time {s['on_time_rate']:.0%}  unsigned {s['unsigned_rate']:.0%}")
    for site, p in plan.items():
        pk = [w for w in p["weeks"] if w["peak"]]
        saved = sum(w["baseline_exceptions"] - w["expected_exceptions"] for w in pk)
        wk = work[site]
        print(f"  {site:12s} peak weeks {len(pk):2d}  exceptions avoided in peaks {saved:5.1f}  "
              f"paperwork hrs 12wk manual {sum(r['manual_hours'] for r in wk):6.1f} vs AI {sum(r['ai_assisted_hours'] for r in wk):6.1f}"
              + (f"  [{pk[0]['note']}]" if pk and pk[0]['note'] else ""))


if __name__ == "__main__":
    main()
