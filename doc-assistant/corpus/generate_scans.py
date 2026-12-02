"""Generate synthetic delivery receipt (DR / proof of delivery) scans.

ILLUSTRATIVE ONLY - fictional 3PL, clients, consignees and hauliers.
Outputs (in this folder):
  scans/DR-xxxxx.jpg      scanned-looking images
  expected_orders.csv     what the order system says should have been delivered
  ground_truth.json       the true values written on each paper (for evaluation)
"""
import csv
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

random.seed(7)
HERE = Path(__file__).parent
SCANS = HERE / "scans"
SCANS.mkdir(exist_ok=True)

SUP = "/System/Library/Fonts/Supplemental/"
F = lambda name, size, idx=0: ImageFont.truetype(name, size, index=idx)
PRINT = F("/System/Library/Fonts/Helvetica.ttc", 22)
PRINT_B = F("/System/Library/Fonts/Helvetica.ttc", 30, 1)
SMALL = F("/System/Library/Fonts/Helvetica.ttc", 17)
HANDS = [F(SUP + "Bradley Hand Bold.ttf", 30), F("/System/Library/Fonts/Noteworthy.ttc", 28),
         F("/System/Library/Fonts/MarkerFelt.ttc", 28)]

CLIENTS = {
    "Luntian Foods": ["Coco Jam 250g x24", "Banana Chips 100g x48", "Calamansi Juice 1L x12"],
    "Brightwell Home Care": ["Dish Liquid 500ml x24", "Laundry Powder 1kg x12", "Fabcon 900ml x12"],
    "MediLuz Pharma": ["Paracetamol 500mg x100 (box)", "ORS Sachets x50", "Vitamin C 500mg x60"],
}
CONSIGNEES = ["Mabuhay Mart - Sta. Rosa", "Kalye Grocers - Quezon City", "Bayanihan Supermart - Pasig",
              "PureCare Pharmacy - Cebu City", "Tindahan Plus - Calamba", "Isla Retail Hub - Davao"]
HAULIERS = ["Northline Trucking", "Islas Freight", "Bayside Haulage"]
# Bayside is deliberately worse, so the summary view has something to find
HAULIER_RISK = {"Northline Trucking": 0.20, "Islas Freight": 0.25, "Bayside Haulage": 0.55}
SITES = ["Calamba DC", "Manila North", "Cebu"]

EXCEPTIONS = {
    "shortage": ["kulang {n} cs", "short {n} cases", "{n} cs short - kulang"],
    "damage": ["{n} ctns basa/damaged", "{n} cs dented, tinanggap pa rin", "{n} ctns crushed"],
    "late": ["late dating {t}", "arrived {t}, after cut-off", "late - {t}"],
}


def jitter_text(d, xy, text, font, fill=(25, 35, 120)):
    x, y = xy
    for ch in text:
        d.text((x, y + random.randint(-2, 2)), ch, font=font, fill=fill)
        x += d.textlength(ch, font=font) + random.uniform(-0.5, 0.8)


def signature(d, x, y):
    pts = [(x, y)]
    for _ in range(14):
        x += random.randint(8, 18)
        pts.append((x, y + random.randint(-22, 22)))
    d.line(pts, fill=(20, 30, 110), width=3, joint="curve")


def stamp(img, x, y, date_txt):
    layer = Image.new("RGBA", (260, 130), (0, 0, 0, 0))
    sd = ImageDraw.Draw(layer)
    sd.rounded_rectangle((4, 4, 254, 124), 14, outline=(180, 30, 40, 200), width=5)
    sd.text((24, 18), "RECEIVED", font=PRINT_B, fill=(180, 30, 40, 200))
    sd.text((24, 70), date_txt, font=PRINT, fill=(180, 30, 40, 200))
    layer = layer.rotate(random.uniform(-14, 14), expand=True)
    img.paste(layer, (x, y), layer)


def make_doc(i: int):
    client = random.choice(list(CLIENTS))
    haulier = random.choice(HAULIERS)
    site = random.choice(SITES)
    consignee = random.choice(CONSIGNEES)
    dr_no = f"DR-{240100 + i * 7}"
    so_no = f"SO-{880000 + i * 13}"
    day = datetime(2026, 11, 2) + timedelta(days=random.randint(0, 25))
    items = [{"sku": s, "qty_expected": random.choice([10, 20, 24, 30, 40, 50])}
             for s in random.sample(CLIENTS[client], k=random.randint(2, 3))]
    window_end = day.replace(hour=17)

    # Decide what went wrong on this delivery
    exc = []
    if random.random() < HAULIER_RISK[haulier]:
        exc = random.sample(["shortage", "damage", "late"], k=random.choice([1, 1, 2]))
    signed = not (random.random() < (0.15 if haulier == "Bayside Haulage" else 0.05))
    if not signed:
        exc.append("unsigned")

    received_at = day.replace(hour=random.randint(9, 16), minute=random.choice([5, 20, 35, 50]))
    if "late" in exc:
        received_at = day.replace(hour=random.randint(18, 20), minute=random.choice([10, 40]))
    remarks = []
    for it in items:
        it["qty_received"] = it["qty_expected"]
        it["qty_damaged"] = 0
    if "shortage" in exc:
        it = random.choice(items); n = random.randint(2, 6)
        it["qty_received"] -= n
        remarks.append(random.choice(EXCEPTIONS["shortage"]).format(n=n))
    if "damage" in exc:
        it = random.choice(items); n = random.randint(1, 4)
        it["qty_damaged"] = n
        remarks.append(random.choice(EXCEPTIONS["damage"]).format(n=n))
    if "late" in exc:
        remarks.append(random.choice(EXCEPTIONS["late"]).format(t=received_at.strftime("%-I:%M%p").lower()))
    if not signed:
        remarks.append(random.choice(["no one to sign, guard lang", "consignee not around"]))

    # ---- draw ----
    W, H = 1000, 1300
    img = Image.new("RGB", (W, H), (250, 249, 244))
    d = ImageDraw.Draw(img)
    d.text((50, 40), "SAMPLE 3PL LOGISTICS PH", font=PRINT_B, fill=(20, 20, 20))
    d.text((50, 80), "DELIVERY RECEIPT / PROOF OF DELIVERY", font=PRINT, fill=(20, 20, 20))
    d.text((640, 44), f"No. {dr_no}", font=PRINT_B, fill=(160, 20, 20))
    d.text((50, 112), "SYNTHETIC SAMPLE - NOT A REAL DOCUMENT", font=SMALL, fill=(120, 120, 120))
    d.line((50, 145, 950, 145), fill=(30, 30, 30), width=2)
    rows = [("Shipper / Client", client), ("Consignee", consignee), ("Ref. Sales Order", so_no),
            ("Origin Site", site), ("Haulier", haulier), ("Delivery Date", day.strftime("%d %b %Y"))]
    y = 165
    for k, v in rows:
        d.text((50, y), k, font=SMALL, fill=(90, 90, 90))
        d.text((290, y - 2), v, font=PRINT, fill=(20, 20, 20))
        y += 40
    y += 20
    cols = [50, 520, 680, 830]
    d.rectangle((40, y, 960, y + 40), outline=(30, 30, 30), width=2)
    for c, h in zip(cols, ["Item / SKU", "Qty Shipped", "Qty Rec'd", "Damaged"]):
        d.text((c + 6, y + 9), h, font=SMALL, fill=(20, 20, 20))
    y += 40
    for it in items:
        d.rectangle((40, y, 960, y + 56), outline=(30, 30, 30), width=1)
        d.text((56, y + 16), it["sku"], font=PRINT, fill=(20, 20, 20))
        d.text((540, y + 16), str(it["qty_expected"]), font=PRINT, fill=(20, 20, 20))
        hand = random.choice(HANDS)
        jitter_text(d, (700, y + 10), str(it["qty_received"]), hand)
        jitter_text(d, (850, y + 10), str(it["qty_damaged"]) if it["qty_damaged"] else "-", hand)
        y += 56
    y += 30
    d.text((50, y), "Time received:", font=SMALL, fill=(90, 90, 90))
    jitter_text(d, (210, y - 10), received_at.strftime("%-I:%M %p"), random.choice(HANDS))
    y += 60
    d.text((50, y), "Remarks:", font=SMALL, fill=(90, 90, 90))
    d.line((150, y + 28, 950, y + 28), fill=(160, 160, 160))
    d.line((50, y + 78, 950, y + 78), fill=(160, 160, 160))
    if remarks:
        jitter_text(d, (160, y - 8), "; ".join(remarks)[:60], random.choice(HANDS))
    y += 140
    d.text((50, y + 60), "Received by (signature over printed name)", font=SMALL, fill=(90, 90, 90))
    d.line((50, y + 50, 480, y + 50), fill=(30, 30, 30))
    receiver = random.choice(["J. Santos", "M. Reyes", "A. Cruz", "R. Dela Pena", "L. Bautista"])
    if signed:
        signature(d, 70, y + 20)
        jitter_text(d, (300, y + 8), receiver, random.choice(HANDS))
        stamp(img, 640, y - 30, day.strftime("%d %b %Y"))
    d.text((50, H - 60), "White: Consignee   Yellow: Haulier   Pink: Warehouse", font=SMALL, fill=(120, 120, 120))

    # scan look: slight rotation, blur, grain
    img = img.rotate(random.uniform(-1.6, 1.6), expand=False, fillcolor=(235, 235, 230))
    img = img.filter(ImageFilter.GaussianBlur(0.6))
    px = img.load()
    for _ in range(9000):
        x, yy = random.randrange(W), random.randrange(H)
        g = random.randint(150, 220)
        px[x, yy] = (g, g, g)
    img.save(SCANS / f"{dr_no}.jpg", quality=72)

    truth = {
        "dr_number": dr_no, "sales_order": so_no, "client": client, "consignee": consignee,
        "origin_site": site, "haulier": haulier, "delivery_date": day.strftime("%Y-%m-%d"),
        "time_received": received_at.strftime("%H:%M"), "signed": signed,
        "receiver_name": receiver if signed else None, "remarks": "; ".join(remarks) or None,
        "items": items, "true_exceptions": sorted(set(exc)),
        "delivery_window_end": window_end.strftime("%H:%M"),
    }
    expected = [{"sales_order": so_no, "dr_number": dr_no, "client": client, "consignee": consignee,
                 "haulier": haulier, "origin_site": site, "delivery_date": truth["delivery_date"],
                 "window_end": truth["delivery_window_end"], "sku": it["sku"], "qty": it["qty_expected"]}
                for it in items]
    return truth, expected


def main():
    truths, expected = [], []
    for i in range(40):
        t, e = make_doc(i)
        truths.append(t); expected += e
    (HERE / "ground_truth.json").write_text(json.dumps(truths, indent=1))
    with open(HERE / "expected_orders.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(expected[0]))
        w.writeheader(); w.writerows(expected)
    n_exc = sum(1 for t in truths if t["true_exceptions"])
    print(f"Wrote 40 scans ({n_exc} with exceptions), {len(expected)} expected order lines")


if __name__ == "__main__":
    main()
