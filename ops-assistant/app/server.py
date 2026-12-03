"""Local server for live mode of the Operations Assistant.

The page works out the facts (exact figures from the forecast and receipts) and the
retrieved SOP passages itself, using ask.js. In live mode it sends them here and Claude
writes the answer, using only those facts and passages. The API key stays on this machine.

  cd ops-assistant/app && ../../.venv/bin/uvicorn server:app --port 8020
  then open http://localhost:8020/ops-assistant/app/

Needs ANTHROPIC_API_KEY in doc-assistant/.env (git-ignored) or `ant auth login`. Costs money.
"""
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT / "doc-assistant" / ".env")
MODEL = "claude-opus-5-5"

SYSTEM = """You answer questions from operations supervisors at a Philippine logistics provider.
Use only the facts and passages provided. Facts come from the demand forecast, the haulier
scorecard and scanned delivery receipts; passages come from SOPs and agreements.
Never change a number. Cite each fact or rule by its source in square brackets, e.g.
[Forecast · Cebu · week of 7 Dec] or [CSA-MEDILUZ §3]. Lead with the answer or the action,
then the reasons. If the facts and passages don't answer the question, say so and suggest
asking the Operations Supervisor. Keep it to 2-6 short sentences or a short list."""

app = FastAPI()
client = anthropic.Anthropic()


class Fact(BaseModel):
    text: str
    source: str | None = None


class Passage(BaseModel):
    id: str
    section: str
    text: str


class Compose(BaseModel):
    question: str
    facts: list[Fact]
    passages: list[Passage] = []


@app.get("/api/health")
def health():
    return {"live": True, "model": MODEL}


@app.post("/api/compose")
def compose(body: Compose):
    facts = "\n".join(f"- {f.text} [{f.source or 'no source'}]" for f in body.facts)
    passages = "\n\n".join(f"[{p.id}] {p.section}\n{p.text}" for p in body.passages) or "none"
    try:
        resp = client.messages.create(
            model=MODEL, max_tokens=2000, system=SYSTEM,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content":
                       f"<facts>\n{facts}\n</facts>\n<passages>\n{passages}\n</passages>\n\nQuestion: {body.question}"}],
        )
    except anthropic.AuthenticationError:
        return {"answer": None, "error": "No valid Anthropic credential. Add ANTHROPIC_API_KEY to doc-assistant/.env."}
    except anthropic.APIConnectionError:
        return {"answer": None, "error": "Could not reach the Anthropic API."}
    except anthropic.APIStatusError as e:
        return {"answer": None, "error": f"API error {e.status_code}."}
    if resp.stop_reason == "refusal":
        return {"answer": None, "error": "The model declined to answer."}
    return {"answer": next((b.text for b in resp.content if b.type == "text"), ""), "error": None}


app.mount("/", StaticFiles(directory=ROOT), name="static")
