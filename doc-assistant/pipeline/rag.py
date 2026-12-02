"""Retrieval-augmented answers over the knowledge base (SOPs and agreements).

  python pipeline/rag.py            build app/data/chunks.json and run the retrieval eval
  python pipeline/rag.py --ask "..."  answer one question (live: needs Anthropic credential)

Retrieval is BM25 over section-level chunks (one "## " section = one chunk), so every
answer can cite document + section. The same BM25 runs in the browser for demo mode.
Questions that name a DR number also get that DR's extracted record (structured data,
not retrieval), so counts and dates come from data, not from the model's memory.
"""
import argparse
import json
import math
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KB = ROOT / "kb"
DATA = ROOT / "app" / "data"
MODEL = "claude-opus-5-5"
STOP = set("a an the of to and or in on for is are be by with at as from that this it its any if within "
           "must may will not no per each".split())


def tokens(text: str) -> list:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


def build_chunks() -> list:
    chunks = []
    for path in sorted(KB.glob("*.md")):
        text = path.read_text()
        title = text.splitlines()[0].lstrip("# ").strip()
        doc_id = path.stem.split(" ")[0]
        for sec in re.split(r"\n(?=## )", text)[1:]:
            head, _, body = sec.partition("\n")
            chunks.append({"id": f"{doc_id} §{head.lstrip('# ').split('.')[0]}", "doc": doc_id,
                           "doc_title": title, "section": head.lstrip("# ").strip(),
                           "text": body.strip()})
    return chunks


class BM25:
    def __init__(self, chunks, k1=1.4, b=0.75):
        self.chunks, self.k1, self.b = chunks, k1, b
        self.docs = [tokens(c["doc_title"] + " " + c["section"] + " " + c["text"]) for c in chunks]
        self.avg = sum(map(len, self.docs)) / len(self.docs)
        df = Counter(w for d in self.docs for w in set(d))
        n = len(self.docs)
        self.idf = {w: math.log(1 + (n - f + 0.5) / (f + 0.5)) for w, f in df.items()}

    def search(self, q: str, k=4):
        qt = tokens(q)
        scores = []
        for i, d in enumerate(self.docs):
            tf = Counter(d)
            s = sum(self.idf.get(w, 0) * tf[w] * (self.k1 + 1) /
                    (tf[w] + self.k1 * (1 - self.b + self.b * len(d) / self.avg)) for w in qt)
            scores.append((s, i))
        return [self.chunks[i] | {"score": round(s, 2)} for s, i in sorted(scores, reverse=True)[:k] if s > 0]


# Question -> section(s) that hold the answer. Used to measure retrieval (hit@3).
EVAL = [
    ("How long does the haulier have to return signed DR copies?", ["SOP-DEL-01 §2", "HSA-01 §1"]),
    ("What is the deduction if a haulier returns a DR late?", ["HSA-01 §1"]),
    ("By when must a shortage be reported to the client's account coordinator?", ["SOP-DEL-01 §3"]),
    ("How many photos must the driver take of damaged goods?", ["SOP-DEL-01 §4"]),
    ("What counts as a late delivery?", ["SOP-DEL-01 §5"]),
    ("Is a delay during typhoon signal no. 2 excused?", ["SOP-DEL-01 §5", "HSA-01 §3"]),
    ("Can the driver leave goods with the security guard?", ["SOP-DEL-01 §6", "CSA-LUNTIAN §5"]),
    ("When should a delivery exception be escalated to the Operations Supervisor?", ["SOP-DEL-01 §7"]),
    ("How long are scanned DRs kept?", ["SOP-DEL-01 §8"]),
    ("What is Luntian Foods' delivery window end time?", ["CSA-LUNTIAN §2"]),
    ("How many days does Luntian Foods have to file a shortage claim?", ["CSA-LUNTIAN §4"]),
    ("What happens to wet food cartons for Luntian?", ["CSA-LUNTIAN §4"]),
    ("Within how many days can MediLuz Pharma file a damage claim?", ["CSA-MEDILUZ §3"]),
    ("Who is allowed to sign MediLuz delivery receipts?", ["CSA-MEDILUZ §4"]),
    ("What is the haulier's liability cap per trip?", ["HSA-01 §2"]),
    ("What happens if a haulier's on-time rate is below 90% for two months?", ["HSA-01 §3"]),
    ("What is on the haulier monthly scorecard?", ["HSA-01 §4"]),
]


def run_eval(index: BM25) -> dict:
    rows, hits1, hits3 = [], 0, 0
    for q, gold in EVAL:
        got = [c["id"] for c in index.search(q, 3)]
        h1, h3 = got[:1][0] in gold if got else False, any(g in gold for g in got)
        hits1 += h1; hits3 += h3
        rows.append({"question": q, "expected": gold, "retrieved": got, "hit@1": h1, "hit@3": h3})
    return {"n": len(EVAL), "hit@1": round(hits1 / len(EVAL), 3), "hit@3": round(hits3 / len(EVAL), 3),
            "rows": rows}


SYSTEM = """You answer questions from operations staff at a Philippine logistics provider.
Use only the passages and delivery records provided. Cite every rule you use as [DOC §n],
using the ids given. If the passages do not answer the question, say you don't know and
name who to ask (the Operations Supervisor). When a deadline depends on a date in a
delivery record, work it out and show the date. Answer in 2-5 short sentences."""


def answer_live(question: str, passages: list, records: list) -> str:
    import anthropic
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    client = anthropic.Anthropic()
    ctx = "\n\n".join(f"[{p['id']}] {p['doc_title']} - {p['section']}\n{p['text']}" for p in passages)
    recs = json.dumps(records, indent=1) if records else "none"
    resp = client.messages.create(
        model=MODEL, max_tokens=2000, system=SYSTEM,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content":
                   f"<passages>\n{ctx}\n</passages>\n<delivery_records>\n{recs}\n</delivery_records>\n\n"
                   f"Question: {question}"}],
    )
    if resp.stop_reason == "refusal":
        return "The model declined to answer this question."
    return next((b.text for b in resp.content if b.type == "text"), "")


def find_records(question: str) -> list:
    path = DATA / "extractions.json"
    if not path.exists():
        return []
    ids = set(re.findall(r"DR-\d{6}", question.upper()))
    recs = json.loads(path.read_text())["records"]
    return [{k: r[k] for k in ("dr_number", "client", "consignee", "haulier", "delivery_date",
                               "time_received", "signed", "remarks", "items", "exceptions", "notes",
                               "window_end", "affected_pct")} for r in recs if r["dr_number"] in ids]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ask")
    args = ap.parse_args()
    chunks = build_chunks()
    index = BM25(chunks)
    if args.ask:
        recs = find_records(args.ask)
        print(answer_live(args.ask, index.search(args.ask), recs))
        return
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "chunks.json").write_text(json.dumps(chunks, indent=1))
    ev = run_eval(index)
    (DATA / "rag_eval.json").write_text(json.dumps(ev, indent=1))
    print(f"{len(chunks)} chunks. Retrieval eval on {ev['n']} questions: "
          f"hit@1 {ev['hit@1']:.0%}, hit@3 {ev['hit@3']:.0%}")
    for r in ev["rows"]:
        if not r["hit@3"]:
            print("  MISS:", r["question"], r["retrieved"])


if __name__ == "__main__":
    main()
