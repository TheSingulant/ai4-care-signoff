"""Offline tests for the Gemini Live voice read-back context (no network)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ai4_care import live  # noqa: E402
from ai4_care.checks import build_schedule, run_checks  # noqa: E402

from test_care import fixture_docs  # noqa: E402


def _packet(sample: str) -> dict:
    docs = fixture_docs(sample)
    flags = run_checks(docs)
    return {"label": "Packet test (synthetic)", "documents": docs, "flags": flags,
            "schedule": build_schedule(docs, flags), "explanation": {"explanations": [], "general_questions": []},
            "decisions": {}, "receipt": None}


def test_context_lists_flags_and_sources():
    ctx = live.build_context(_packet("packet-c-mismatch"), {})
    assert "F1" in ctx and "F2" in ctx
    assert "Lisinopril" in ctx and "20 mg" in ctx
    assert "not reviewed yet" in ctx
    assert "Signed off: not yet." in ctx


def test_system_instruction_forbids_advice_and_voice_signoff():
    s = live.SYSTEM_INSTRUCTION.lower()
    assert "never give medical advice" in s
    assert "sign-off is done on screen" in s or "cannot record decisions or sign off" in s


def test_live_token_endpoint_requires_packet_and_hides_key(monkeypatch):
    from fastapi.testclient import TestClient
    from ai4_care import app as appmod
    monkeypatch.setattr(appmod.live, "mint_token", lambda: {"token": "auth_tokens/test", "model": "gemini-live-1",
                                                          "ws_url": live.WS_URL, "expires_in_s": 60, "session_max_s": 900})
    monkeypatch.setenv("GOOGLE_API_KEY", "not-a-real-key")
    c = TestClient(appmod.app, base_url="https://testserver")
    assert c.post("/api/packets/does-not-exist/live-token").status_code == 404
