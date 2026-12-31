"""Plain-language explanations of the flags, and a neutral question list for the pharmacist.

Gemini explains what the documents say and where they differ. It is told not to
recommend anything, and a post-filter marks any sentence that reads like advice.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from pydantic import BaseModel, Field

from ai4_care.extract import DEFAULT_MODEL, GeminiError, _client

ADVICE_PATTERNS = [
    re.compile(p, re.I) for p in [
        r"\byou should\b", r"\bshould (take|stop|increase|decrease|skip|use)\b", r"\bstop taking\b",
        r"\bdo not take\b", r"\bdon't take\b", r"\bincrease (the|your) dose\b", r"\bdecrease (the|your) dose\b",
        r"\bwe recommend\b", r"\bis recommended\b", r"\bthe correct (dose|strength)\b", r"\bthe right (dose|strength)\b",
        r"\bmust take\b", r"\bswitch to\b",
    ]
]


class FlagExplanation(BaseModel):
    flag_id: str
    explanation: str = Field(description="Two or three plain sentences saying what each cited document says and how they differ. No advice.")
    pharmacist_question: str = Field(description="One neutral question the caregiver could ask a pharmacist about this flag.")


class ExplanationSet(BaseModel):
    overview: str = Field(description="One or two plain sentences summarizing what was compared. No advice.")
    explanations: list[FlagExplanation]
    general_questions: list[str] = Field(description="Up to three neutral questions for the pharmacist that are not tied to one flag.")


PROMPT = """You help a family caregiver understand paperwork. You are NOT a clinician and must not give medical advice.

Below are flags found by plain code that compared a discharge summary, medicine bottle labels and a home care plan.
Each flag quotes the source text.

For each flag:
- Explain in plain language what each cited document says and where the documents differ or are unclear.
- Quote or closely paraphrase the source text. Do not add facts that are not in the sources.
- Never say what the person should take, which document is correct, or whether to start, stop or change anything.
- Write one neutral question the caregiver could ask a pharmacist about this flag, e.g. "The discharge summary lists ... and the bottle label lists ... Which directions match the current prescription?"

Also write a short overview and up to three general neutral questions for the pharmacist.
Use calm, simple words. Do not use the words "should", "recommend", "correct dose".

FLAGS JSON:
"""


def advice_hits(text: str) -> list[str]:
    return [p.pattern for p in ADVICE_PATTERNS if p.search(text or "")]


def explain_flags(flags: list[dict[str, Any]], *, model: str = DEFAULT_MODEL, client: Any = None) -> dict[str, Any]:
    if not flags:
        return {
            "overview": "The plain checks found no differences between the documents in this packet.",
            "explanations": [],
            "general_questions": [
                "Can you go over each medicine on the discharge summary with me and confirm the directions match the current prescriptions?",
            ],
            "model": None,
            "elapsed_ms": 0,
            "advice_filter": [],
        }
    from google.genai import types
    client = client or _client()
    slim = [{
        "flag_id": f["flag_id"], "code": f["code"], "title": f["title"], "detail": f["detail"],
        "sources": [{"document": s["kind_label"], "file": s["filename"], "quote": s["quote"]} for s in f["sources"]],
    } for f in flags]
    started = time.time()
    resp = client.models.generate_content(
        model=model,
        contents=PROMPT + json.dumps(slim, ensure_ascii=False, indent=1),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ExplanationSet,
            temperature=0.2,
        ),
    )
    elapsed_ms = int((time.time() - started) * 1000)
    parsed = getattr(resp, "parsed", None)
    data = parsed.model_dump() if isinstance(parsed, ExplanationSet) else ExplanationSet.model_validate(json.loads(resp.text)).model_dump()
    known = {f["flag_id"] for f in flags}
    data["explanations"] = [e for e in data["explanations"] if e["flag_id"] in known]
    hits = []
    for text in [data["overview"], *data["general_questions"],
                 *[e["explanation"] for e in data["explanations"]],
                 *[e["pharmacist_question"] for e in data["explanations"]]]:
        for h in advice_hits(text):
            hits.append({"pattern": h, "text": text})
    data["advice_filter"] = hits
    data["model"] = model
    data["elapsed_ms"] = elapsed_ms
    return data
