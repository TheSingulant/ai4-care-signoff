"""Gemini Live voice read-back (stretch goal).

The browser talks to the Gemini Live API directly over a WebSocket, using a
short-lived ephemeral token minted here, so the API key never leaves the server.
The token is locked to the Live model, to audio replies, and to the system
instruction below, so the browser cannot change the rules.

The voice can read the draft schedule and the flags, and answer questions about
what the documents say. It cannot record review decisions or sign off: sign-off
stays a deliberate on-screen action.
"""
from __future__ import annotations

import datetime as dt
import os
from typing import Any

LIVE_MODEL = os.environ.get("CARE_LIVE_MODEL", "gemini-live-1")
WS_URL = ("wss://generativelanguage.googleapis.com/ws/"
          "google.ai.generativelanguage.v1alpha.GenerativeService.BidiGenerateContentConstrained")

SYSTEM_INSTRUCTION = (
    "You are the voice of AI4 Care Sign-off, a hackathon demo that uses synthetic care documents only. "
    "You help a family caregiver hear what their documents say. Each request includes a CONTEXT block with the "
    "draft schedule, the flags raised by plain document checks, the caregiver's review decisions so far, and "
    "questions drafted for the pharmacist. Use only that context. "
    "Rules: Never give medical advice. Never say what anyone should take, stop, change, or which dose is right. "
    "If asked, say you cannot advise and suggest asking a pharmacist or clinician. "
    "Report differences neutrally, for example: the discharge summary says X, the label says Y. "
    "You cannot record decisions or sign off. If asked to approve, confirm, or sign, say that sign-off is done "
    "on screen by the caregiver. Speak calmly and briefly, usually under 80 words. Read medicine names clearly. "
    "If the request is unrelated to the documents, say you can only talk about this care packet."
)

_client = None


def _get_client():
    global _client
    if _client is None:
        from google import genai
        _client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"], http_options={"api_version": "v1beta"})
    return _client


def mint_token() -> dict[str, Any]:
    now = dt.datetime.now(dt.timezone.utc)
    tok = _get_client().auth_tokens.create(config={
        "uses": 1,
        "expire_time": now + dt.timedelta(minutes=15),
        "new_session_expire_time": now + dt.timedelta(minutes=1),
        "live_connect_constraints": {
            "model": LIVE_MODEL,
            "config": {"response_modalities": ["AUDIO"], "system_instruction": SYSTEM_INSTRUCTION},
        },
        "lock_additional_fields": [],
    })
    return {"token": tok.name, "model": LIVE_MODEL, "ws_url": WS_URL,
            "expires_in_s": 60, "session_max_s": 15 * 60}


def _item(it: dict[str, Any]) -> str:
    bits = [it.get("medicine") or "", it.get("strength_as_written") or ""]
    d = it.get("directions_as_written") or it.get("dose_as_written") or ""
    return " ".join(b for b in bits if b) + (f": {d}" if d else "")


def build_context(p: dict[str, Any], decisions_label: dict[str, str]) -> str:
    """Plain-text summary of the packet for the voice model. Synthetic data only."""
    lines = [f"CONTEXT for {p['label']} (synthetic demo)."]
    sched = p["schedule"]
    lines.append("Draft daily schedule:")
    any_placed = False
    for sl in sched.get("slots", []):
        if sl.get("items"):
            any_placed = True
            lines.append(f"- {sl.get('label')} ({sl.get('time')}): " + "; ".join(_item(i) for i in sl["items"]))
    for it in sched.get("unplaced", []):
        any_placed = True
        lines.append(f"- No time given: {_item(it)}")
    if not any_placed:
        lines.append("- Nothing placed yet.")
    held = sched.get("held_for_review", [])
    lines.append("Held for review, not placed on the schedule:" if held else "Held for review: nothing.")
    for it in held:
        lines.append(f"- {_item(it)}")
    flags = p.get("flags", [])
    ex = {e.get("flag_id"): e for e in (p.get("explanation") or {}).get("explanations", [])}
    lines.append(f"Flags ({len(flags)}):" if flags else "Flags: none, the documents agree.")
    for f in flags:
        dec = p.get("decisions", {}).get(f["flag_id"])
        lines.append(f"- {f['flag_id']}: {f['title']}. {f.get('detail', '')} "
                     f"Review decision: {decisions_label.get(dec, 'not reviewed yet')}.")
        for s in f.get("sources", []):
            lines.append(f"    {s.get('kind_label')} ({s.get('filename')}): " + chr(0x201C) + str(s.get('quote')) + chr(0x201D))
        e = ex.get(f["flag_id"])
        if e:
            lines.append(f"    Plain-language note: {e.get('explanation', '')}")
    qs = [e.get("pharmacist_question") for e in ex.values() if e.get("pharmacist_question")]
    qs += list((p.get("explanation") or {}).get("general_questions", []))
    if qs:
        lines.append("Questions drafted for the pharmacist:")
        lines += [f"- {q}" for q in qs]
    lines.append("Signed off: yes." if p.get("receipt") else "Signed off: not yet.")
    return "\n".join(lines)
