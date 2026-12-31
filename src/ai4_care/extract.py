"""Gemini document reading with structured output (official Google GenAI SDK).

Each source document is read separately so every extracted line is tied to the
document it came from. Gemini reports what the document says and quotes it; it
does not compare documents or give advice. Plain code does the comparing.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Literal

from pydantic import BaseModel, Field

DEFAULT_MODEL = os.environ.get("CARE_MODEL", "gemini-helium")

DOC_KINDS = ("discharge_summary", "medicine_label", "home_care_plan", "other")


class MedicationLine(BaseModel):
    name_as_written: str = Field(description="Medicine name exactly as written on this document.")
    generic_name_as_written: str = Field(description="Generic name if the document itself states one, e.g. '(Lisinopril)' or 'Generic for: X' gives X only if written as generic. Empty string if not stated.")
    strength_as_written: str = Field(description="Strength as written, e.g. '10 mg'. Empty if not stated.")
    dose_as_written: str = Field(description="Amount per intake as written, e.g. '1 tablet'. Empty if not stated.")
    frequency_as_written: str = Field(description="How often, as written, e.g. 'twice daily'. Empty if not stated.")
    timing_as_written: str = Field(description="When, as written, e.g. 'in the morning', 'at bedtime', '8:00 AM'. Empty if not stated.")
    directions_as_written: str = Field(description="The full directions line(s) exactly as written.")
    source_quote: str = Field(description="A verbatim quote from the document containing this medicine and its directions.")
    page: int = Field(description="1-based page number where the line appears.")
    confidence: Literal["high", "medium", "low"] = Field(description="How clearly the line could be read.")


class DocumentReading(BaseModel):
    document_kind: Literal["discharge_summary", "medicine_label", "home_care_plan", "other"]
    patient_name_as_written: str
    medications: list[MedicationLine]
    legibility_notes: str = Field(description="Anything hard to read, or empty string.")


PROMPT = """You are transcribing one document from a caregiver's paperwork packet.
The document is synthetic demo material.

Task: list every medicine line that appears in THIS document only.
- Copy names, strengths, doses, frequencies, timing and directions exactly as written. Do not correct, convert, or complete anything.
- If the document shows a brand name with the generic in parentheses, or says "Generic for: X", put the generic name in generic_name_as_written only when the document states it. Otherwise use an empty string.
- For each line give a verbatim source_quote copied from the document.
- page is the 1-based page number (photos are page 1).
- confidence: high if clearly legible, medium if partly unclear, low if guessed.
- Do not add medicines that are not written in this document.
- Do not give any medical advice or interpretation.
Also classify document_kind and copy patient_name_as_written (empty string if none)."""


class GeminiError(RuntimeError):
    pass


def _client():
    from google import genai
    key = os.environ.get("GOOGLE_API_KEY")
    if not key:
        raise GeminiError("GOOGLE_API_KEY is not set")
    return genai.Client(api_key=key)


def read_document(data: bytes, mime_type: str, *, model: str = DEFAULT_MODEL, client: Any = None) -> dict[str, Any]:
    """Call Gemini once for one document and return the parsed reading plus call metadata."""
    from google.genai import types
    client = client or _client()
    started = time.time()
    resp = client.models.generate_content(
        model=model,
        contents=[types.Part.from_bytes(data=data, mime_type=mime_type), PROMPT],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=DocumentReading,
            temperature=0,
        ),
    )
    elapsed_ms = int((time.time() - started) * 1000)
    parsed = getattr(resp, "parsed", None)
    if isinstance(parsed, DocumentReading):
        reading = parsed.model_dump()
    else:
        reading = DocumentReading.model_validate(json.loads(resp.text)).model_dump()
    usage = getattr(resp, "usage_metadata", None)
    return {
        "reading": reading,
        "model": model,
        "elapsed_ms": elapsed_ms,
        "prompt_tokens": getattr(usage, "prompt_token_count", None),
        "output_tokens": getattr(usage, "candidates_token_count", None),
    }
