"""Read delivery receipt scans into structured data, then flag exceptions.

Two modes:
  --live   Claude (vision) reads each scan. Needs an Anthropic credential
           (ANTHROPIC_API_KEY in doc-assistant/.env, or `ant auth login`). Costs money.
  --demo   (default) No API call. Simulates the model's output from the known
           values in corpus/ground_truth.json, with realistic misreads and
           confidence scores. Labelled "simulated" everywhere it is shown.

Output: app/data/extractions.json
"""
import argparse
import base64
import csv
import json
import random
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "corpus"
OUT = ROOT / "app" / "data" / "extractions.json"
MODEL = "claude-opus-5-5"
REVIEW_THRESHOLD = 0.80  # fields below this confidence go to human review

# Client-specific delivery window end (from the client agreements in kb/)
WINDOW_END = {k: v["window_end"] for k, v in json.loads((ROOT.parent / "shared" / "reference.json").read_text())["clients"].items()}
DEFAULT_WINDOW_END = "17:00"

FIELD_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["dr_number", "sales_order", "client", "consignee", "origin_site", "haulier",
                 "delivery_date", "time_received", "signed", "receiver_name", "remarks", "items",
                 "confidence"],
    "properties": {
        "dr_number": {"type": "string"},
        "sales_order": {"type": "string"},
        "client": {"type": "string"},
        "consignee": {"type": "string"},
        "origin_site": {"type": "string"},
        "haulier": {"type": "string"},
        "delivery_date": {"type": "string", "description": "YYYY-MM-DD"},
        "time_received": {"type": ["string", "null"], "description": "24h HH:MM"},
        "signed": {"type": "boolean", "description": "true only if a handwritten signature is present"},
        "receiver_name": {"type": ["string", "null"]},
        "remarks": {"type": ["string", "null"], "description": "handwritten remarks, verbatim"},
        "items": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["sku", "qty_expected", "qty_received", "qty_damaged"],
            "properties": {"sku": {"type": "string"}, "qty_expected": {"type": "integer"},
                           "qty_received": {"type": "integer"}, "qty_damaged": {"type": "integer"}}}},
        "confidence": {
            "type": "object", "additionalProperties": False,
            "description": "0-1 confidence per field group; lower for unclear handwriting",
            "required": ["header", "quantities", "time_received", "signature", "remarks"],
            "properties": {k: {"type": "number"} for k in
                           ["header", "quantities", "time_received", "signature", "remarks"]}},
    },
}

PROMPT = """This is a scanned delivery receipt (proof of delivery) from a Philippine logistics provider.
Read it and return the fields in the schema. Printed text is reliable; quantities received,
damaged counts, time received, remarks and the receiver's name are handwritten.
Remarks may mix English and Filipino (e.g. "kulang" = short, "basa" = wet) - copy them verbatim.
Use "-" or blank damaged cells as 0. Set signed=false if there is no handwritten signature.
Give an honest confidence for each field group; use below 0.8 when handwriting is hard to read."""


def extract_live(path: Path) -> dict:
    import anthropic
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    client = anthropic.Anthropic()
    data = base64.standard_b64encode(path.read_bytes()).decode()
    resp = client.messages.create(
        model=MODEL,
        max_tokens=4000,
        output_config={"effort": "low",
                       "format": {"type": "json_schema", "schema": FIELD_SCHEMA}},
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}},
            {"type": "text", "text": PROMPT}]}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError(f"Model declined {path.name}")
    text = next(b.text for b in resp.content if b.type == "text")
    return json.loads(text)


def extract_demo(truth: dict, rng: random.Random) -> dict:
    """Simulated model output: mostly right, a few realistic handwriting misreads."""
    out = json.loads(json.dumps({k: v for k, v in truth.items()
                                 if k not in ("true_exceptions", "delivery_window_end")}))
    conf = {"header": round(rng.uniform(0.95, 0.99), 2), "quantities": round(rng.uniform(0.86, 0.97), 2),
            "time_received": round(rng.uniform(0.84, 0.97), 2), "signature": round(rng.uniform(0.9, 0.99), 2),
            "remarks": round(rng.uniform(0.82, 0.95), 2) if out["remarks"] else 0.99}
    roll = rng.random()
    if roll < 0.05:  # a handwritten 3 read as 8, flagged with low confidence
        it = rng.choice(out["items"])
        it["qty_received"] = it["qty_received"] + 5 if it["qty_received"] % 10 == 3 else it["qty_received"]
        conf["quantities"] = round(rng.uniform(0.55, 0.75), 2)
    elif roll < 0.09:  # messy remarks
        conf["remarks"] = round(rng.uniform(0.6, 0.78), 2)
    elif roll < 0.11:  # faint signature
        conf["signature"] = round(rng.uniform(0.6, 0.75), 2)
    out["confidence"] = conf
    return out


def check(rec: dict, expected: list) -> dict:
    """Compare extracted DR against the order system; return exceptions."""
    exc, notes = [], []
    exp = {e["sku"]: int(e["qty"]) for e in expected}
    for it in rec["items"]:
        want = exp.get(it["sku"], it["qty_expected"])
        if it["qty_received"] < want:
            exc.append("shortage"); notes.append(f"{it['sku']}: {want - it['qty_received']} short")
        if it["qty_damaged"] > 0:
            exc.append("damage"); notes.append(f"{it['sku']}: {it['qty_damaged']} damaged")
    win = WINDOW_END.get(rec["client"], DEFAULT_WINDOW_END)
    if rec.get("time_received") and rec["time_received"] > win:
        exc.append("late"); notes.append(f"received {rec['time_received']}, window ended {win}")
    if not rec["signed"]:
        exc.append("unsigned"); notes.append("no consignee signature")
    low = [k for k, v in rec["confidence"].items() if v < REVIEW_THRESHOLD]
    shipped = sum(exp.values()) or 1
    affected = sum(max(0, exp.get(i["sku"], 0) - i["qty_received"]) + i["qty_damaged"] for i in rec["items"])
    status = "review" if low else ("exception" if exc else "clean")
    return {"exceptions": sorted(set(exc)), "notes": notes, "low_confidence": low, "status": status,
            "window_end": win, "affected_pct": round(affected / shipped * 100, 1),
            "escalate": affected / shipped > 0.10}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    args = ap.parse_args()
    truths = json.loads((CORPUS / "ground_truth.json").read_text())
    orders = defaultdict(list)
    with open(CORPUS / "expected_orders.csv") as f:
        for row in csv.DictReader(f):
            orders[row["dr_number"]].append(row)

    rng = random.Random(11)
    records = []
    for t in truths:
        scan = CORPUS / "scans" / f"{t['dr_number']}.jpg"
        rec = extract_live(scan) if args.live else extract_demo(t, rng)
        rec["scan"] = f"../corpus/scans/{scan.name}"
        rec.update(check(rec, orders[t["dr_number"]]))
        records.append(rec)
        print(f"{rec['dr_number']}: {rec['status']:9s} {','.join(rec['exceptions'])}")

    # Exception detection vs truth (meaningful in --live mode; a pipeline check in demo mode)
    tp = fp = fn = 0
    for rec, t in zip(records, truths):
        got, want = set(rec["exceptions"]), set(t["true_exceptions"])
        tp += len(got & want); fp += len(got - want); fn += len(want - got)
    metrics = {"mode": "live" if args.live else "simulated",
               "precision": round(tp / max(tp + fp, 1), 3), "recall": round(tp / max(tp + fn, 1), 3),
               "documents": len(records),
               "needs_review": sum(r["status"] == "review" for r in records)}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"metrics": metrics, "records": records}, indent=1))
    print(metrics)


if __name__ == "__main__":
    main()
